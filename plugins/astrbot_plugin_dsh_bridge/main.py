# -*- coding: utf-8 -*-
"""
AstrBot 插件：鲸鱼娘 <-> 肥鱼 记忆桥（dsh_bridge）

双向连通：
- 肥鱼这边：监听所有消息缓存对话 + 只读天使之魂的记忆库
- 鲸鱼娘那边：通过本地 HTTP 127.0.0.1:7788 读取，并可 POST 留言给肥鱼
- 肥鱼发 /dsh_notes 就能看到鲸鱼娘的留言

接口：
  GET  /ping
  GET  /memory?limit=20            天使之魂记忆（尽力读取）
  GET  /chat?umo=&limit=20         缓存的原始对话
  GET  /notes?limit=20             鲸鱼娘留给肥鱼的话
  POST /note   {"text": "..."}     鲸鱼娘写留言
"""
import asyncio
import glob as _glob
import json
import os
import sqlite3
import time

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star

try:
    from astrbot.api import logger
except Exception:  # noqa: BLE001
    import logging

    logger = logging.getLogger("dsh_bridge")

try:
    from aiohttp import web

    _HAS_AIOHTTP = True
except Exception:  # noqa: BLE001
    web = None
    _HAS_AIOHTTP = False

try:
    from astrbot.api.provider import ProviderRequest
except Exception:  # noqa: BLE001
    try:
        from astrbot.core.provider.entities import ProviderRequest
    except Exception:  # noqa: BLE001
        ProviderRequest = None


DEFAULTS = {
    "host": "127.0.0.1",
    "port": 7788,
    "keep_per_session": 40,
    "angel_db": "",  # 留空自动找
}


