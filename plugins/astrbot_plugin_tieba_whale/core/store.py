"""状态与文件存储：state.json、日报、两本日记。"""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

from .util import atomic_write, load_json, read_text, save_json


class Store:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.state_path = self.root / "state.json"
        self.report_dir = self.root / "reports"
        self.diary_dir = self.root / "diary"
        self.state: Dict = {}
        self.load()

    # ---------- state ----------
    def load(self) -> None:
        data = load_json(self.state_path, {})
        if not isinstance(data, dict):
            data = {}
        self.state = data
        self.state.setdefault("plan", {})
        self.state.setdefault("seen", {})
        self.state.setdefault("quota", {})
        self.state.setdefault("targets", [])
        self.state.setdefault("strikes", 0)

    def save(self) -> None:
        try:
            save_json(self.state_path, self.state)
        except Exception:
            # 写坏了留一份备份，下次还能救我一把
            try:
                if self.state_path.exists():
                    self.state_path.replace(self.root / "state.broken.json")
            except Exception:
                pass

    # ---------- 判重 ----------
    def seen_today(self, tid: str) -> bool:
        return str(tid) in self.state.get("seen", {})

    def mark_seen(self, tids: List[str], day: str, keep_days: int = 30) -> None:
        seen = self.state.setdefault("seen", {})
        for tid in tids:
            seen[str(tid)] = day
        cutoff = (datetime.strptime(day, "%Y-%m-%d") - timedelta(days=keep_days)).strftime("%Y-%m-%d")
        self.state["seen"] = {k: v for k, v in seen.items() if str(v) >= cutoff}

    # ---------- 日报 / 日记 ----------
    def report_path(self, day: str) -> Path:
        return self.report_dir / f"{day}.md"

    def write_report(self, day: str, text: str) -> Path:
        path = self.report_path(day)
        atomic_write(path, text)
        return path

    def read_report(self, day: str) -> str:
        return read_text(self.report_path(day))

    def diary_path(self, kind: str, day: str) -> Path:
        return self.diary_dir / ("owner" if kind == "owner" else "self") / f"{day}.md"

    def write_diary(self, kind: str, day: str, text: str) -> Path:
        path = self.diary_path(kind, day)
        atomic_write(path, text)
        return path

    def read_diary(self, kind: str, day: str) -> str:
        return read_text(self.diary_path(kind, day))

    # ---------- 推送目标 ----------
    def add_target(self, umo: str) -> bool:
        targets = self.state.setdefault("targets", [])
        if not umo or umo in targets:
            return False
        targets.append(umo)
        return True

    def remove_target(self, umo: str) -> bool:
        targets = self.state.setdefault("targets", [])
        if umo in targets:
            targets.remove(umo)
            return True
        return False

    # ---------- 概览 ----------
    def summary(self) -> Dict:
        return {
            "path": str(self.root),
            "seen": len(self.state.get("seen", {})),
            "targets": list(self.state.get("targets", [])),
        }


def dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)
