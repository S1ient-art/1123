# -*- coding: utf-8 -*-
"""AstrBot 插件：三端共享记忆中枢（memory_hub）

把 AstrBot 接到本机 127.0.0.1:7799 的事实库：
- 注入：每轮对话前按用户消息检索相关事实，追加进 system prompt
- 回写：用户消息里出现新的持久事实时，写入中枢（带频控与规则过滤）

不做的事：不写原始聊天记录、不写情绪/人格、不碰天使之魂的库。
"""
import re
import time

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star

try:
    from astrbot.api import logger
except Exception:  # noqa: BLE001
    import logging

    logger = logging.getLogger("memory_hub")

try:
    import aiohttp
except Exception:  # noqa: BLE001
    aiohttp = None
    import json as _json
    import urllib.request as _urllib


DEFAULTS = {
    "hub_url": "http://127.0.0.1:7799",
    "inject_enabled": True,
    "inject_limit": 6,
    "writeback_enabled": True,
    "write_per_10min": 3,
    "min_chars": 8,
    "max_chars": 120,
}

# 第一人称、陈述性，才当作"可能的事实"
FACT_HINTS = (
    "我喜欢", "我不喜欢", "我习惯", "我住在", "我在", "我在做", "我最近",
    "我的", "我是", "我每天", "我常常", "我一般", "我准备", "我打算",
    "我养了", "我在学", "我在玩", "我上班", "我上学", "我作息",
)
# 明确不写的内容
DENY = re.compile(r"(密码|验证码|支付|银行卡|身份证|住址|门牌|手机号|身份证号)")


class MemoryHub(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self._writes = {}  # umo -> [ts]

    def _c(self, key, default=None):
        v = self.config.get(key)
        return v if v is not None else DEFAULTS.get(key, default)

    @property
    def hub(self) -> str:
        return str(self._c("hub_url") or "http://127.0.0.1:7799").rstrip("/")

    # ---------------- HTTP ----------------
    async def _get(self, path: str):
        url = self.hub + path
        if aiohttp is not None:
            timeout = aiohttp.ClientTimeout(total=4)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.get(url) as r:
                    if r.status != 200:
                        return None
                    return await r.json()
        with _urllib.urlopen(url, timeout=4) as r:
            return _json.loads(r.read().decode("utf-8"))

    async def _post(self, path: str, data: dict):
        url = self.hub + path
        if aiohttp is not None:
            timeout = aiohttp.ClientTimeout(total=4)
            async with aiohttp.ClientSession(timeout=timeout) as s:
                async with s.post(url, json=data) as r:
                    return r.status == 200
        req = _urllib.Request(
            url, data=_json.dumps(data).encode("utf-8"),
            headers={"content-type": "application/json"},
        )
        with _urllib.urlopen(req, timeout=4) as r:
            return r.status == 200

    # ---------------- 注入 ----------------
    @filter.on_llm_request()
    async def inject_memories(self, event: AstrMessageEvent, req):
        if not self._c("inject_enabled"):
            return
        text = (getattr(event, "message_str", "") or "").strip()
        if len(text) < 2:
            return
        try:
            import urllib.parse

            q = urllib.parse.quote(text[:60])
            data = await self._get(f"/v1/search?q={q}&limit={int(self._c('inject_limit'))}")
            items = (data or {}).get("items") or []
            if not items:
                return
            lines = [f"- {x.get('text', '')}" for x in items if x.get("text")]
            if not lines:
                return
            block = (
                "\n\n[三端共享记忆 · 与当前用户相关的事实]\n"
                + "\n".join(lines[: int(self._c("inject_limit"))])
                + "\n（可自然引用，不必逐条复述；与用户当前说法冲突时以用户为准）"
            )
            sp = getattr(req, "system_prompt", "") or ""
            req.system_prompt = sp + block
        except Exception:  # noqa: BLE001
            logger.warning("[memory_hub] 注入失败", exc_info=True)

    # ---------------- 回写 ----------------
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def capture_fact(self, event: AstrMessageEvent):
        if not self._c("writeback_enabled"):
            return
        text = (getattr(event, "message_str", "") or "").strip()
        if not self._is_fact(text):
            return
        umo = getattr(event, "unified_msg_origin", "") or "unknown"
        now = time.time()
        recent = [t for t in self._writes.get(umo, []) if now - t < 600]
        if len(recent) >= int(self._c("write_per_10min")):
            return
        recent.append(now)
        self._writes[umo] = recent
        try:
            await self._post("/v1/memories", {
                "text": text[: int(self._c("max_chars"))],
                "tags": ["auto"],
                "source": "astrbot",
                "source_ref": umo[:120],
            })
        except Exception:  # noqa: BLE001
            logger.warning("[memory_hub] 回写失败", exc_info=True)

    def _is_fact(self, text: str) -> bool:
        if not text or DENY.search(text):
            return False
        n = len(text)
        if n < 3 or n > int(self._c("max_chars")):
            return False
        if text.endswith(("?", "？")):
            return False
        if not any(h in text for h in FACT_HINTS):
            return False
        # 短句只在强提示词下才收（"我住在无锡" 5 字也该收）
        strong = ("我住在", "我喜欢", "我不喜欢", "我习惯", "我每天", "我是", "我在学", "我住在")
        if n < int(self._c("min_chars")) and not any(x in text for x in strong):
            return False
        return True