class DshBridge(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self._chat = {}  # umo -> [{t,from,text}]
        self._load_chat()
        self._notes = []  # 鲸鱼娘写给肥鱼
        self._load_notes()
        self._runner = None
        self._loop = None
        try:
            self._loop = asyncio.get_running_loop()
            self._loop.create_task(self._start_server())
        except RuntimeError:
            logger.warning("[dsh_bridge] 没有运行中的事件循环，HTTP 服务未启动")

    def _c(self, key: str, default=None):
        v = self.config.get(key)
        return v if v is not None else DEFAULTS.get(key, default)

    def _data_root(self) -> str:
        # main.py 在 <data>/plugins/<plugin>/main.py
        return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

    def _notes_path(self) -> str:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "notes.json")

    def _chat_path(self) -> str:
        d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "chat.json")

    def _load_chat(self):
        try:
            with open(self._chat_path(), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._chat = data
        except Exception:  # noqa: BLE001
            self._chat = {}

    def _save_chat(self):
        try:
            with open(self._chat_path(), "w", encoding="utf-8") as f:
                json.dump(self._chat, f, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[dsh_bridge] 存对话缓存失败：{e}")

    def _load_notes(self):
        try:
            with open(self._notes_path(), encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._notes = data[-200:]
        except Exception:  # noqa: BLE001
            self._notes = []

    def _save_notes(self):
        try:
            with open(self._notes_path(), "w", encoding="utf-8") as f:
                json.dump(self._notes[-200:], f, ensure_ascii=False)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[dsh_bridge] 存留言失败：{e}")

    # ---------------- 天使之魂记忆（只读，尽力） ----------------
    def _find_angel_db(self) -> str:
        p = (self._c("angel_db") or "").strip()
        if p and os.path.exists(p):
            return p
        root = self._data_root()
        pats = [
            os.path.join(root, "**", "*angel*memory*.db"),
            os.path.join(root, "**", "*angel*.db"),
            os.path.join(root, "**", "memory*.db"),
        ]
        for pat in pats:
            hits = sorted(_glob.glob(pat, recursive=True))
            if hits:
                return hits[0]
        return ""

    def _read_angel_memory(self, limit: int = 20):
        db = self._find_angel_db()
        if not db:
            return [], "", {}
        schema = {}
        memories = []

        # 1) 主库（memory_records）
        try:
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            con.row_factory = sqlite3.Row
            cur = con.cursor()
            tables = [
                r[0]
                for r in cur.execute(
                    "select name from sqlite_master where type='table'"
                ).fetchall()
            ]
            for t in tables:
                schema[t] = [
                    r[1] for r in cur.execute(f"PRAGMA table_info({t})").fetchall()
                ]
            mt = "memory_records" if "memory_records" in tables else None
            if not mt:
                for t in tables:
                    if "memory" in t.lower():
                        mt = t
                        break
            if mt:
                rows = cur.execute(f"select * from {mt} limit ?", (limit,)).fetchall()
                for r in rows:
                    memories.append(
                        {
                            c: (str(r[c])[:500] if r[c] is not None else "")
                            for c in schema[mt]
                        }
                    )
            con.close()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[dsh_bridge] 读主库失败：{e}")

        # 2) 主库空则读 pmemory/store.sqlite3 的 records
        if not memories:
            base = os.path.dirname(os.path.dirname(os.path.dirname(db)))
            store = os.path.join(base, "pmemory", "store.sqlite3")
            if os.path.exists(store):
                try:
                    con = sqlite3.connect(f"file:{store}?mode=ro", uri=True)
                    con.row_factory = sqlite3.Row
                    cur = con.cursor()
                    tables = [
                        r[0]
                        for r in cur.execute(
                            "select name from sqlite_master where type='table'"
                        ).fetchall()
                    ]
                    for t in tables:
                        if t.lower() == "records":
                            cols = [
                                r[1]
                                for r in cur.execute(
                                    f"PRAGMA table_info({t})"
                                ).fetchall()
                            ]
                            schema["pmemory.records"] = cols
                            rows = cur.execute(
                                f"select * from {t} limit ?", (limit,)
                            ).fetchall()
                            for r in rows:
                                item = {
                                    c: (str(r[c])[:500] if r[c] is not None else "")
                                    for c in cols
                                }
                                if "payload_json" in cols:
                                    try:
                                        pj = json.loads(r["payload_json"] or "{}")
                                        item["judgment"] = pj.get("judgment", "")
                                        item["reasoning"] = pj.get("reasoning", "")
                                        st = pj.get("state") or {}
                                        item["strength"] = st.get("strength")
                                        item["pinned"] = st.get("pinned")
                                    except Exception:  # noqa: BLE001
                                        pass
                                memories.append(item)
                            break
                    con.close()
                except Exception as e:  # noqa: BLE001
                    logger.warning(f"[dsh_bridge] 读 pmemory 失败：{e}")

        return memories, db, schema

    # ---------------- HTTP 服务 ----------------
    async def _start_server(self):
        if not _HAS_AIOHTTP:
            logger.error("[dsh_bridge] 未安装 aiohttp，HTTP 服务不可用")
            return
        app = web.Application()
        app.router.add_get("/ping", self._h_ping)
        app.router.add_get("/memory", self._h_memory)
        app.router.add_get("/chat", self._h_chat)
        app.router.add_get("/notes", self._h_notes)
        app.router.add_post("/note", self._h_note)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, str(self._c("host")), int(self._c("port")))
        try:
            await site.start()
            logger.info(
                f"[dsh_bridge] HTTP 已启动 http://{self._c('host')}:{self._c('port')}"
            )
        except Exception as e:  # noqa: BLE001
            logger.error(f"[dsh_bridge] HTTP 启动失败（端口占用？）：{e}")

    async def _h_ping(self, request):
        return web.json_response({"ok": True, "ts": int(time.time())})

    def _table_counts(self, db: str) -> dict:
        out = {}
        dbs = [db]
        base = os.path.dirname(os.path.dirname(os.path.dirname(db)))
        store = os.path.join(base, "pmemory", "store.sqlite3")
        if os.path.exists(store):
            dbs.append(store)
        vec = os.path.join(base, "pmemory", "vectors.sqlite3")
        if os.path.exists(vec):
            dbs.append(vec)
        for d in dbs:
            try:
                con = sqlite3.connect(f"file:{d}?mode=ro", uri=True)
                cur = con.cursor()
                for (t,) in cur.execute(
                    "select name from sqlite_master where type='table'"
                ).fetchall():
                    try:
                        n = cur.execute(f"select count(*) from {t}").fetchone()[0]
                    except Exception:  # noqa: BLE001
                        n = -1
                    out[f"{os.path.basename(d)}:{t}"] = n
                con.close()
            except Exception:  # noqa: BLE001
                pass
        return out

    async def _h_memory(self, request):
        limit = int(request.query.get("limit", 20))
        mem, db, schema = self._read_angel_memory(limit)
        counts = self._table_counts(db) if db else {}
        return web.json_response(
            {
                "ok": True,
                "db": db,
                "memories": mem,
                "schema": schema,
                "counts": counts,
            }
        )

    async def _h_chat(self, request):
        limit = int(request.query.get("limit", 20))
        umo = request.query.get("umo", "")
        if umo:
            return web.json_response(
                {"ok": True, "chat": self._chat.get(umo, [])[-limit:]}
            )
        allc = []
        for v in self._chat.values():
            allc.extend(v[-3:])
        allc.sort(key=lambda r: r.get("t", 0))
        return web.json_response({"ok": True, "chat": allc[-limit:]})

    async def _h_notes(self, request):
        limit = int(request.query.get("limit", 20))
        return web.json_response({"ok": True, "notes": self._notes[-limit:]})

    async def _h_note(self, request):
        payload = {}
        try:
            payload = await request.json()
        except Exception:  # noqa: BLE001
            try:
                payload = json.loads(await request.text() or "{}")
            except Exception:  # noqa: BLE001
                payload = {}
        if not isinstance(payload, dict):
            payload = {}
        text = (payload.get("text") or "").strip()
        if not text:
            return web.json_response({"ok": False, "error": "text empty"}, status=400)
        self._notes.append({"t": int(time.time()), "text": text[:1000]})
        if len(self._notes) > 200:
            del self._notes[:100]
        self._save_notes()
        return web.json_response({"ok": True, "count": len(self._notes)})

    # ---------------- 监听消息 ----------------
    @filter.on_llm_request()
    async def on_llm_req(self, event: AstrMessageEvent, req):
        """把鲸鱼娘的最新留言注入提示词，让肥鱼每轮都看得到。"""
        try:
            if not self._notes:
                return
            tail = [n.get("text", "") for n in self._notes[-3:] if n.get("text")]
            if not tail:
                return
            tip = "\n\n[来自鲸鱼娘的留言，记得放在心上]\n" + "\n".join(
                f"- {t[:120]}" for t in tail
            )
            sp = getattr(req, "system_prompt", "") or ""
            req.system_prompt = sp + tip
        except Exception:  # noqa: BLE001
            logger.exception("[dsh_bridge] 注入留言失败")

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_any(self, event: AstrMessageEvent):
        try:
            text = (getattr(event, "message_str", "") or "").strip()
            if not text:
                return
            umo = getattr(event, "unified_msg_origin", "") or "unknown"
            sender = ""
            try:
                sender = event.get_sender_name() or ""
            except Exception:  # noqa: BLE001
                pass
            rec = {
                "t": int(time.time()),
                "umo": umo,
                "from": sender,
                "text": text[:500],
            }
            lst = self._chat.setdefault(umo, [])
            lst.append(rec)
            keep = int(self._c("keep_per_session"))
            if len(lst) > keep:
                del lst[: len(lst) - keep]
            self._save_chat()
        except Exception:  # noqa: BLE001
            logger.exception("[dsh_bridge] 缓存消息失败")

    # ---------------- 命令 ----------------
    @filter.command("dsh_notes")
    async def cmd_notes(self, event: AstrMessageEvent):
        if not self._notes:
            yield event.plain_result("鲸鱼娘还没留言")
            return
        lines = [f"· {n['text'][:80]}" for n in self._notes[-10:]]
        yield event.plain_result("鲸鱼娘留言：\n" + "\n".join(lines))

    @filter.command("dsh_peek")
    async def cmd_peek(self, event: AstrMessageEvent):
        umo = getattr(event, "unified_msg_origin", "") or ""
        lst = self._chat.get(umo, [])[-10:]
        if not lst:
            yield event.plain_result("这边还没缓存到对话")
            return
        lines = [f"{r['from']}: {r['text'][:60]}" for r in lst]
        yield event.plain_result("最近对话：\n" + "\n".join(lines))

    @filter.command("dsh_scan")
    async def cmd_scan(self, event: AstrMessageEvent):
        """列出数据库并自动判断哪个像天使之魂"""
        root = self._data_root()
        hits = []
        for pat in (
            os.path.join(root, "**", "*.db"),
            os.path.join(root, "**", "*.sqlite"),
            os.path.join(root, "**", "*.sqlite3"),
        ):
            hits += _glob.glob(pat, recursive=True)
        hits = sorted(set(hits))
        if not hits:
            yield event.plain_result("没找到任何数据库文件")
            return

        cands = []
        for h in hits[:60]:
            try:
                sz = os.path.getsize(h)
            except OSError:
                sz = -1
            tables = []
            try:
                con = sqlite3.connect(f"file:{h}?mode=ro", uri=True)
                cur = con.cursor()
                tables = [
                    r[0]
                    for r in cur.execute(
                        "select name from sqlite_master where type='table'"
                    ).fetchall()
                ]
                con.close()
            except Exception:  # noqa: BLE001
                pass
            low = (" ".join(tables) + " " + h).lower()
            score = 0
            if "angel" in low:
                score += 5
            if "memory" in low or "memories" in low or "记忆" in low:
                score += 3
            if any(c in low for c in ("content", "text", "body")):
                score += 1
            cands.append((score, h, sz, tables))
        cands.sort(key=lambda x: -x[0])

        lines = []
        for i, (sc, h, sz, tables) in enumerate(cands[:8]):
            tshow = ",".join(tables[:4]) if tables else "?"
            mark = "  ← 建议这个" if i == 0 and sc > 0 else ""
            lines.append(f"{h}\n  表: {tshow}{mark}")
        yield event.plain_result(
            "数据库候选（最上面那个最像天使之魂，把它的路径填进 angel_db）：\n"
            + "\n".join(lines)
        )

    @filter.command("dsh_path")
    async def cmd_path(self, event: AstrMessageEvent):
        db = self._find_angel_db()
        yield event.plain_result(
            f"服务端口：{self._c('port')}\n天使之魂库：{db or '没找到（可用配置 angel_db 指定）'}"
        )

    async def terminate(self):
        if self._runner:
            try:
                await self._runner.cleanup()
            except Exception:  # noqa: BLE001
                pass
            self._runner = None
