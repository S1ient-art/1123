"""生物钟：窗口内随机醒来、可能今天不逛、计划落盘不重抽。

纯标准库，可离线单测。
"""

from __future__ import annotations

import random
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

MAX_CANDIDATE_MINUTES = 20000
GRACE_MINUTES = 10  # 迟到唤醒的宽限


def parse_windows(text: str) -> List[Tuple[int, int]]:
    """把 '20:00-24:00,12:00-14:00' 解析成分钟区间。

    end 跨午夜时自动 +1440（例如 22:00-02:00 -> (1320, 1560)）。
    非法片段会被跳过；全部非法时返回空列表。
    """
    result: List[Tuple[int, int]] = []
    for part in str(text or "").replace("；", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if "-" not in part:
            continue
        a, b = part.split("-", 1)
        try:
            start = _hhmm(a)
            end = _hhmm(b)
        except ValueError:
            continue
        if start == end:
            continue
        if end < start:
            end += 1440
        result.append((start, end))
    return result


def _hhmm(value: str) -> int:
    value = value.strip()
    if value in ("24:00", "24:0", "24"):
        return 1440
    parts = value.split(":")
    if len(parts) != 2:
        raise ValueError(value)
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(value)
    return h * 60 + m


def _circular_gap(a: int, b: int) -> int:
    d = abs(a - b) % 1440
    return min(d, 1440 - d)


def plan_day(
    day: date,
    windows: Sequence[Tuple[int, int]],
    max_wakes: int,
    min_gap_minutes: int,
    skip_chance: float,
    rng: random.Random,
) -> Dict:
    """生成当天计划。max_wakes<=0 表示不自动醒。"""
    plan = {"date": day.isoformat(), "wakes": [], "index": 0, "skipped": False}
    if max_wakes <= 0 or not windows:
        return plan

    if skip_chance > 0 and rng.random() < skip_chance:
        plan["skipped"] = True
        return plan

    candidates: List[int] = []
    for start, end in windows:
        end = end if end > start else end + 1440
        for m in range(start, end):
            if len(candidates) >= MAX_CANDIDATE_MINUTES:
                break
            candidates.append(m % 1440)
        if len(candidates) >= MAX_CANDIDATE_MINUTES:
            break
    if not candidates:
        return plan

    rng.shuffle(candidates)
    chosen: List[int] = []
    for m in candidates:
        if len(chosen) >= max_wakes:
            break
        if all(_circular_gap(m, c) >= min_gap_minutes for c in chosen):
            chosen.append(m)
    chosen.sort()

    base = datetime(day.year, day.month, day.day)
    plan["wakes"] = [
        (base + timedelta(minutes=m)).isoformat(timespec="minutes") for m in chosen
    ]
    return plan


def parse_iso(value: str) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value))
    except Exception:
        return None


def due_wake(plan: Dict, now: datetime, grace_minutes: int = GRACE_MINUTES) -> Optional[str]:
    """返回当前该触发的那次唤醒（ISO 字符串），没有则 None。

    迟到超过宽限的不补；已触发过的由 index 跳过。
    """
    wakes = plan.get("wakes") or []
    index = int(plan.get("index") or 0)
    for i in range(index, len(wakes)):
        dt = parse_iso(wakes[i])
        if dt is None:
            continue
        if dt > now:
            return None
        if now - dt <= timedelta(minutes=grace_minutes):
            return wakes[i]
        # 迟到的太久了，跳过这一次
        plan["index"] = i + 1
    return None


def mark_done(plan: Dict, iso: str) -> None:
    wakes = plan.get("wakes") or []
    try:
        plan["index"] = wakes.index(iso) + 1
    except ValueError:
        plan["index"] = int(plan.get("index") or 0) + 1


def next_wake(plan: Dict) -> Optional[str]:
    wakes = plan.get("wakes") or []
    index = int(plan.get("index") or 0)
    return wakes[index] if index < len(wakes) else None


def remaining(plan: Dict) -> int:
    wakes = plan.get("wakes") or []
    return max(0, len(wakes) - int(plan.get("index") or 0))
