"""贴吧 HTML 解析（纯函数，可离线测试）。"""

from __future__ import annotations

import html as html_lib
import json
import re
from typing import Dict, List

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t\u3000]+")


def decode(raw: bytes) -> str:
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def clean_text(text: str) -> str:
    text = re.sub(r"(?i)<br\s*/?>", "\n", text or "")
    text = re.sub(r"(?i)</p>", "\n", text)
    text = _TAG_RE.sub("", text)
    text = html_lib.unescape(text)
    text = _WS_RE.sub(" ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _field(block: str) -> Dict:
    m = re.search(r"data-field='(\{.*?\})'", block)
    if not m:
        return {}
    try:
        return json.loads(m.group(1))
    except Exception:
        return {}


def parse_thread_list(page: str) -> List[Dict]:
    """吧页面 -> [{tid,title,author,replies}]"""
    items: List[Dict] = []
    seen = set()
    blocks = re.split(r'(?=<li[^>]*class="[^"]*\bj_thread_list\b)', page or "")
    for block in blocks[1:]:
        field = _field(block)
        tid = str(field.get("id") or "")
        author = str(field.get("author_name") or "")
        try:
            replies = int(field.get("reply_num") or 0)
        except Exception:
            replies = 0
        title = ""
        m = re.search(r'<a[^>]*class="[^"]*j_th_tit[^"]*"[^>]*>(.*?)</a>', block, re.S)
        if m:
            title = clean_text(m.group(1))
        if not title:
            m = re.search(r'<a[^>]*title="([^"]{1,160})"[^>]*href="/p/(\d+)"', block)
            if m:
                title, tid = clean_text(m.group(1)), m.group(2)
        if not tid:
            m = re.search(r'href="/p/(\d+)"', block)
            if m:
                tid = m.group(1)
        if not title or not tid or tid in seen:
            continue
        seen.add(tid)
        items.append({"tid": tid, "title": title, "author": author, "replies": replies})
    return items


def parse_thread_page(page: str) -> Dict:
    """帖子页 -> {title, floors:[{floor,author,content}], images:[urls]}"""
    title = ""
    m = re.search(r'<h1[^>]*class="[^"]*core_title_txt[^"]*"[^>]*>(.*?)</h1>', page or "", re.S)
    if m:
        title = clean_text(m.group(1))
    if not title:
        m = re.search(r"<title>(.*?)</title>", page or "", re.S)
        if m:
            title = clean_text(m.group(1)).replace("_百度贴吧", "").replace("_贴吧", "").strip()

    floors: List[Dict] = []
    parts = re.split(r'(?=<div[^>]*class="[^"]*\bl_post\b)', page or "")
    for idx, block in enumerate(parts[1:], start=1):
        field = _field(block)
        author = ""
        try:
            author = str((field.get("author") or {}).get("user_name") or "")
        except Exception:
            author = ""
        if not author:
            m = re.search(r'"user_name":"([^"]+)"', block)
            author = m.group(1) if m else ""
        content = ""
        m = re.search(r'<div[^>]*class="[^"]*d_post_content[^"]*"[^>]*>(.*?)</div>', block, re.S)
        if m:
            content = clean_text(m.group(1))
        if not content:
            continue
        floor = idx
        m = re.search(r"(\d+)\s*楼", block)
        if m:
            try:
                floor = int(m.group(1))
            except Exception:
                pass
        floors.append({"floor": floor, "author": author, "content": content})

    if not floors:
        # 兜底：页面结构变化时至少把正文块捞出来
        for i, m in enumerate(
            re.finditer(r'<div[^>]*class="[^"]*d_post_content[^"]*"[^>]*>(.*?)</div>', page or "", re.S)
        ):
            text = clean_text(m.group(1))
            if text:
                floors.append({"floor": i + 1, "author": "", "content": text})

    images = re.findall(r'<img[^>]*class="[^"]*BDE_Image[^"]*"[^>]*src="([^"]+)"', page or "")
    return {"title": title, "floors": floors, "images": images}
