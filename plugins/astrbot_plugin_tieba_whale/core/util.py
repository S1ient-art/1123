"""小工具：原子写、时间、截断。"""

from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any


def now() -> datetime:
    return datetime.now()


def day_key(dt: datetime | None = None) -> str:
    return (dt or now()).strftime("%Y-%m-%d")


def truncate(text: str, limit: int) -> str:
    text = text or ""
    if limit <= 0 or len(text) <= limit:
        return text
    return text[: max(0, limit - 1)] + "…"


def atomic_write(path: Path, text: str) -> None:
    """临时文件 + os.replace，避免写一半。坏文件由调用方备份。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_", suffix=".swp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def read_text(path: Path, default: str = "") -> str:
    try:
        return path.read_text("utf-8")
    except Exception:
        return default


def load_json(path: Path, default: Any = None) -> Any:
    try:
        import json

        return json.loads(path.read_text("utf-8"))
    except Exception:
        return {} if default is None else default


def save_json(path: Path, data: Any) -> None:
    import json

    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2))


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f}{unit}"
        n /= 1024
    return f"{n:.1f}GB"
