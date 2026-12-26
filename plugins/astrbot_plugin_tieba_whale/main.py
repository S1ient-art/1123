"""贴吧鲸鱼 — AstrBot 入口：指令、生物钟、推送。

只读：不签到、不发帖、不回帖。
"""

from __future__ import annotations

import asyncio
import random
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star

try:
    from astrbot.api.star import register  # type: ignore
except Exception:  # pragma: no cover
    register = None  # type: ignore

try:
    from astrbot.api import AstrBotConfig  # type: ignore
except Exception:  # pragma: no cover
    AstrBotConfig = dict  # type: ignore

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

try:  # 正常情况：插件作为包加载，用相对导入
    from .core import planner, prompts
    from .core.quota import Quota, trip_for
    from .core.report import render_report
    from .core.runner import Runner
    from .core.store import Store
    from .core.tieba_api import (
        QuotaExhausted,
        TiebaAPI,
        TiebaAuthError,
        TiebaBlocked,
        TiebaError,
    )
    from .core.util import day_key
except ImportError:  # 兼容宿主以单文件方式加载 main.py
    import sys

    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    from core import planner, prompts  # type: ignore
    from core.quota import Quota, trip_for  # type: ignore
    from core.report import render_report  # type: ignore
    from core.runner import Runner  # type: ignore
    from core.store import Store  # type: ignore
    from core.tieba_api import (  # type: ignore
        QuotaExhausted,
        TiebaAPI,
        TiebaAuthError,
        TiebaBlocked,
        TiebaError,
    )
    from core.util import day_key  # type: ignore

PLUGIN_DIR = Path(__file__).parent
DATA_DIR = PLUGIN_DIR / "data"


def _on_loaded(fn):
    try:
        return filter.on_astrbot_loaded()(fn)
    except Exception:  # pragma: no cover
        return fn


COMMAND_NAMES = {"tb", "贴吧", "tieba"}


def _command_tail(message: str) -> str:
    """兼容不同宿主：message_str 可能带指令，也可能已经被剥掉指令。"""
    text = (message or "").strip()
    text = re.sub(r"^[/!！]+", "", text).strip()
    if not text:
        return ""
    first, _, rest = text.partition(" ")
    name = first.lower().split("@", 1)[0]
    if name in COMMAND_NAMES:
        return rest.strip()
    return text


def _registered(cls):
    if register is None:
        return cls
    try:
        return register("astrbot_plugin_tieba_whale", "dsh-user", "贴吧鲸鱼", "1.0.0")(cls)
    except Exception:  # pragma: no cover
        return cls


