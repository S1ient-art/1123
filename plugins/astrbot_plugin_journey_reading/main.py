# -*- coding: utf-8 -*-
"""AstrBot 插件：旅途中读书（journey_reading）

- 你把 txt/md 文档发给机器人，它会收下、存成书，放进她的书架
- 她在旅行路上读：每读一段，会带上「在xx的xx」这样的场景
- 进度按字节偏移记录，几十 MB 的长篇也不会把存档撑爆
- 和「环游世界」的存档联动（知道她在哪座城、住哪）

命令：
  /read            书架和当前进度
  /read 下一段      读下一段
  /read 换 2        切换到第 2 本
  /read 摘录        最近摘录
  /read 删除 2      删掉第 2 本
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import time

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star

try:
    from astrbot.api.web import json_response
except Exception:  # noqa: BLE001
    def json_response(payload=None, **kw):
        return payload

try:
    from astrbot.api import logger
except Exception:  # noqa: BLE001
    import logging

    logger = logging.getLogger("journey_reading")

try:
    import aiohttp
    _HAS_AIOHTTP = True
except Exception:  # noqa: BLE001
    aiohttp = None
    _HAS_AIOHTTP = False


PLUGIN_NAME = "journey_reading"
DEFAULTS = {
    "chunk_chars": 900,
    "journey_path": "",
    "inject_enabled": True,
    "auto_dir": "",
    "auto_scan_minutes": 60,
    "auto_read": True,
}

READ_SCENES = [
    "在{where}翻了两页",
    "靠在{where}的书桌前读了一段",
    "从{where}出来，去{next}的路上看了一章",
    "{where}外头下雨，正好读书",
    "在{where}的窗边读了一会儿",
]


def _plugin_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def _save_dir() -> str:
    here = _plugin_dir()
    data_root = os.path.dirname(os.path.dirname(here))
    if os.path.basename(data_root) != "data":
        data_root = os.path.dirname(here)
    d = os.path.join(data_root, "journey_reading")
    os.makedirs(d, exist_ok=True)
    return d


def _books_dir() -> str:
    d = os.path.join(_save_dir(), "books")
    os.makedirs(d, exist_ok=True)
    return d


def _journey_path() -> str:
    here = _plugin_dir()
    cur = here
    for _ in range(6):
        cur = os.path.dirname(cur)
        if os.path.basename(cur) == "data":
            p = os.path.join(cur, "journey_save", "journey.json")
            if os.path.exists(p):
                return p
            break
    cands = [
        os.path.join(here, "..", "journey_save", "journey.json"),
        os.path.join(here, "..", "..", "journey_save", "journey.json"),
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[0]


class JourneyReading(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self._state = self._load()
        try:
            asyncio.get_event_loop().create_task(self._loop())
        except Exception:  # noqa: BLE001
            pass
        for route, handler, method, desc in (
            (f"/{PLUGIN_NAME}/status", self.page_status, ["GET"], "Reading status"),
            (f"/{PLUGIN_NAME}/books", self.page_books, ["GET"], "Bookshelf"),
            (f"/{PLUGIN_NAME}/scan", self.page_scan, ["POST"], "Scan auto folder"),
        ):
            try:
                context.register_web_api(route, handler, method, desc)
            except Exception:  # noqa: BLE001
                logger.warning("[journey_reading] 可视化接口注册失败", exc_info=True)

    def _c(self, key, default=None):
        v = self.config.get(key)
        if v is None:
            for grp in ("reading", "data", "auto"):
                sub = self.config.get(grp)
                if isinstance(sub, dict) and sub.get(key) is not None:
                    v = sub[key]
                    break
        return v if v is not None else DEFAULTS.get(key, default)

    # ---------------- 存档 ----------------
    def _state_path(self) -> str:
        return os.path.join(_save_dir(), "reading.json")

    def _load(self) -> dict:
        p = self._state_path()
        for cand in (p, p + ".bak1.json"):
            try:
                with open(cand, encoding="utf-8") as f:
                    d = json.load(f)
                    if isinstance(d, dict):
                        d.setdefault("books", [])
                        d.setdefault("current", 0)
                        d.setdefault("excerpts", [])
                        d.setdefault("log", [])
                        if cand != p:
                            logger.warning("[journey_reading] 主存档损坏，已从备份恢复")
                        return d
            except Exception:  # noqa: BLE001
                continue
        return {"books": [], "current": 0, "excerpts": [], "log": []}

    def _save(self):
        p = self._state_path()
        try:
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=1)
            if os.path.exists(p):
                try:
                    import shutil as _sh

                    _sh.copyfile(p, p + ".bak1.json")
                except Exception:  # noqa: BLE001
                    pass
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001
            logger.warning("[journey_reading] 存档失败", exc_info=True)

    # ---------------- 书 ----------------
    def _current_book(self):
        books = self._state.get("books") or []
        if not books:
            return None
        idx = int(self._state.get("current", 0)) % len(books)
        return books[idx]

    async def _add_book(self, name: str, text: str) -> dict:
        raw = text.encode("utf-8", "ignore")
        digest = hashlib.sha1(raw).hexdigest()[:12]
        path = os.path.join(_books_dir(), digest + ".txt")
        if not os.path.exists(path):
            with open(path, "wb") as f:
                f.write(raw)
        clean = name
        for ext in (".txt", ".md", ".markdown"):
            if clean.lower().endswith(ext):
                clean = clean[: -len(ext)]
                break
        book = {
            "id": digest,
            "name": clean[:60],
            "chars": len(text),
            "bytes": len(raw),
            "file": path,
            "progress": 0,
            "read_chars": 0,
            "chunk_chars": max(200, int(self._c("chunk_chars", 900))),
            "added_at": int(time.time()),
        }
        self._state.setdefault("books", []).append(book)
        self._state["current"] = len(self._state["books"]) - 1
        self._save()
        return book

    def _read_piece(self, book: dict):
        """从当前偏移读一段，返回 (文本, 新偏移, 是否读完)。"""
        path = book.get("file") or ""
        size = int(book.get("chunk_chars") or 900)
        off = int(book.get("progress") or 0)
        total = int(book.get("bytes") or 0)
        try:
            f = open(path, "rb")
        except Exception:  # noqa: BLE001
            return "（这本书的文件找不到了）", off, True
        with f:
            f.seek(off)
            raw = f.read(size * 4 + 16)
            if not raw:
                return "", off, True
            text = raw.decode("utf-8", "ignore")
            piece = text[: size + 200]
            # 尽量在段落/句子处断开
            cut = max(piece.rfind("\n"), piece.rfind("。"), piece.rfind("！"), piece.rfind("？"))
            if cut > size * 0.5:
                piece = piece[: cut + 1]
            else:
                piece = text[:size]
            new_off = off + len(piece.encode("utf-8", "ignore"))
            return piece, new_off, new_off >= total
        return "", off, True

    def _journey(self) -> dict:
        p = str(self._c("journey_path") or "") or _journey_path()
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except Exception:  # noqa: BLE001
            return {}

    @staticmethod
    def _title(name: str) -> str:
        n = str(name or "").strip()
        return n if n.startswith("《") else f"《{n}》"

    def _scene(self) -> str:
        j = self._journey()
        city = j.get("city") or ""
        stay = (j.get("stay") or {}).get("name") or "旅馆"
        where = f"{city}的{stay}" if city else stay
        nxt = random.choice(["下一座城", "车站", "海边", "山里"])
        return random.choice(READ_SCENES).format(where=where, next=nxt)

    async def _download(self, url: str):
        headers = {"User-Agent": "Mozilla/5.0 (Linux; Android 14)"}
        try:
            if _HAS_AIOHTTP:
                timeout = aiohttp.ClientTimeout(total=60)
                async with aiohttp.ClientSession(timeout=timeout) as s:
                    async with s.get(url, headers=headers) as r:
                        if r.status != 200:
                            return None
                        return await r.read()
            import urllib.request

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read(64 * 1024 * 1024)
        except Exception:  # noqa: BLE001
            return None

    # ---------------- 消息：收文件 ----------------
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_message(self, event: AstrMessageEvent):
        try:
            comps = getattr(getattr(event, "message_obj", None), "message", []) or []
        except Exception:  # noqa: BLE001
            comps = []
        for c in comps:
            name = str(getattr(c, "name", "") or getattr(c, "file", "") or "")
            url = str(getattr(c, "url", "") or "")
            if not name or not url:
                continue
            if not name.lower().endswith((".txt", ".md", ".markdown")):
                continue
            blob = await self._download(url)
            if not blob:
                continue
            try:
                text = blob.decode("utf-8")
            except Exception:  # noqa: BLE001
                try:
                    text = blob.decode("gbk")
                except Exception:  # noqa: BLE001
                    text = blob.decode("utf-8", "replace")
            if len(text.strip()) < 50:
                continue
            book = await self._add_book(name, text)
            yield event.plain_result(
                f"📚 收到《{book['name']}》，{book['chars']} 字，已放进书架。\n路上可以读了：/read 下一段"
            )
            return

    # ---------------- 自动读取文件夹 ----------------
    async def _loop(self):
        await asyncio.sleep(12)
        while True:
            try:
                await self._auto_tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("[journey_reading] 自动读取失败", exc_info=True)
            try:
                interval = max(60, int(self._c("auto_scan_minutes", 60)) * 60)
            except Exception:  # noqa: BLE001
                interval = 3600
            await asyncio.sleep(interval)

    async def _auto_tick(self) -> dict:
        """扫指定文件夹：新书自动收录；auto_read 开着就顺手读一段。"""
        res = {"added": 0, "read": 0}
        d = os.path.expanduser(str(self._c("auto_dir") or "").strip())
        if d and os.path.isdir(d):
            seen = self._state.setdefault("autoSeen", {})
            files = []
            try:
                for root, _dirs, names in os.walk(d):
                    for n in names:
                        if n.lower().endswith((".txt", ".md", ".markdown")):
                            files.append(os.path.join(root, n))
            except Exception:  # noqa: BLE001
                files = []
            try:
                files.sort(key=lambda x: os.path.getmtime(x))
            except Exception:  # noqa: BLE001
                pass
            for fp in files[:12]:
                try:
                    st = os.stat(fp)
                except Exception:  # noqa: BLE001
                    continue
                old = seen.get(fp)
                if old and old.get("size") == st.st_size and old.get("mtime") == int(st.st_mtime):
                    continue
                if st.st_size < 50 or st.st_size > 64 * 1024 * 1024:
                    seen[fp] = {"size": st.st_size, "mtime": int(st.st_mtime), "at": int(time.time())}
                    continue
                try:
                    with open(fp, "rb") as fh:
                        blob = fh.read()
                    try:
                        text = blob.decode("utf-8")
                    except Exception:  # noqa: BLE001
                        text = blob.decode("gbk", "replace")
                except Exception:  # noqa: BLE001
                    continue
                if len(text.strip()) < 50:
                    seen[fp] = {"size": st.st_size, "mtime": int(st.st_mtime), "at": int(time.time())}
                    continue
                digest = hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()[:12]
                if any(b.get("id") == digest for b in (self._state.get("books") or [])):
                    seen[fp] = {"size": st.st_size, "mtime": int(st.st_mtime), "at": int(time.time())}
                    continue
                had_books = bool(self._state.get("books"))
                cur = int(self._state.get("current", 0))
                try:
                    await self._add_book(os.path.basename(fp), text)
                except Exception:  # noqa: BLE001
                    continue
                if had_books:
                    self._state["current"] = cur
                seen[fp] = {"size": st.st_size, "mtime": int(st.st_mtime), "at": int(time.time())}
                res["added"] += 1
            # 清理已经不存在的文件记录
            self._state["autoSeen"] = {k: v for k, v in seen.items() if os.path.exists(k)}
            self._state["autoLast"] = int(time.time())
            self._save()
        if self._c("auto_read", True):
            res["read"] = await self._auto_read_once()
        return res

    async def _auto_read_once(self) -> int:
        """把当前书往前读一段；读完了就找下一本没读完的。"""
        books = self._state.get("books") or []
        if not books:
            return 0
        idx = int(self._state.get("current", 0)) % len(books)
        book = books[idx]
        if int(book.get("progress") or 0) >= int(book.get("bytes") or 0) > 0:
            for i, b in enumerate(books):
                if int(b.get("progress") or 0) < int(b.get("bytes") or 0):
                    idx, book = i, b
                    self._state["current"] = i
                    break
            else:
                return 0
        piece, new_off, done = self._read_piece(book)
        if not piece:
            return 0
        book["progress"] = new_off
        book["read_chars"] = int(book.get("read_chars", 0)) + len(piece)
        scene = self._scene()
        self._state.setdefault("log", []).append(
            {"t": int(time.time()), "book": book["name"], "off": new_off, "scene": scene, "auto": True})
        self._state["log"] = self._state["log"][-200:]
        lines = [l for l in piece.split("\n") if len(l) > 12]
        if lines and random.random() < 0.5:
            self._state.setdefault("excerpts", []).append(
                {"text": random.choice(lines)[:120], "book": book["name"]})
            self._state["excerpts"] = self._state["excerpts"][-30:]
        self._save()
        return 1

    # ---------------- 命令 ----------------
    @filter.command("read")
    async def cmd_read(self, event: AstrMessageEvent):
        arg = (getattr(event, "message_str", "") or "").strip()
        for p in ("/read", "read"):
            if arg.lower().startswith(p):
                arg = arg[len(p):].strip()
                break

        if arg in ("扫描", "scan"):
            res = await self._auto_tick()
            d = str(self._c("auto_dir") or "").strip()
            if not d:
                yield event.plain_result("还没设置自动读取文件夹：在插件配置「自动读取」里填 auto_dir。")
                return
            msg = f"📁 扫描 {d}：新收 {res['added']} 本"
            if res.get("read"):
                msg += f"，自动读了 {res['read']} 段"
            yield event.plain_result(msg)
            return

        if arg in ("摘录", "excerpt"):
            ex = (self._state.get("excerpts") or [])[-6:]
            if not ex:
                yield event.plain_result("还没摘抄什么。")
                return
            yield event.plain_result("摘录：\n" + "\n".join(f"· {e['text'][:60]}" for e in ex))
            return

        if arg.startswith("换"):
            books = self._state.get("books") or []
            try:
                idx = int(arg[1:].strip()) - 1
            except Exception:  # noqa: BLE001
                idx = -1
            if not (0 <= idx < len(books)):
                yield event.plain_result(f"没有第 {arg[1:].strip()} 本。")
                return
            self._state["current"] = idx
            self._save()
            b = books[idx]
            pct = int(int(b.get("progress", 0)) / max(1, int(b.get("bytes", 1))) * 100)
            yield event.plain_result(f"换到《{b['name']}》，读到 {pct}%。")
            return

        if arg.startswith("删除"):
            books = self._state.get("books") or []
            try:
                idx = int(arg[2:].strip()) - 1
            except Exception:  # noqa: BLE001
                idx = -1
            if not (0 <= idx < len(books)):
                yield event.plain_result("编号不对。")
                return
            name = books[idx]["name"]
            f = books[idx].get("file")
            books.pop(idx)
            self._state["current"] = 0
            self._save()
            try:
                if f and os.path.exists(f):
                    os.remove(f)
            except Exception:  # noqa: BLE001
                pass
            yield event.plain_result(f"删掉了《{name}》。")
            return

        for kw in ("导入", "收录", "加书", "放书", "add"):
            if arg.startswith(kw):
                target = arg[len(kw):].strip().strip('"').strip("'")
                if not target:
                    yield event.plain_result(
                        "用法：/read 收录 <文件路径或网址>\n"
                        "例：/read 收录 /sdcard/Download/DSH-Go/books/书名.txt\n"
                        "也支持目录（批量）和 http(s) 直链。")
                    return
                # 网址直接下载
                if target.startswith(("http://", "https://")):
                    blob = await self._download(target)
                    if not blob:
                        yield event.plain_result("下载失败，链接可能过期或者需要登录。")
                        return
                    name = target.split("/")[-1].split("?")[0] or "网络书.txt"
                    try:
                        text = blob.decode("utf-8")
                    except Exception:  # noqa: BLE001
                        text = blob.decode("gbk", "replace")
                    if len(text.strip()) < 50:
                        yield event.plain_result("下载的内容太短，像不是正文。")
                        return
                    book = await self._add_book(name, text)
                    yield event.plain_result(f"📚 收入{self._title(book['name'])}，{book['chars']} 字，已放进书架。")
                    return
                # 目录批量
                if os.path.isdir(target):
                    files = [f for f in sorted(os.listdir(target)) if f.lower().endswith((".txt", ".md"))]
                    if not files:
                        yield event.plain_result(f"目录里没有 txt/md：{target}")
                        return
                    done = 0
                    for f in files[:20]:
                        fp = os.path.join(target, f)
                        try:
                            with open(fp, "rb") as fh:
                                blob = fh.read(64 * 1024 * 1024)
                            try:
                                text = blob.decode("utf-8")
                            except Exception:  # noqa: BLE001
                                text = blob.decode("gbk", "replace")
                            if len(text.strip()) >= 50:
                                await self._add_book(f, text)
                                done += 1
                        except Exception:  # noqa: BLE001
                            continue
                    yield event.plain_result(f"📚 批量收入 {done} 本书，已放进书架。")
                    return
                if not os.path.exists(target):
                    yield event.plain_result(
                        f"找不到文件：{target}\n"
                        "把书放到 /sdcard/Download/DSH-Go/books/ 再试，或者直接把文件发给我。")
                    return
                try:
                    size = os.path.getsize(target)
                    if size > 64 * 1024 * 1024:
                        yield event.plain_result("文件太大（上限 64MB）。")
                        return
                    with open(target, "rb") as f:
                        blob = f.read()
                    try:
                        text = blob.decode("utf-8")
                    except Exception:  # noqa: BLE001
                        text = blob.decode("gbk", "replace")
                    book = await self._add_book(os.path.basename(target), text)
                    yield event.plain_result(f"📚 收入{self._title(book['name'])}，{book['chars']} 字，已放进书架。")
                except Exception as e:  # noqa: BLE001
                    yield event.plain_result(f"导入失败：{e}")
                return

        book = self._current_book()
        if not book:
            yield event.plain_result("书架还是空的。把 txt 或 md 文档发给机器人，它就会收进去。")
            return

        if arg in ("下一段", "next", "继续"):
            piece, new_off, done = self._read_piece(book)
            if not piece:
                yield event.plain_result(f"《{book['name']}》读完了。换成别的：/read 换 1")
                return
            book["progress"] = new_off
            book["read_chars"] = int(book.get("read_chars", 0)) + len(piece)
            scene = self._scene()
            self._state.setdefault("log", []).append({
                "t": int(time.time()), "book": book["name"], "off": new_off, "scene": scene})
            self._state["log"] = self._state["log"][-200:]
            lines = [l for l in piece.split("\n") if len(l) > 12]
            if lines and random.random() < 0.5:
                self._state.setdefault("excerpts", []).append(
                    {"text": random.choice(lines)[:120], "book": book["name"]})
                self._state["excerpts"] = self._state["excerpts"][-30:]
            self._save()
            head = (f"{scene}｜{self._title(book['name'])}已读 {book.get('read_chars', 0)}/{book.get('chars', 0)} 字"
                    + ("（读完了）" if done else "") + "\n\n")
            yield event.plain_result(head + piece)
            return

        books = self._state.get("books") or []
        lines = [f"📚 书架（{len(books)} 本）"]
        cur = int(self._state.get("current", 0)) % max(1, len(books))
        for i, b in enumerate(books):
            mark = "▶" if i == cur else " "
            lines.append(f"{mark} {i + 1}.{self._title(b['name'])} {b.get('chars', 0)} 字 · 已读 {b.get('read_chars', 0)} 字")
        lines.append("命令：/read 下一段 · /read 换 N · /read 摘录 · /read 删除 N")
        yield event.plain_result("\n".join(lines))

    # ---------------- 注入 ----------------
    @filter.on_llm_request()
    async def inject(self, event: AstrMessageEvent, req):
        if not self._c("inject_enabled", True):
            return
        book = self._current_book()
        if not book:
            return
        try:
            line = (
                f"\n\n[旅途中在读书]\n"
                f"你最近在读{self._title(book['name'])}，读了 {book.get('read_chars', 0)} 字（共 {book.get('chars', 0)} 字）。"
                f"聊到书或者路上见闻时可以自然提一句，不要每句都提。\n"
            )
            sp = getattr(req, "system_prompt", "") or ""
            req.system_prompt = sp + line
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 可视化 ----------------
    def _status(self) -> dict:
        book = self._current_book()
        books = self._state.get("books") or []
        return {
            "count": len(books),
            "current": {"name": book["name"], "readChars": book.get("read_chars", 0), "chars": book.get("chars", 0)} if book else None,
            "books": [{"name": b["name"], "readChars": b.get("read_chars", 0), "chars": b.get("chars", 0)} for b in books],
            "excerpts": (self._state.get("excerpts") or [])[-10:],
            "log": (self._state.get("log") or [])[-20:],
            "autoDir": str(self._c("auto_dir") or ""),
            "autoSeen": len(self._state.get("autoSeen") or {}),
            "autoLast": self._state.get("autoLast", 0),
            "auto": self._auto_status(),
        }

    def _auto_status(self) -> dict:
        d = os.path.expanduser(str(self._c("auto_dir") or "").strip())
        exists = bool(d) and os.path.isdir(d)
        files = 0
        if exists:
            try:
                for _root, _dirs, names in os.walk(d):
                    files += sum(1 for n in names if n.lower().endswith((".txt", ".md", ".markdown")))
            except Exception:  # noqa: BLE001
                pass
        return {"dir": d, "exists": exists, "files": files,
                "seen": len(self._state.get("autoSeen") or {}),
                "last": self._state.get("autoLast", 0),
                "read": bool(self._c("auto_read", True))}

    async def page_scan(self):
        try:
            res = await self._auto_tick()
        except Exception as e:  # noqa: BLE001
            return json_response({"ok": False, "error": str(e)[:120], "status": self._status()})
        return json_response({"ok": True, "result": res, "status": self._status()})

    async def page_status(self):
        return json_response({"ok": True, "status": self._status()})

    async def page_books(self):
        return json_response({"ok": True, "status": self._status()})
