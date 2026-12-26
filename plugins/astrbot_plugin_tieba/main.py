"""astrbot_plugin_tieba

网页版百度贴吧：每日签到 + 吧内新帖关键词监控。
仅使用公开网页接口，需要用户自行提供登录 Cookie（BDUSS）。
自动化操作可能违反百度用户协议并导致账号受限，请使用小号。
"""

from __future__ import annotations

import asyncio
import html as html_lib
import json
import random
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote

import httpx

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

try:  # AstrBot >= 4.x
    from astrbot.api import AstrBotConfig  # type: ignore
except Exception:  # pragma: no cover
    AstrBotConfig = Any  # type: ignore

try:
    from astrbot.api.message_components import Plain  # type: ignore
except Exception:  # pragma: no cover
    Plain = None  # type: ignore

try:
    from astrbot.api.event import MessageChain  # type: ignore
except Exception:  # pragma: no cover
    try:
        from astrbot.core.message.message_event_result import MessageChain  # type: ignore
    except Exception:
        MessageChain = None  # type: ignore


BASE = "https://tieba.baidu.com"
PLUGIN_DIR = Path(__file__).parent
DATA_DIR = PLUGIN_DIR / "data"
SEEN_FILE = DATA_DIR / "seen.json"
PUSH_FILE = DATA_DIR / "push.json"

TBS_TTL = 600  # tbs 缓存 10 分钟


def _on_loaded(fn):
    """兼容不同版本的 on_astrbot_loaded 注册。"""
    try:
        return filter.on_astrbot_loaded()(fn)
    except Exception:  # pragma: no cover
        return fn


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    text = html_lib.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


class TiebaError(Exception):
    pass