@_registered
class TiebaWhale(Star):
    def __init__(self, context: Context, config: AstrBotConfig = None):  # type: ignore
        super().__init__(context)
        self.config = config if config is not None else {}
        self.store = Store(DATA_DIR)
        self._loop_task: Optional[asyncio.Task] = None
        self._running = False

    # ---------- 配置 ----------
    def _cfg(self, key: str, default=None):
        try:
            val = self.config.get(key, default)
        except Exception:
            return default
        if val is None:
            return default
        if isinstance(val, dict) and "default" in val and len(val) <= 4:
            return val.get("default", default)
        return val

    def _quota(self) -> Quota:
        return Quota(
            self.store.state.setdefault("quota", {}),
            read_per_hour=int(self._cfg("read_per_hour", 600) or 600),
            read_per_day=int(self._cfg("read_per_day", 3000) or 3000),
            write_per_hour=int(self._cfg("write_per_hour", 12) or 12),
            write_per_day=int(self._cfg("write_per_day", 30) or 30),
        )

    async def _persona(self, umo: str = "") -> str:
        if str(self._cfg("persona_source", "astrbot")) == "custom":
            return str(self._cfg("persona_text", "") or prompts.DEFAULT_PERSONA)
        try:
            pm = getattr(self.context, "persona_manager", None)
            if pm is not None:
                persona = None
                for name in ("get_default_persona_v3", "get_default_persona"):
                    fn = getattr(pm, name, None)
                    if fn is None:
                        continue
                    try:
                        persona = fn(umo) if umo else fn()
                    except TypeError:
                        persona = fn()
                    if asyncio.iscoroutine(persona):
                        persona = await persona
                    if persona:
                        break
                text = ""
                if persona is not None:
                    for attr in ("system_prompt", "prompt", "content"):
                        text = getattr(persona, attr, "") or ""
                        if text:
                            break
                if text:
                    return str(text)[:4000]
        except Exception as e:  # pragma: no cover
            logger.debug(f"[tieba-whale] 读取人格失败: {e}")
        return str(self._cfg("persona_text", "") or prompts.DEFAULT_PERSONA)

    # ---------- 模型 ----------
    async def _llm(self, prompt: str, umo: str = "") -> str:
        provider = None
        try:
            if umo:
                try:
                    provider = self.context.get_using_provider(umo=umo)
                except TypeError:
                    provider = self.context.get_using_provider()
            else:
                provider = self.context.get_using_provider()
        except Exception as e:  # pragma: no cover
            logger.warning(f"[tieba-whale] 取模型失败: {e}")
            return ""
        if provider is None:
            return ""
        try:
            resp = await provider.text_chat(prompt=prompt, session_id="tieba_whale", contexts=[])
            return getattr(resp, "completion_text", "") or ""
        except Exception as e:  # pragma: no cover
            logger.warning(f"[tieba-whale] 模型调用失败: {e}")
            return ""

    # ---------- 一轮 ----------
    async def run_round(self, umo: str = "", manual: bool = True) -> dict:
        if self._running:
            return {"ok": False, "error": "正在逛了，等这轮结束"}
        self._running = True
        api = TiebaAPI(
            bduss=str(self._cfg("tieba_bduss", "") or ""),
            stoken=str(self._cfg("tieba_stoken", "") or ""),
            user_agent=str(self._cfg("user_agent", "") or ""),
            interval_ms=int(self._cfg("request_interval_ms", 1500) or 1500),
            quota=self._quota(),
            now=datetime.now,
        )
        result = {"ok": False, "error": "未知错误"}
        try:
            await api.start()
            persona = await self._persona(umo)
            runner = Runner(api, self.store, self._cfg, lambda p: self._llm(p, umo), persona, logger.info)
            timeout = max(3, int(self._cfg("run_timeout_minutes", 20) or 20)) * 60
            result = await asyncio.wait_for(runner.run_once(manual=manual), timeout=timeout)
        except asyncio.TimeoutError:
            result = {"ok": False, "error": "这一轮超时了"}
        except (TiebaAuthError, TiebaBlocked, QuotaExhausted, TiebaError) as e:
            result = {"ok": False, "error": f"贴吧请求失败：{e}"}
        except Exception as e:  # pragma: no cover
            logger.exception(f"[tieba-whale] 运行异常: {e}")
            result = {"ok": False, "error": f"未知错误：{e}"}
        finally:
            await api.close()
            self._running = False

        err = str(result.get("error") or "")
        if err.startswith("被风控") or "被风控拦下" in err or "验证码" in err:
            strikes = int(self.store.state.get("strikes", 0) or 0) + 1
            self.store.state["strikes"] = strikes
            self._quota().trip(datetime.now(), trip_for(strikes))
        elif result.get("ok"):
            self.store.state["strikes"] = 0
        self.store.save()
        return result

    # ---------- 推送 ----------
    async def _push(self, text: str) -> int:
        targets = list(self.store.state.get("targets", []) or [])
        if not targets or not text or MessageChain is None or Plain is None:
            return 0
        sent = 0
        for target in targets:
            try:
                await self.context.send_message(target, MessageChain([Plain(text)]))
                sent += 1
            except Exception as e:  # pragma: no cover
                logger.warning(f"[tieba-whale] 推送 {target} 失败: {e}")
        return sent

    # ---------- 生物钟 ----------
    @_on_loaded
    async def on_astrbot_loaded(self):
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._loop())
        logger.info("[tieba-whale] 已加载")

    async def terminate(self):
        if self._loop_task and not self._loop_task.done():
            self._loop_task.cancel()
        self.store.save()

    async def _loop(self) -> None:
        await asyncio.sleep(30)
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # pragma: no cover
                logger.error(f"[tieba-whale] 调度异常: {e}")
            await asyncio.sleep(30)

    def _ensure_plan(self) -> dict:
        now = datetime.now()
        day = day_key(now)
        plan = self.store.state.get("plan") or {}
        if plan.get("date") != day:
            windows = planner.parse_windows(str(self._cfg("schedule_windows", "20:00-24:00") or ""))
            if not windows:
                windows = planner.parse_windows("20:00-24:00")
            try:
                max_wakes = int(self._cfg("max_wakes", 1))
            except Exception:
                max_wakes = 1
            try:
                min_gap = int(self._cfg("min_gap_minutes", 10))
            except Exception:
                min_gap = 10
            try:
                skip_chance = float(self._cfg("skip_chance", 0.3))
            except Exception:
                skip_chance = 0.3
            plan = planner.plan_day(
                now.date(),
                windows,
                max_wakes=max_wakes,
                min_gap_minutes=min_gap,
                skip_chance=max(0.0, min(1.0, skip_chance)),
                rng=random.Random(),
            )
            self.store.state["plan"] = plan
            self.store.save()
            logger.info(f"[tieba-whale] 今日计划: {plan}")
        return plan

    async def _tick(self) -> None:
        if not self._cfg("auto_enabled", True):
            return
        plan = self._ensure_plan()
        now = datetime.now()

        if plan.get("skipped"):
            if not plan.get("skip_noted"):
                plan["skip_noted"] = True
                self.store.save()
                if self._cfg("write_diary", True):
                    persona = await self._persona()
                    raw = await self._llm(prompts.build_diary_prompt(persona, day_key(now), [], True))
                    data = prompts.extract_json(raw)
                    text = str(data.get("self") or "今天没逛贴吧，没什么想记的。")
                    self.store.write_diary("self", day_key(now), text + "\n")
            return

        iso = planner.due_wake(plan, now)
        if not iso:
            return
        planner.mark_done(plan, iso)
        self.store.save()
        logger.info(f"[tieba-whale] 醒来，执行 {iso}")
        result = await self.run_round(manual=False)
        if result.get("push"):
            text = result["push"]
            if result.get("report"):
                text += f"\n\n日报：{self.store.report_path(day_key(now))}"
            await self._push(text)
        elif result.get("error"):
            logger.warning(f"[tieba-whale] 这一轮失败: {result['error']}")

    # ---------- 指令 ----------
    def _allowed(self, event: AstrMessageEvent) -> bool:
        if not self._cfg("group_admin_only", True):
            return True
        try:
            gid = event.get_group_id()
        except Exception:
            gid = ""
        if not gid:
            return True
        try:
            return bool(event.is_admin())
        except Exception:
            return False

    @filter.command("tb")
    async def tb(self, event: AstrMessageEvent):
        async for res in self._dispatch(event):
            yield res

    @filter.command("贴吧")
    async def tb_cn(self, event: AstrMessageEvent):
        async for res in self._dispatch(event):
            yield res

    async def _dispatch(self, event: AstrMessageEvent):
        tail = _command_tail(event.message_str)
        tokens = tail.split()
        sub = tokens[0] if tokens else "帮助"
        umo = getattr(event, "unified_msg_origin", "") or ""

        if sub in ("帮助", "help", "?", "？"):
            yield event.plain_result(
                "/tb 状态 → 账号、作息、今日计划\n"
                "/tb 现在逛 → 立刻跑一轮（不占自动额度）\n"
                "/tb 看 <帖子ID> → 读一个帖子\n"
                "/tb 日报 [日期] → 今天的日报\n"
                "/tb 日记 [日期] → 两本日记（私聊可用）\n"
                "/tb 订阅 / 退订 / 推送 → 管理推送目标\n"
                "/tb 体检 → 登录态与配置自检\n"
                "/tb 额度 → 今天的读配额与熔断\n"
                "/tb 重置计划 → 按新作息重排今天"
            )
            return

        if sub in ("状态", "status"):
            plan = self.store.state.get("plan") or {}
            yield event.plain_result(
                f"登录：{'已配置 BDUSS' if self._cfg('tieba_bduss', '') else '匿名只读（不登录）'}\n"
                f"自动逛：{'开' if self._cfg('auto_enabled', True) else '关'}"
                f"（{self._cfg('schedule_windows', '20:00-24:00')}，每天 {self._cfg('max_wakes', 1)} 次）\n"
                f"今天：{'跳过（不想逛）' if plan.get('skipped') else f'剩余 {planner.remaining(plan)} 次'}\n"
                f"下次：{planner.next_wake(plan) or '—'}\n"
                f"推送目标：{len(self.store.state.get('targets', []))} 个"
            )
            return

        if sub in ("现在逛", "run", "逛"):
            if not self._allowed(event):
                yield event.plain_result("群聊里只有管理员能触发这一轮。")
                return
            yield event.plain_result("⏳ 去逛了，稍等…")
            result = await self.run_round(umo, manual=True)
            yield event.plain_result(self._render_result(result))
            return

        if sub == "看":
            if len(tokens) < 2:
                yield event.plain_result("用法：/tb 看 帖子ID（例如 /tb 看 123456789）")
                return
            if not self._allowed(event):
                yield event.plain_result("群聊里只有管理员能触发。")
                return
            tid = tokens[1]
            api = TiebaAPI(
                bduss=str(self._cfg("tieba_bduss", "") or ""),
                stoken=str(self._cfg("tieba_stoken", "") or ""),
                user_agent=str(self._cfg("user_agent", "") or ""),
                interval_ms=int(self._cfg("request_interval_ms", 1500) or 1500),
                quota=self._quota(),
                now=datetime.now,
            )
            try:
                await api.start()
                await api.ensure_ready()
                detail = await api.thread_detail(tid)
                floors = detail.get("floors") or []
                body = floors[0]["content"] if floors else ""
                data = prompts.extract_json(
                    await self._llm(
                        prompts.build_judge_prompt(await self._persona(umo), "", detail.get("title", ""), body, floors),
                        umo,
                    )
                )
                score = prompts.clamp_score(data.get("score"), 0)
                yield event.plain_result(
                    f"{detail.get('title','')}\n"
                    f"{detail.get('url','')}\n\n"
                    f"档位：{prompts.normalize_tier(score, str(data.get('tier') or ''))}（{score}/20）\n"
                    f"概括：{data.get('summary','') or '—'}\n"
                    f"理由：{data.get('reason','') or '—'}\n"
                    f"正文：{(body or '未抓到正文')[:600]}"
                )
            except (TiebaAuthError, TiebaBlocked, QuotaExhausted, TiebaError) as e:
                yield event.plain_result(f"❌ {e}")
            finally:
                await api.close()
            return

        if sub == "日报":
            day = tokens[1] if len(tokens) > 1 else day_key()
            text = self.store.read_report(day)
            yield event.plain_result(text[:1800] if text else f"{day} 还没有日报。")
            return

        if sub == "日记":
            try:
                gid = event.get_group_id()
            except Exception:
                gid = ""
            if gid and self._cfg("diary_private_only", True):
                yield event.plain_result("日记只在私聊看。")
                return
            day = tokens[1] if len(tokens) > 1 else day_key()
            owner = self.store.read_diary("owner", day)
            own = self.store.read_diary("self", day)
            if not owner and not own:
                yield event.plain_result(f"{day} 还没有日记。")
                return
            yield event.plain_result(f"《给你的信》\n{owner or '—'}\n\n《给自己的》\n{own or '—'}")
            return

        if sub == "订阅":
            ok = self.store.add_target(umo)
            self.store.save()
            yield event.plain_result("✅ 这个会话已加入推送" if ok else "这个会话本来就在推送列表里。")
            return

        if sub == "退订":
            ok = self.store.remove_target(umo)
            self.store.save()
            yield event.plain_result("已退订。" if ok else "这个会话不在推送列表里。")
            return

        if sub == "推送":
            targets = self.store.state.get("targets", []) or []
            yield event.plain_result(
                "推送目标：\n" + ("\n".join(f"· {t}" for t in targets) if targets else "（空）")
            )
            return

        if sub == "体检":
            lines = ["贴吧鲸鱼体检"]
            lines.append(f"- BDUSS：{'已配置' if self._cfg('tieba_bduss', '') else '未填（匿名只读模式）'}")
            try:
                api = TiebaAPI(
                    bduss=str(self._cfg("tieba_bduss", "") or ""),
                    stoken=str(self._cfg("tieba_stoken", "") or ""),
                    interval_ms=int(self._cfg("request_interval_ms", 1500) or 1500),
                )
                await api.start()
                try:
                    await api.ensure_ready()
                    lines.append("- 登录态：✅ 有效" if not api.anonymous else "- 登录态：匿名只读")
                finally:
                    await api.close()
            except Exception as e:
                lines.append(f"- 登录态：❌ {e}")
            lines.append(f"- 模型：{'可用' if await self._llm('回复 ok', umo) else '不可用（会走兜底判断）'}")
            lines.append(f"- 监视吧：{', '.join(map(str, self._cfg('forums', []) or [])) or '（自动读关注吧）'}")
            lines.append(f"- 推送目标：{len(self.store.state.get('targets', []))} 个")
            lines.append(f"- 数据目录：{DATA_DIR}")
            yield event.plain_result("\n".join(lines))
            return

        if sub == "额度":
            st = self._quota().status(datetime.now())
            yield event.plain_result(
                f"读：{st['read']['hour']}/{st['read']['limit_hour']} 时，"
                f"{st['read']['day']}/{st['read']['limit_day']} 天\n"
                f"熔断剩余：{st['breaker_seconds']} 秒"
            )
            return

        if sub == "重置计划":
            self.store.state["plan"] = {}
            self.store.save()
            yield event.plain_result("已清空今天的计划，下一次 tick 按新作息重排。")
            return

        yield event.plain_result("不认识的子命令，发 /tb 帮助 看看。")

    def _render_result(self, result: dict) -> str:
        if not result.get("ok"):
            return f"❌ {result.get('error') or '什么都没读到'}"
        items = result.get("items") or []
        if not items:
            return "今天没捞到值得读的帖子。"
        lines = [f"读了 {len(items)} 条："]
        for it in items:
            lines.append(f"[{it.get('score',0)}/20] {it.get('title','')}\n{it.get('url','')}")
        return "\n".join(lines)[:1800]
