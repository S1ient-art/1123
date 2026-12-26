"""网页贴吧只读接口（aiohttp）。所有解析在 core/parse.py。"""

from __future__ import annotations

from typing import Dict, List, Optional
from urllib.parse import quote, unquote

import aiohttp

from .parse import decode, parse_thread_list, parse_thread_page
from .quota import Quota
from .traffic import Throttle

BASE = "https://tieba.baidu.com"
DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class TiebaError(Exception):
    pass


class TiebaBlocked(TiebaError):
    """撞验证码 / 412 / 频率限制。"""


class TiebaAuthError(TiebaError):
    """BDUSS 失效。"""


class QuotaExhausted(TiebaError):
    """本地配额用完。"""


class TiebaAPI:
    def __init__(
        self,
        bduss: str,
        stoken: str = "",
        user_agent: str = "",
        interval_ms: int = 1500,
        quota: Optional[Quota] = None,
        now=None,
    ):
        self.bduss = (bduss or "").strip()
        self.stoken = (stoken or "").strip()
        self.anonymous = not self.bduss
        self._prepared = False
        self.ua = user_agent or DEFAULT_UA
        self.throttle = Throttle(interval_ms)
        self.quota = quota
        self._now = now
        self._session: Optional[aiohttp.ClientSession] = None
        self._tbs: str = ""
        self._tbs_at: float = 0.0
        self.requests = 0

    def _cookie(self) -> str:
        parts = []
        if self.bduss:
            parts.append(f"BDUSS={self.bduss}")
        if self.stoken:
            parts.append(f"STOKEN={self.stoken}")
        return "; ".join(parts)

    async def start(self) -> None:
        if self._session is None:
            self._session = aiohttp.ClientSession(
                headers={
                    "User-Agent": self.ua,
                    "Cookie": self._cookie(),
                    "Referer": f"{BASE}/",
                    "Accept-Language": "zh-CN,zh;q=0.9",
                    "Accept": "text/html,application/json,*/*",
                },
                timeout=aiohttp.ClientTimeout(total=20),
            )

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    # ---------- 底层 ----------
    async def _get(self, path: str, **params) -> str:
        await self.start()
        assert self._session is not None
        if self.quota is not None:
            now = self._now() if self._now else None
            if now is not None and not self.quota.can_read(now):
                raise QuotaExhausted("本地读配额已用完，或正在熔断中")
        await self.throttle.wait()
        url = path if path.startswith("http") else f"{BASE}{path}"
        async with self._session.get(url, params=params or None) as resp:
            self.requests += 1
            if self.quota is not None and self._now:
                self.quota.note_read(self._now())
            if resp.status in (412, 429, 403):
                raise TiebaBlocked(f"HTTP {resp.status}")
            if resp.status != 200:
                raise TiebaError(f"HTTP {resp.status}")
            host = (resp.url.host or "").lower()
            raw = await resp.read()
        if host and "baidu.com" not in host:
            raise TiebaBlocked(f"被重定向到 {host}")
        if host.startswith(("passport.", "wappass.")):
            if self.anonymous:
                raise TiebaBlocked("匿名访问被要求登录/验证")
            raise TiebaAuthError("登录态失效")
        text = decode(raw)
        if any(k in text for k in ("请输入验证码", "访问过于频繁", "您的访问速度太快")):
            raise TiebaBlocked("触发验证码/频率限制")
        if not self.anonymous and "passport.baidu.com" in text and "贴吧" not in text[:2000]:
            raise TiebaAuthError("登录态失效")
        return text

    # ---------- 登录态 ----------
    async def ensure_ready(self) -> Dict:
        """登录或匿名都能跑：匿名为空 BDUSS，先访问首页拿基础 cookie。"""
        await self.start()
        if not self.anonymous:
            return await self.check_login()
        if not self._prepared:
            assert self._session is not None
            try:
                await self.throttle.wait()
                async with self._session.get(f"{BASE}/") as resp:
                    await resp.read()
                self._prepared = True
            except Exception:
                pass
        return {"is_login": 0, "anonymous": True}

    async def check_login(self) -> Dict:
        import json

        text = await self._get("/dc/common/tbs")
        try:
            data = json.loads(text)
        except Exception:
            raise TiebaBlocked("登录态接口返回异常（可能被拦截）")
        if data.get("is_login") not in (1, True):
            raise TiebaAuthError("BDUSS 已失效")
        self._tbs = data.get("tbs") or self._tbs
        return data

    # ---------- 内容 ----------
    async def get_liked_forums(self, max_pages: int = 3) -> List[str]:
        forums: List[str] = []
        import re

        for pn in range(1, max_pages + 1):
            try:
                page = await self._get("/f/like/mylike", pn=pn)
            except TiebaError:
                break
            found = 0
            for m in re.finditer(r'href="/f\?kw=([^"&]+)"[^>]*>([^<]{1,40})</a>', page):
                name = unquote(m.group(1))
                text = m.group(2).strip()
                if text and text not in ("贴吧", "更多") and text not in forums:
                    forums.append(text)
                    found += 1
            if not found:
                break
        return forums

    async def forum_threads(self, kw: str, page: int = 1) -> List[Dict]:
        pn = max(0, page - 1) * 50
        html = await self._get("/f", kw=kw, ie="utf-8", pn=pn)
        return parse_thread_list(html)

    async def thread_detail(self, tid: str, page: int = 1) -> Dict:
        html = await self._get(f"/p/{tid}", pn=max(1, page))
        data = parse_thread_page(html)
        data["tid"] = str(tid)
        data["url"] = f"{BASE}/p/{tid}"
        return data
