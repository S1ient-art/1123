"""读/写配额、冷却与熔断。纯标准库。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, Optional


def _hour_key(now: datetime) -> str:
    return now.strftime("%Y-%m-%dT%H")


def _day_key(now: datetime) -> str:
    return now.strftime("%Y-%m-%d")


def _bump(bucket: Dict, now: datetime) -> None:
    hk, dk = _hour_key(now), _day_key(now)
    if bucket.get("hour") != hk:
        bucket["hour"] = hk
        bucket["hour_count"] = 0
    if bucket.get("day") != dk:
        bucket["day"] = dk
        bucket["day_count"] = 0
    bucket["hour_count"] = int(bucket.get("hour_count") or 0) + 1
    bucket["day_count"] = int(bucket.get("day_count") or 0) + 1


def _count(bucket: Dict, now: datetime) -> tuple[int, int]:
    if bucket.get("hour") != _hour_key(now):
        return 0, 0
    return int(bucket.get("hour_count") or 0), int(bucket.get("day_count") or 0)


class Quota:
    """state 由外部持有（dict），这里只做判定与记账。"""

    def __init__(
        self,
        state: Dict,
        read_per_hour: int = 600,
        read_per_day: int = 3000,
        write_per_hour: int = 12,
        write_per_day: int = 30,
        write_cooldown_sec: int = 120,
    ):
        self.state = state
        self.read_per_hour = read_per_hour
        self.read_per_day = read_per_day
        self.write_per_hour = write_per_hour
        self.write_per_day = write_per_day
        self.write_cooldown_sec = write_cooldown_sec
        self.state.setdefault("read", {})
        self.state.setdefault("write", {})

    # ---------- 熔断 ----------
    def breaker_left(self, now: datetime) -> int:
        until = self.state.get("breaker_until")
        if not until:
            return 0
        try:
            dt = datetime.fromisoformat(until)
        except Exception:
            return 0
        left = int((dt - now).total_seconds())
        return max(0, left)

    def trip(self, now: datetime, minutes: int) -> None:
        until = now + timedelta(minutes=max(1, minutes))
        self.state["breaker_until"] = until.isoformat(timespec="seconds")

    def clear_breaker(self) -> None:
        self.state["breaker_until"] = ""

    # ---------- 读 ----------
    def can_read(self, now: datetime) -> bool:
        if self.breaker_left(now):
            return False
        h, d = _count(self.state["read"], now)
        return h < self.read_per_hour and d < self.read_per_day

    def note_read(self, now: datetime) -> None:
        _bump(self.state["read"], now)

    def reads_today(self, now: datetime) -> int:
        return _count(self.state["read"], now)[1]

    # ---------- 写（v1 只读，保留接口给以后用） ----------
    def write_cooldown_left(self, now: datetime) -> int:
        last = self.state.get("write_last")
        if not last:
            return 0
        try:
            dt = datetime.fromisoformat(last)
        except Exception:
            return 0
        left = self.write_cooldown_sec - int((now - dt).total_seconds())
        return max(0, left)

    def can_write(self, now: datetime) -> bool:
        if self.breaker_left(now):
            return False
        if self.write_cooldown_left(now):
            return False
        h, d = _count(self.state["write"], now)
        return h < self.write_per_hour and d < self.write_per_day

    def note_write(self, now: datetime) -> None:
        _bump(self.state["write"], now)
        self.state["write_last"] = now.isoformat(timespec="seconds")

    # ---------- 概览 ----------
    def status(self, now: datetime) -> Dict:
        rh, rd = _count(self.state["read"], now)
        wh, wd = _count(self.state["write"], now)
        return {
            "read": {"hour": rh, "day": rd, "limit_hour": self.read_per_hour, "limit_day": self.read_per_day},
            "write": {"hour": wh, "day": wd, "limit_hour": self.write_per_hour, "limit_day": self.write_per_day},
            "breaker_seconds": self.breaker_left(now),
            "write_cooldown": self.write_cooldown_left(now),
        }


TRIP_MINUTES = (5, 10, 20, 30)


def trip_for(strikes: int) -> int:
    """连续撞墙的阶梯熔断时长。"""
    return TRIP_MINUTES[min(max(0, strikes - 1), len(TRIP_MINUTES) - 1)]
