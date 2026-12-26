# -*- coding: utf-8 -*-
"""
AstrBot 插件：QQ 登录二维码救援

- 手动：发 /qr 抓一次当前登录二维码
- 自动：后台探活 OneBot，检测到掉线就自动抓码、存档、尝试通知
- 开关：发 /qr_auto on / off 控制自动监测

注意：QQ 真掉线时消息发不出去，所以自动抓到的码会存到文件并写日志，
通知只在还有可用平台（如 WebUI）时才能真正送达。
"""
import asyncio
import json
import os
import struct
import tempfile
import time
import urllib.request
from typing import Optional

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star, register

try:
    import websocket
    from Crypto.Cipher import DES
    from PIL import Image

    _DEPS_OK = True
    _DEP_ERR = ""
except Exception as _e:  # noqa: BLE001
    websocket = None
    DES = None
    Image = None
    _DEPS_OK = False
    _DEP_ERR = str(_e)

try:
    from astrbot.api import logger
except Exception:  # noqa: BLE001
    import logging

    logger = logging.getLogger("qq_qr_rescue")

try:
    from astrbot.api.event import MessageChain
except Exception:  # noqa: BLE001
    MessageChain = None


DEFAULTS = {
    "vnc_url": "ws://127.0.0.1:6081/websockify",
    "vnc_password": "",
    "timeout": 12,
    "refresh_x": 640,
    "refresh_y": 439,
    "refresh_wait": 5,
    "crop_left": 542,
    "crop_top": 298,
    "crop_right": 742,
    "crop_bottom": 503,
    "scale": 4,
    # ---- 自动监测 ----
    "auto_check": True,
    "check_interval": 60,      # 秒
    "fail_threshold": 2,       # 连续失败次数才算掉线
    "onebot_http": "http://127.0.0.1:3000",
    "onebot_token": "",
    "save_dir": "",            # 空 = 插件 data 目录
    "notify_umo": "",          # 可选：unified_msg_origin，恢复后发通知用
}


