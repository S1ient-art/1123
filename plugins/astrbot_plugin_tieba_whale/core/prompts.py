"""提示词与模型输出解析。"""

from __future__ import annotations

import json
import re
from typing import Dict, List

DEFAULT_PERSONA = (
    "你是一个安静、有分寸的贴吧老用户。你只说你真的读到过的东西，"
    "不确定就说不确定；不装懂、不编造帖子内容、不堆形容词。"
)

PICK_SYSTEM = """{persona}

下面是贴吧候选帖列表（JSON）。请挑出最值得深读的 {limit} 条。
只依据标题、吧名、回复数判断，不要编造内容。
输出严格 JSON：{{"picks":[{{"tid":"123","why":"一句话理由"}}]}}
如果都不值得，输出 {{"picks":[]}}。"""

JUDGE_SYSTEM = """{persona}

你在读一个贴吧帖子。根据下面的内容给出判断。
规则：
- 只根据给出的正文和楼中楼判断，没读到的不要猜。
- 正文为空或只有标题时，score 不得高于 10。
输出严格 JSON：
{{"score":0-20,"tier":"值得看|可以看|不值","reason":"为什么值得看/为什么不值，20-80字","summary":"一句话内容概括，40字内","topics":["话题词"]}}"""

DIARY_SYSTEM = """{persona}

根据今天的浏览记录写日记。
公开那本（给主人看）：散文体，150-300字，只写今天真的读到的东西，不平铺清单。
私人那本（给自己看）：150-300字，可以不那么客气，写真实的偏好、腻味、好奇。
输出严格 JSON：{{"owner":"...","self":"..."}}"""


def build_pick_prompt(persona: str, candidates: List[Dict], limit: int) -> str:
    lines = []
    for c in candidates:
        lines.append(
            json.dumps(
                {
                    "tid": c["tid"],
                    "forum": c.get("forum", ""),
                    "title": c.get("title", ""),
                    "replies": c.get("replies", 0),
                },
                ensure_ascii=False,
            )
        )
    return PICK_SYSTEM.format(persona=persona or DEFAULT_PERSONA, limit=limit) + "\n\n候选：\n" + "\n".join(lines)


def build_judge_prompt(persona: str, forum: str, title: str, content: str, floors: List[Dict]) -> str:
    body = (content or "")[:1800]
    replies = []
    for f in floors[1:9]:
        replies.append(f"[{f.get('floor')}楼 {f.get('author') or '匿名'}] {f.get('content','')[:120]}")
    text = (
        f"吧：{forum}\n标题：{title}\n\n主楼：\n{body or '（没有抓到正文）'}\n\n"
        f"楼中楼摘录：\n" + ("\n".join(replies) if replies else "（无）")
    )
    return JUDGE_SYSTEM.format(persona=persona or DEFAULT_PERSONA) + "\n\n" + text


def build_diary_prompt(persona: str, day: str, items: List[Dict], skipped: bool) -> str:
    if skipped:
        body = "今天没有逛贴吧（计划里跳过了）。"
    else:
        rows = []
        for it in items:
            rows.append(
                f"- [{it.get('forum')}] {it.get('title')}\n  档位：{it.get('tier')} 分数：{it.get('score')}\n"
                f"  概括：{it.get('summary')}\n  理由：{it.get('reason')}"
            )
        body = "\n".join(rows) or "今天没读到值得记的东西。"
    return DIARY_SYSTEM.format(persona=persona or DEFAULT_PERSONA) + f"\n\n日期：{day}\n今天的记录：\n{body}"


def extract_json(text: str) -> Dict:
    """从模型输出里抠出第一个完整 JSON 对象，失败返回 {}。"""
    if not text:
        return {}
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    if start < 0:
        return {}
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    data = json.loads(text[start : i + 1])
                    return data if isinstance(data, dict) else {}
                except Exception:
                    return {}
    return {}


def clamp_score(value, default: int = 0) -> int:
    try:
        n = int(float(value))
    except Exception:
        return default
    return max(0, min(20, n))


def normalize_tier(score: int, tier: str) -> str:
    if tier in ("值得看", "可以看", "不值"):
        # 代码兜底：分数太低不允许自称值得看
        if score < 13 and tier == "值得看":
            return "可以看"
        return tier
    if score >= 13:
        return "值得看"
    if score >= 8:
        return "可以看"
    return "不值"
