"""请求节流：串行 + 随机间隔。"""

from __future__ import annotations

import asyncio
import random
import time


class Throttle:
    def __init__(self, interval_ms: int = 1500):
        self.interval = max(300, int(interval_ms or 1500)) / 1000.0
        self._last = 0.0
        self._lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self._lock:
            gap = random.uniform(self.interval * 0.7, self.interval * 1.3)
            delta = gap - (time.time() - self._last)
            if delta > 0:
                await asyncio.sleep(delta)
            self._last = time.time()