@register(
    "qq_qr_rescue",
    "dsh-go",
    "QQ 掉线时从 noVNC 抓登录二维码，裁剪放大后发出来；支持自动监测",
    "1.1.0",
)
class QQRescue(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self._task: Optional[asyncio.Task] = None
        self._running = True
        if self._c("auto_check", DEFAULTS["auto_check"]):
            self._start_auto()

    def _c(self, key: str, default):
        v = self.config.get(key, default)
        return v if v is not None else default

    def _data_dir(self) -> str:
        d = self._c("save_dir", "") or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "data"
        )
        os.makedirs(d, exist_ok=True)
        return d

    @staticmethod
    def _vnc_key(pw: str) -> bytes:
        k = (pw.encode() + b"\x00" * 8)[:8]
        return bytes(int(f"{b:08b}"[::-1], 2) for b in k)

    # ---------------- VNC 抓码 ----------------
    def _grab_sync(self) -> Optional[str]:
        url = self._c("vnc_url", DEFAULTS["vnc_url"])
        pw = self._c("vnc_password", DEFAULTS["vnc_password"])
        timeout = int(self._c("timeout", DEFAULTS["timeout"]))

        ws = websocket.create_connection(url, timeout=timeout)
        ws.settimeout(10)
        buf = b""

        def rx(n: int) -> bytes:
            nonlocal buf
            while len(buf) < n:
                d = ws.recv()
                if isinstance(d, str):
                    d = d.encode("latin-1")
                if not d:
                    time.sleep(0.02)
                    continue
                buf += d
            out, buf = buf[:n], buf[n:]
            return out

        try:
            rx(12)
            ws.send_binary(b"RFB 003.008\n")
            n = rx(1)[0]
            rx(n)
            ws.send_binary(bytes([2]))
            challenge = rx(16)
            ws.send_binary(DES.new(self._vnc_key(pw), DES.MODE_ECB).encrypt(challenge))
            if rx(4) != b"\x00\x00\x00\x00":
                logger.error("[qq_qr_rescue] VNC 密码错误")
                return None

            ws.send_binary(b"\x01")
            w, h = struct.unpack(">HH", rx(4))
            rx(16)
            name_len = struct.unpack(">I", rx(4))[0]
            rx(name_len)

            bx = int(self._c("refresh_x", DEFAULTS["refresh_x"]))
            by = int(self._c("refresh_y", DEFAULTS["refresh_y"]))

            def ptr(mask: int, x: int, y: int):
                ws.send_binary(struct.pack(">BBHH", 5, mask, x, y))

            for _ in range(3):
                ptr(0, bx, by)
                time.sleep(0.2)
                ptr(1, bx, by)
                time.sleep(0.15)
                ptr(0, bx, by)
                time.sleep(0.4)
            time.sleep(float(self._c("refresh_wait", DEFAULTS["refresh_wait"])))

            ws.send_binary(struct.pack(">BBH", 2, 0, 1) + struct.pack(">i", 0))
            ws.send_binary(struct.pack(">BBHHHH", 3, 0, 0, 0, w, h))

            img = Image.new("RGB", (w, h))
            px = img.load()
            got = 0
            t0 = time.time()
            while got == 0 and time.time() - t0 < 25:
                mtype = rx(1)[0]
                if mtype == 0:
                    rx(1)
                    nrects = struct.unpack(">H", rx(2))[0]
                    for _ in range(nrects):
                        rx_, ry, rw, rh, enc = struct.unpack(">HHHHi", rx(12))
                        if enc == 0:
                            data = rx(rw * rh * 4)
                            for y in range(rh):
                                row = data[y * rw * 4:(y + 1) * rw * 4]
                                for x in range(rw):
                                    p = row[x * 4:(x + 1) * 4]
                                    px[rx_ + x, ry + y] = (p[2], p[1], p[0])
                            got += 1
                        else:
                            rx(rw * rh * 4)
                elif mtype == 1:
                    rx(1)
                    rx(2)
                    nn = struct.unpack(">H", rx(2))[0]
                    rx(nn * 6)
                elif mtype == 2:
                    pass
                elif mtype == 3:
                    rx(3)
                    ln = struct.unpack(">I", rx(4))[0]
                    rx(ln)
                else:
                    break

            if got == 0:
                return None

            box = (
                int(self._c("crop_left", DEFAULTS["crop_left"])),
                int(self._c("crop_top", DEFAULTS["crop_top"])),
                int(self._c("crop_right", DEFAULTS["crop_right"])),
                int(self._c("crop_bottom", DEFAULTS["crop_bottom"])),
            )
            crop = img.crop(box)
            scale = int(self._c("scale", DEFAULTS["scale"]))
            if scale > 1:
                crop = crop.resize(
                    (crop.width * scale, crop.height * scale), Image.LANCZOS
                )
            out = os.path.join(self._data_dir(), f"qq_qr_{int(time.time())}.png")
            crop.save(out)
            return out
        finally:
            try:
                ws.close()
            except Exception:  # noqa: BLE001
                pass

    # ---------------- 探活 ----------------
    def _probe_sync(self) -> bool:
        base = str(self._c("onebot_http", DEFAULTS["onebot_http"])).rstrip("/")
        token = self._c("onebot_token", "") or ""
        url = base + "/get_login_info"
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                d = json.loads(r.read().decode("utf-8", "replace"))
            return d.get("retcode") == 0 and bool((d.get("data") or {}).get("user_id"))
        except Exception:  # noqa: BLE001
            return False

    # ---------------- 通知目的地（用 /qr_here 在当前会话设定） ----------------
    def _notify_path(self) -> str:
        return os.path.join(self._data_dir(), "notify_target.json")

    def _get_notify_umo(self) -> str:
        try:
            with open(self._notify_path(), encoding="utf-8") as f:
                return (json.load(f) or {}).get("umo", "") or ""
        except Exception:  # noqa: BLE001
            return ""

    def _set_notify_umo(self, umo: str):
        with open(self._notify_path(), "w", encoding="utf-8") as f:
            json.dump({"umo": umo, "set_at": int(time.time())}, f, ensure_ascii=False)

    # ---------------- 自动监测 ----------------
    def _start_auto(self):
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            logger.warning("[qq_qr_rescue] 没有运行中的事件循环，自动监测未启动")
            return
        self._task = loop.create_task(self._auto_loop())
        logger.info("[qq_qr_rescue] 自动监测已启动")

    def _stop_auto(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    async def _auto_loop(self):
        fails = 0
        interval = int(self._c("check_interval", DEFAULTS["check_interval"]))
        threshold = int(self._c("fail_threshold", DEFAULTS["fail_threshold"]))
        while self._running:
            await asyncio.sleep(interval)
            try:
                ok = await asyncio.to_thread(self._probe_sync)
            except Exception:  # noqa: BLE001
                ok = False
            if ok:
                if fails:
                    logger.info("[qq_qr_rescue] OneBot 已恢复")
                fails = 0
                continue
            fails += 1
            logger.warning(f"[qq_qr_rescue] OneBot 探活失败（{fails}/{threshold}）")
            if fails >= threshold and self._running:
                fails = 0
                try:
                    await asyncio.to_thread(self._auto_rescue)
                except Exception:  # noqa: BLE001
                    logger.exception("[qq_qr_rescue] 自动救援失败")

    async def _auto_rescue(self):
        logger.warning("[qq_qr_rescue] 判定掉线，开始抓登录二维码")
        path = None
        for attempt in range(2):
            path = await asyncio.to_thread(self._grab_sync)
            if path:
                break
            await asyncio.sleep(5)
        if not path:
            logger.error("[qq_qr_rescue] 自动抓码失败")
            return
        logger.info(f"[qq_qr_rescue] 已抓到新二维码：{path}")
        # 尝试通知（QQ 断时通常发不出去，有别的平台才会到）
        umo = self._get_notify_umo() or self._c("notify_umo", "") or ""
        if umo and MessageChain is not None:
            try:
                chain = (
                    MessageChain()
                    .message("QQ 掉线了，这是新捞出来的登录二维码，扫一下")
                    .file_image(path)
                )
                await self.context.send_message(umo, chain)
                logger.info("[qq_qr_rescue] 已发送二维码通知")
            except Exception:  # noqa: BLE001
                logger.warning("[qq_qr_rescue] 通知发送失败（QQ 可能还断着）")

    # ---------------- 命令 ----------------
    @filter.command("qr")
    async def qr_cmd(self, event: AstrMessageEvent):
        """抓取 QQ 登录二维码（掉线救鱼用）"""
        if not _DEPS_OK:
            yield event.plain_result(
                f"插件依赖没装好：{_DEP_ERR}\n需要 websocket-client / pycryptodome / pillow"
            )
            return
        try:
            path = await asyncio.to_thread(self._grab_sync)
        except Exception as e:  # noqa: BLE001
            logger.exception("[qq_qr_rescue] 抓码失败")
            yield event.plain_result(f"抓码失败：{e}")
            return
        if path:
            yield event.image_result(path)
        else:
            yield event.plain_result(
                "没抓到二维码。确认 SnowLuma 和 QQ 桌面开着，VNC 密码/坐标没改。"
            )

    @filter.command("qr_here")
    async def qr_here_cmd(self, event: AstrMessageEvent):
        """把当前会话设为二维码通知目的地（在肥鱼悦聊里发一次即可）"""
        umo = getattr(event, "unified_msg_origin", "") or ""
        if not umo:
            yield event.plain_result("拿不到当前会话标识，换个平台试试")
            return
        try:
            self._set_notify_umo(umo)
            yield event.plain_result("已记下：以后自动抓到的二维码会发到这里")
        except Exception as e:  # noqa: BLE001
            yield event.plain_result(f"保存失败：{e}")

    @filter.command("qr_auto")
    async def qr_auto_cmd(self, event: AstrMessageEvent, on: str = ""):
        """开关自动监测：/qr_auto on 或 /qr_auto off"""
        on = on.strip().lower()
        if on == "off":
            self._stop_auto()
            yield event.plain_result("自动监测已关闭")
            return
        if on == "on":
            self._running = True
            if self._task is None:
                self._start_auto()
            yield event.plain_result("自动监测已开启")
            return
        yield event.plain_result("用法：/qr_auto on 或 /qr_auto off")

    async def terminate(self):
        """插件卸载时停止后台任务"""
        self._stop_auto()