class TiebaClient:
    """极简网页贴吧客户端，所有写操作都依赖 Cookie 里的 BDUSS。"""

    def __init__(self, bduss: str, stoken: str = "", ua: str = "", delay_ms: int = 2500):
        self.bduss = (bduss or "").strip()
        self.stoken = (stoken or "").strip()
        self.ua = ua or (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        )
        self.delay_ms = max(300, int(delay_ms or 2500))
        self._cli: Optional[httpx.AsyncClient] = None
        self._tbs: Optional[str] = None
        self._tbs_at: float = 0.0
        self._last_req: float = 0.0
        self.forum_fid: Dict[str, str] = {}

    # ---------- 基础 ----------
    def _cookie(self) -> str:
        parts = [f"BDUSS={self.bduss}"]
        if self.stoken:
            parts.append(f"STOKEN={self.stoken}")
        return "; ".join(parts)

    async def client(self) -> httpx.AsyncClient:
        if self._cli is None:
            self._cli = httpx.AsyncClient(
                headers={
                    "User-Agent": self.ua,
                    "Cookie": self._cookie(),
                    "Referer": f"{BASE}/",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                },
                timeout=httpx.Timeout(20.0),
                follow_redirects=True,
            )
        return self._cli

    async def close(self) -> None:
        if self._cli is not None:
            await self._cli.aclose()
            self._cli = None

    async def _pace(self) -> None:
        gap = random.randint(self.delay_ms // 2, self.delay_ms) / 1000.0
        wait = gap - (time.time() - self._last_req)
        if wait > 0:
            await asyncio.sleep(wait)
        self._last_req = time.time()

    async def _get(self, url: str, **kw) -> httpx.Response:
        await self._pace()
        cli = await self.client()
        resp = await cli.get(url, **kw)
        if resp.status_code != 200:
            raise TiebaError(f"HTTP {resp.status_code}")
        return resp

    async def _post(self, url: str, data: dict, **kw) -> httpx.Response:
        await self._pace()
        cli = await self.client()
        resp = await cli.post(url, data=data, **kw)
        if resp.status_code != 200:
            raise TiebaError(f"HTTP {resp.status_code}")
        return resp

    @staticmethod
    def _decode(resp: httpx.Response) -> str:
        raw = resp.content
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("gbk", "ignore")

    @staticmethod
    def _json(resp: httpx.Response) -> dict:
        text = resp.text.strip()
        try:
            return json.loads(text)
        except Exception:
            raise TiebaError("返回不是 JSON（可能被风控页拦截）")

    # ---------- 登录态 ----------
    async def get_tbs(self, force: bool = False) -> str:
        if self._tbs and not force and time.time() - self._tbs_at < TBS_TTL:
            return self._tbs
        resp = await self._get(f"{BASE}/dc/common/tbs")
        data = self._json(resp)
        if data.get("is_login") not in (1, True):
            raise TiebaError("BDUSS 已失效，请重新获取")
        self._tbs = data.get("tbs") or ""
        self._tbs_at = time.time()
        if not self._tbs:
            raise TiebaError("没有拿到 tbs")
        return self._tbs

    async def check_login(self) -> dict:
        resp = await self._get(f"{BASE}/dc/common/tbs")
        return self._json(resp)

    # ---------- 关注 / 签到 ----------
    async def get_liked_forums(self, max_pages: int = 5) -> List[str]:
        forums: List[str] = []
        for pn in range(1, max_pages + 1):
            try:
                resp = await self._get(f"{BASE}/f/like/mylike?pn={pn}")
            except TiebaError:
                break
            text = self._decode(resp)
            found = 0
            for m in re.finditer(r'href="/f\?kw=([^"&]+)"[^>]*>([^<]{1,40})</a>', text):
                name = _clean(m.group(2))
                if not name or name in ("贴吧", "更多"):
                    continue
                if name not in forums:
                    forums.append(name)
                    found += 1
            if found == 0 or f"pn={pn + 1}" not in text:
                break
        return forums

    async def sign(self, kw: str) -> dict:
        """返回 {"status": ok|already|fail, "msg": str}"""
        try:
            tbs = await self.get_tbs()
            resp = await self._post(
                f"{BASE}/sign/add",
                data={"ie": "utf-8", "kw": kw, "tbs": tbs},
                headers={"Referer": f"{BASE}/f?kw={quote(kw)}", "X-Requested-With": "XMLHttpRequest"},
            )
            data = self._json(resp)
        except TiebaError as e:
            return {"status": "fail", "msg": str(e)}

        no = data.get("no")
        err = str(data.get("error") or "")
        if no == 0:
            return {"status": "ok", "msg": "签到成功"}
        if no == 1101 or "已经签" in err:
            return {"status": "already", "msg": "已签到"}
        if "验证码" in err or "vcode" in err.lower():
            return {"status": "fail", "msg": "需要验证码，已停止（换 IP 或稍后再试）"}
        self._tbs = None
        return {"status": "fail", "msg": err or f"no={no}"}

    # ---------- 帖子 ----------
    async def get_threads(self, kw: str, page: int = 1) -> List[dict]:
        pn = max(0, (page - 1)) * 50
        resp = await self._get(
            f"{BASE}/f?kw={quote(kw)}&ie=utf-8&pn={pn}",
            headers={"Referer": f"{BASE}/"},
        )
        text = self._decode(resp)
        if "请输入验证码" in text or "访问过于频繁" in text:
            raise TiebaError("触发验证码/频率限制")

        items: List[dict] = []
        blocks = re.split(r'(?=<li[^>]*class="[^"]*\bj_thread_list\b)', text)
        for block in blocks[1:]:
            tid = ""
            author = ""
            replies = 0
            m = re.search(r"data-field='(\{.*?\})'", block)
            if m:
                try:
                    field = json.loads(m.group(1))
                    tid = str(field.get("id") or "")
                    author = str(field.get("author_name") or "")
                    replies = int(field.get("reply_num") or 0)
                except Exception:
                    pass
            title = ""
            tm = re.search(r'<a[^>]*class="[^"]*j_th_tit[^"]*"[^>]*>(.*?)</a>', block, re.S)
            if tm:
                title = _clean(tm.group(1))
            if not title:
                tm = re.search(r'<a[^>]*title="([^"]{1,120})"[^>]*href="/p/(\d+)"', block)
                if tm:
                    title, tid = _clean(tm.group(1)), tm.group(2)
            if not tid:
                tm = re.search(r'href="/p/(\d+)"', block)
                if tm:
                    tid = tm.group(1)
            if tid and title and not title.startswith("回复"):
                if tid not in [i["tid"] for i in items]:
                    items.append(
                        {
                            "tid": tid,
                            "title": title,
                            "author": author,
                            "replies": replies,
                            "url": f"{BASE}/p/{tid}",
                        }
                    )
        return items


class TiebaPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig = None):  # type: ignore
        super().__init__(context)
        self.config = config if config is not None else self._default_config()
        self._client: Optional[TiebaClient] = None
        self._sign_task: Optional[asyncio.Task] = None
        self._monitor_task: Optional[asyncio.Task] = None
        self._push_session: str = ""
        self._last_sign_date: str = ""
        self._seen: Dict[str, List[str]] = {}
        self._lock = asyncio.Lock()
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._load_state()

    # ---------- 配置 / 状态 ----------
    @staticmethod
    def _default_config() -> dict:
        try:
            return json.loads((PLUGIN_DIR / "_conf_schema.json").read_text("utf-8"))
        except Exception:
            return {}

    def _get(self, key: str, default=None):
        try:
            val = self.config.get(key, default)
        except Exception:
            val = default
        if val is None and default is not None:
            return default
        # 兼容默认 schema 结构 {type, default}
        if isinstance(val, dict) and "default" in val and len(val) <= 4:
            return val.get("default", default)
        return val

    def _cfg_default(key: str, default):
        try:
            schema = json.loads((PLUGIN_DIR / "_conf_schema.json").read_text("utf-8"))
            return schema.get(key, {}).get("default", default)
        except Exception:
            return default

    def _load_state(self) -> None:
        try:
            self._seen = json.loads(SEEN_FILE.read_text("utf-8"))
        except Exception:
            self._seen = {}
        try:
            state = json.loads(PUSH_FILE.read_text("utf-8"))
            self._push_session = state.get("session", "")
            self._last_sign_date = state.get("last_sign", "")
        except Exception:
            self._push_session = ""
            self._last_sign_date = ""

    def _save_state(self) -> None:
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            SEEN_FILE.write_text(json.dumps(self._seen, ensure_ascii=False), "utf-8")
            PUSH_FILE.write_text(
                json.dumps(
                    {"session": self._push_session, "last_sign": self._last_sign_date},
                    ensure_ascii=False,
                ),
                "utf-8",
            )
        except Exception as e:  # pragma: no cover
            logger.warning(f"[tieba] 保存状态失败: {e}")

    def _ensure_client(self) -> Optional[TiebaClient]:
        bduss = self._get("bduss", "") or ""
        if not bduss.strip():
            return None
        ua = self._get("user_agent", "") or ""
        delay = self._get("request_delay_ms", 2500)
        try:
            delay = int(delay)
        except Exception:
            delay = 2500
        if self._client is None or self._client.bduss != bduss.strip():
            self._client = TiebaClient(bduss, self._get("stoken", "") or "", ua, delay)
        return self._client

    # ---------- 推送 ----------
    async def _push(self, text: str) -> bool:
        if not self._push_session or MessageChain is None or Plain is None:
            return False
        try:
            await self.context.send_message(self._push_session, MessageChain([Plain(text)]))
            return True
        except Exception as e:  # pragma: no cover
            logger.warning(f"[tieba] 推送失败: {e}")
            return False

    # ---------- 签到 ----------
    async def _do_sign_all(self) -> str:
        client = self._ensure_client()
        if client is None:
            return "❌ 还没配置 BDUSS，去插件配置里填一个（务必用小号）。"
        try:
            st = await client.check_login()
        except TiebaError as e:
            return f"❌ 登录态检查失败：{e}"
        if st.get("is_login") not in (1, True):
            return "❌ BDUSS 已失效，请重新从浏览器复制 Cookie。"

        forums = [f.strip() for f in (self._get("sign_forums", []) or []) if str(f).strip()]
        if not forums:
            try:
                forums = await client.get_liked_forums()
            except TiebaError as e:
                return f"❌ 读关注列表失败：{e}"
        if not forums:
            return "⚠️ 没读到关注的吧，可能是页面结构变了；请在配置的 sign_forums 里手动填吧名。"

        ok = already = fail = 0
        fails: List[str] = []
        for kw in forums[:200]:
            r = await client.sign(kw)
            if r["status"] == "ok":
                ok += 1
            elif r["status"] == "already":
                already += 1
            else:
                fail += 1
                fails.append(f"{kw}({r['msg']})")
                if "验证码" in r["msg"]:
                    break
        msg = f"✅ 签到完成：成功 {ok}，已签 {already}，失败 {fail}（共 {len(forums)} 个吧）"
        if fails:
            msg += "\n失败：" + "、".join(fails[:8])
        return msg

    async def _sign_loop(self) -> None:
        await asyncio.sleep(20)
        while True:
            try:
                target = self._next_sign_time()
                wait = (target - datetime.now()).total_seconds()
                if wait > 0:
                    await asyncio.sleep(min(wait, 3600))
                    if datetime.now() < target:
                        continue
                if self._get("sign_enabled", self._cfg_default("sign_enabled", True)):
                    logger.info("[tieba] 开始每日签到")
                    result = await self._do_sign_all()
                    self._last_sign_date = datetime.now().strftime("%Y-%m-%d")
                    self._save_state()
                    logger.info(f"[tieba] {result}")
                    await self._push(result)
                await asyncio.sleep(120)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # pragma: no cover
                logger.error(f"[tieba] 签到循环异常: {e}")
                await asyncio.sleep(600)

    def _next_sign_time(self) -> datetime:
        start = self._parse_hhmm(self._get("sign_window_start", self._cfg_default("sign_window_start", "08:00")), 8 * 60)
        end = self._parse_hhmm(self._get("sign_window_end", self._cfg_default("sign_window_end", "10:00")), 10 * 60)
        if end <= start:
            end = start + 60
        now = datetime.now()
        base = now.replace(hour=0, minute=0, second=0, microsecond=0)
        s = base + timedelta(minutes=start)
        e = base + timedelta(minutes=end)
        # 今天已经签过，直接排到明天
        if self._last_sign_date == now.strftime("%Y-%m-%d"):
            tomorrow = base + timedelta(days=1)
            return tomorrow + timedelta(minutes=start) + timedelta(
                seconds=random.randint(0, max(1, int((e - s).total_seconds())))
            )
        if now < s:
            return s + timedelta(seconds=random.randint(0, max(1, int((e - s).total_seconds()))))
        if now < e:
            return now + timedelta(seconds=random.randint(30, 600))
        return s + timedelta(days=1) + timedelta(
            seconds=random.randint(0, max(1, int((e - s).total_seconds())))
        )

    @staticmethod
    def _parse_hhmm(value: str, fallback: int) -> int:
        m = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", str(value or ""))
        if not m:
            return fallback
        return int(m.group(1)) * 60 + int(m.group(2))

    # ---------- 监控 ----------
    async def _check_monitor(self) -> List[str]:
        if not self._get("monitor_enabled", True):
            return []
        client = self._ensure_client()
        if client is None:
            return []
        forums = [f.strip() for f in (self._get("monitor_forums", []) or []) if str(f).strip()]
        if not forums:
            return []
        keywords = [str(k).strip().lower() for k in (self._get("monitor_keywords", []) or []) if str(k).strip()]
        if not keywords:
            return []
        hits: List[str] = []
        for kw in forums[:20]:
            try:
                threads = await client.get_threads(kw, 1)
            except TiebaError as e:
                logger.warning(f"[tieba] 监控 {kw} 失败: {e}")
                continue
            seen = self._seen.setdefault(kw, [])
            for t in threads:
                if t["tid"] in seen:
                    continue
                seen.append(t["tid"])
                if any(k in t["title"].lower() for k in keywords):
                    hits.append(f"【{kw}】{t['title']}\n{t['url']}")
            self._seen[kw] = seen[-500:]
        self._save_state()
        return hits

    async def _monitor_loop(self) -> None:
        await asyncio.sleep(45)
        while True:
            try:
                interval = max(10, int(self._get("monitor_interval_minutes", 30) or 30))
                hits = await self._check_monitor()
                if hits:
                    text = "🔔 贴吧新帖命中：\n" + "\n\n".join(hits[:10])
                    await self._push(text)
                await asyncio.sleep(interval * 60 + random.randint(0, 120))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # pragma: no cover
                logger.error(f"[tieba] 监控循环异常: {e}")
                await asyncio.sleep(600)

    # ---------- 生命周期 ----------
    @_on_loaded
    async def on_astrbot_loaded(self):
        if self._sign_task is None or self._sign_task.done():
            self._sign_task = asyncio.create_task(self._sign_loop())
        if self._monitor_task is None or self._monitor_task.done():
            self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.info("[tieba] 插件已加载")

    async def terminate(self):
        for task in (self._sign_task, self._monitor_task):
            if task and not task.done():
                task.cancel()
        if self._client is not None:
            await self._client.close()
        self._save_state()

    # ---------- 指令 ----------
    @filter.command("tb_help")
    async def tb_help(self, event: AstrMessageEvent):
        """贴吧插件帮助"""
        yield event.plain_result(
            "/tb_status  查看登录态和今日签到情况\n"
            "/tb_sign  立即签到\n"
            "/tb_posts <吧名>  看最新帖\n"
            "/tb_monitor on|off  开关监控\n"
            "/tb_push  把当前会话设为推送目标"
        )

    @filter.command("tb_status")
    async def tb_status(self, event: AstrMessageEvent):
        """查看贴吧登录状态"""
        client = self._ensure_client()
        if client is None:
            yield event.plain_result("❌ 未配置 BDUSS")
            return
        try:
            st = await client.check_login()
        except TiebaError as e:
            yield event.plain_result(f"❌ 检查失败：{e}")
            return
        online = st.get("is_login") in (1, True)
        forums = self._get("monitor_forums", []) or []
        yield event.plain_result(
            f"登录：{'✅ 有效' if online else '❌ 失效'}\n"
            f"签到：{'开' if self._get('sign_enabled', True) else '关'}"
            f"（{self._get('sign_window_start', '08:00')}–{self._get('sign_window_end', '10:00')}）\n"
            f"监控吧：{'、'.join(map(str, forums)) or '未设置'}\n"
            f"推送会话：{'已绑定' if self._push_session else '未绑定'}"
        )

    @filter.command("tb_sign")
    @filter.command("tb签到")
    async def tb_sign(self, event: AstrMessageEvent):
        """立即执行签到"""
        yield event.plain_result("⏳ 签到中，请稍候…")
        async with self._lock:
            result = await self._do_sign_all()
        yield event.plain_result(result)

    @filter.command("tb_posts")
    async def tb_posts(self, event: AstrMessageEvent):
        """查看某吧最新帖：/tb_posts 原神"""
        raw = event.message_str or ""
        kw = raw.split(maxsplit=1)[1].strip() if len(raw.split(maxsplit=1)) > 1 else ""
        if not kw:
            kw = (self._get("monitor_forums", []) or [""])[0]
        if not kw:
            yield event.plain_result("用法：/tb_posts 吧名")
            return
        client = self._ensure_client()
        if client is None:
            yield event.plain_result("❌ 未配置 BDUSS")
            return
        try:
            threads = await client.get_threads(str(kw), 1)
        except TiebaError as e:
            yield event.plain_result(f"❌ 抓取失败：{e}")
            return
        if not threads:
            yield event.plain_result("没抓到帖子（吧名对吗？或页面结构变了）。")
            return
        lines = [f"📋 {kw} 最新帖"]
        for t in threads[:10]:
            lines.append(f"· {t['title']}（{t['replies']} 回）\n  {t['url']}")
        yield event.plain_result("\n".join(lines))

    @filter.command("tb_monitor")
    async def tb_monitor(self, event: AstrMessageEvent):
        """开关监控：/tb_monitor on|off"""
        arg = (event.message_str or "").split(maxsplit=1)
        if len(arg) < 2 or arg[1].strip().lower() not in ("on", "off"):
            yield event.plain_result("用法：/tb_monitor on|off")
            return
        on = arg[1].strip().lower() == "on"
        if on and not (self._get("monitor_keywords", []) or []):
            yield event.plain_result("⚠️ 配置里 monitor_keywords 为空，开了也不会推送。先去填关键词。")
            return
        self.config["monitor_enabled"] = on
        self._save_state()
        yield event.plain_result(f"监控已{'开启' if on else '关闭'}")

    @filter.command("tb_push")
    async def tb_push(self, event: AstrMessageEvent):
        """绑定当前会话为推送目标"""
        try:
            self._push_session = event.unified_msg_origin
        except Exception:
            yield event.plain_result("❌ 拿不到会话标识")
            return
        self._save_state()
        yield event.plain_result("✅ 已把当前会话设为推送目标")
