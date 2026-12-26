"""日报与推送摘要排版。"""

from __future__ import annotations

from typing import Dict, List

from .util import truncate


def render_report(day: str, items: List[Dict], detail: str = "full") -> str:
    if detail == "none":
        return ""
    lines = [f"# 贴吧日报 {day}", ""]
    if not items:
        lines.append("今天没有值得记下的帖子。")
        return "\n".join(lines).strip() + "\n"

    for it in items:
        lines.append(f"### {it.get('tid','')}")
        lines.append(f"- 吧：{it.get('forum','')}")
        lines.append(f"- 标题：{it.get('title','')}")
        lines.append(f"- 档位：{it.get('tier','')}（{it.get('score',0)}/20）")
        if detail == "full":
            lines.append(f"- 概括：{it.get('summary','')}")
            lines.append(f"- 理由：{it.get('reason','')}")
            if it.get("topics"):
                lines.append("- 话题：" + "、".join(map(str, it["topics"])))
        lines.append(f"- 链接：{it.get('url','')}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def push_summary(day: str, items: List[Dict], max_len: int = 300) -> str:
    good = [i for i in items if i.get("tier") == "值得看"]
    if not good:
        return ""
    lines = [f"今天在贴吧读到 {len(good)} 条值得看的："]
    for it in good[:3]:
        lines.append(f"· {it.get('title','')}\n  {it.get('url','')}")
    return truncate("\n".join(lines), max_len)


def brief(items: List[Dict]) -> str:
    if not items:
        return "今天没读到值得说的。"
    rows = []
    for it in items[:5]:
        rows.append(f"[{it.get('score',0)}/20] {it.get('title','')}")
    return "\n".join(rows)
