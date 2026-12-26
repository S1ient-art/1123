"""一轮浏览流水线：捞候选 → 挑 → 深读 → 判断 → 写日报/日记。"""

from __future__ import annotations

from typing import Awaitable, Callable, Dict, List, Optional

from . import prompts
from .quota import Quota
from .report import push_summary, render_report
from .store import Store
from .tieba_api import QuotaExhausted, TiebaAPI, TiebaAuthError, TiebaBlocked, TiebaError
from .util import day_key, truncate

CfgGet = Callable[[str, object], object]
LLM = Callable[[str], Awaitable[str]]


class Runner:
    def __init__(
        self,
        api: TiebaAPI,
        store: Store,
        cfg: CfgGet,
        llm: LLM,
        persona: str = "",
        log=None,
    ):
        self.api = api
        self.store = store
        self.cfg = cfg
        self.llm = llm
        self.persona = persona or prompts.DEFAULT_PERSONA
        self.log = log or (lambda msg: None)

    # ---------- 候选 ----------
    async def _forums(self) -> List[str]:
        forums = [str(x).strip() for x in (self.cfg("forums", []) or []) if str(x).strip()]
        if forums:
            return forums[:6]
        if getattr(self.api, "anonymous", False):
            return []
        try:
            liked = await self.api.get_liked_forums()
        except TiebaError as e:
            self.log(f"读取关注吧失败：{e}")
            return []
        return liked[:6]

    async def _candidates(self, forums: List[str]) -> List[Dict]:
        exclude = [str(x).strip().lower() for x in (self.cfg("exclude_keywords", []) or []) if str(x).strip()]
        only = [str(x).strip().lower() for x in (self.cfg("include_keywords", []) or []) if str(x).strip()]
        out: List[Dict] = []
        seen_tids = set()
        for forum in forums:
            try:
                threads = await self.api.forum_threads(forum, 1)
            except TiebaError as e:
                self.log(f"抓 {forum} 失败：{e}")
                if isinstance(e, (TiebaBlocked, TiebaAuthError, QuotaExhausted)):
                    raise
                continue
            for t in threads:
                tid = str(t.get("tid") or "")
                if not tid or tid in seen_tids:
                    continue
                if self.store.seen_today(tid):
                    continue
                title = str(t.get("title") or "")
                low = title.lower()
                if exclude and any(k in low for k in exclude):
                    continue
                if only and not any(k in low for k in only):
                    continue
                t = dict(t)
                t["forum"] = forum
                t["url"] = f"https://tieba.baidu.com/p/{tid}"
                seen_tids.add(tid)
                out.append(t)
        out.sort(key=lambda x: int(x.get("replies") or 0), reverse=True)
        cap = max(5, min(60, int(self.cfg("candidates_per_run", 5) or 5) * 6))
        return out[:cap]

    # ---------- 挑 ----------
    async def _pick(self, candidates: List[Dict]) -> List[Dict]:
        limit = max(1, min(5, int(self.cfg("deep_read", 3) or 3)))
        if not candidates:
            return []
        if self.cfg("use_llm", True):
            raw = await self._safe_llm(prompts.build_pick_prompt(self.persona, candidates, limit))
            data = prompts.extract_json(raw)
            picks = data.get("picks") if isinstance(data, dict) else None
            if isinstance(picks, list):
                by_tid = {c["tid"]: c for c in candidates}
                chosen = []
                for p in picks:
                    tid = str((p or {}).get("tid") or "")
                    if tid in by_tid and by_tid[tid] not in chosen:
                        chosen.append(by_tid[tid])
                    if len(chosen) >= limit:
                        break
                if chosen:
                    return chosen
        return candidates[:limit]

    # ---------- 深读 ----------
    async def _judge(self, forum: str, cand: Dict) -> Optional[Dict]:
        try:
            detail = await self.api.thread_detail(cand["tid"])
        except TiebaError as e:
            self.log(f"读帖 {cand['tid']} 失败：{e}")
            if isinstance(e, (TiebaBlocked, TiebaAuthError, QuotaExhausted)):
                raise
            return None

        title = detail.get("title") or cand.get("title") or ""
        floors = detail.get("floors") or []
        content = floors[0]["content"] if floors else ""
        item = {
            "forum": forum,
            "tid": str(cand["tid"]),
            "title": title,
            "url": detail.get("url") or cand.get("url") or "",
            "score": 0,
            "tier": "可以看",
            "reason": "",
            "summary": "",
            "topics": [],
            "read_chars": len(content),
        }

        # 硬兜底：没正文最多「可以看」
        if len(content.strip()) < 20:
            item.update(
                score=6,
                tier="可以看",
                reason="只抓到标题/极短正文，无法判断内容质量",
                summary=truncate(title, 40),
            )
            return item

        if self.cfg("use_llm", True):
            raw = await self._safe_llm(prompts.build_judge_prompt(self.persona, forum, title, content, floors))
            data = prompts.extract_json(raw)
            if data:
                score = prompts.clamp_score(data.get("score"), 8)
                item.update(
                    score=score,
                    tier=prompts.normalize_tier(score, str(data.get("tier") or "")),
                    reason=truncate(str(data.get("reason") or ""), 120),
                    summary=truncate(str(data.get("summary") or ""), 60),
                    topics=[truncate(str(x), 12) for x in (data.get("topics") or [])][:5],
                )
                return item

        # 模型不可用：给一个保守的兜底
        item.update(
            score=min(12, 6 + min(6, len(content) // 400)),
            tier="可以看",
            reason="模型不可用，按正文长度给出的保守判断",
            summary=truncate(content.replace("\n", " "), 60),
        )
        return item

    async def _safe_llm(self, prompt: str) -> str:
        try:
            return await self.llm(prompt) or ""
        except Exception as e:
            self.log(f"模型调用失败：{e}")
            return ""

    # ---------- 日记 ----------
    async def _diaries(self, day: str, items: List[Dict], skipped: bool) -> None:
        if not self.cfg("write_diary", True):
            return
        raw = await self._safe_llm(prompts.build_diary_prompt(self.persona, day, items, skipped))
        data = prompts.extract_json(raw)
        owner = str(data.get("owner") or "").strip()
        own = str(data.get("self") or "").strip()
        if not owner and not own:
            # 兜底：不写文学化的东西，只记事实
            titles = "、".join(i.get("title", "")[:20] for i in items[:5]) or "没有值得记的"
            owner = f"今天在贴吧看了：{titles}。"
            own = owner
        if owner:
            self.store.write_diary("owner", day, owner + "\n")
        if own:
            self.store.write_diary("self", day, own + "\n")

    # ---------- 主流程 ----------
    async def run_once(self, manual: bool = False) -> Dict:
        day = day_key()
        result: Dict = {"ok": False, "day": day, "items": [], "report": "", "push": "", "error": ""}

        try:
            await self.api.ensure_ready()
            forums = await self._forums()
            if not forums:
                if getattr(self.api, "anonymous", False):
                    result["error"] = "匿名模式必须在配置 forums 里填吧名（读不到你关注的吧）"
                else:
                    result["error"] = "没有可逛的吧（配置 forums，或账号没有关注吧）"
                return result

            candidates = await self._candidates(forums)
            self.log(f"候选 {len(candidates)} 条")
            if not candidates:
                self.store.write_report(day, render_report(day, [], self.cfg("report_detail", "full")))
                result.update(ok=True, push="")
                return result

            picks = await self._pick(candidates)
            items: List[Dict] = []
            for cand in picks:
                item = await self._judge(cand.get("forum", ""), cand)
                if item:
                    items.append(item)

            items.sort(key=lambda x: int(x.get("score") or 0), reverse=True)
            detail = str(self.cfg("report_detail", "full") or "full")
            report = render_report(day, items, detail)
            if report:
                self.store.write_report(day, report)
            await self._diaries(day, items, skipped=False)

            self.store.mark_seen([i["tid"] for i in items], day)
            result.update(ok=True, items=items, report=report, push=push_summary(day, items))
            return result
        except TiebaAuthError as e:
            result["error"] = f"登录失效：{e}"
        except TiebaBlocked as e:
            result["error"] = f"被风控拦下：{e}"
        except QuotaExhausted as e:
            result["error"] = f"配额用完：{e}"
        except TiebaError as e:
            result["error"] = f"贴吧请求失败：{e}"
        except Exception as e:  # pragma: no cover
            result["error"] = f"未知错误：{e}"
        return result
