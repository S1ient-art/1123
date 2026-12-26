# -*- coding: utf-8 -*-
"""AstrBot 插件：旅行日记与日程（journey_diary）

和「环游世界」（astrbot_plugin_journey）配套：
- 日记本：读取她的旅行记录，按天/按城市翻、能搜关键词
- 日程：看今天做了什么、住在哪、天气、计划待几天
- 可视化页面：日记本 + 今日日程 + 旅行统计

数据直接读 journey 插件的存档（data/journey.json），不复制、不改写。
"""
from __future__ import annotations

import asyncio
import json
import os
import posixpath
import subprocess
import tempfile
import time

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star

try:
    from astrbot.api.web import json_response
except Exception:  # noqa: BLE001
    def json_response(payload=None, **kw):
        return payload

try:
    import paramiko
    _HAS_PARAMIKO = True
except Exception:  # noqa: BLE001
    paramiko = None
    _HAS_PARAMIKO = False

try:
    from astrbot.api import logger
except Exception:  # noqa: BLE001
    import logging

    logger = logging.getLogger("journey_diary")


PLUGIN_NAME = "journey_diary"
DEFAULTS = {
    "journey_path": "",  # 留空自动找 ../astrbot_plugin_journey/data/journey.json
    "page_size": 10,
    "ssh_host": "",
    "ssh_port": 22,
    "ssh_user": "",
    "ssh_password": "",
    "ssh_key": "",
    "ssh_remote_dir": "~/journey-diary",
    "hub_url": "http://127.0.0.1:7799",
    "hub_sync": True,
}


def _guess_journey_path() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    cands = []
    # 先向上找 AstrBot 的 data 目录，存档在它下面的 journey_save/
    cur = here
    for _ in range(6):
        cur = os.path.dirname(cur)
        if os.path.basename(cur) == "data":
            cands.append(os.path.join(cur, "journey_save", "journey.json"))
            break
    cands += [
        # 扁平布局（插件和数据同级）时的兜底
        os.path.join(here, "..", "journey_save", "journey.json"),
        os.path.join(here, "..", "..", "journey_save", "journey.json"),
        # 老位置：插件自己的 data 目录
        os.path.join(here, "..", "astrbot_plugin_journey", "data", "journey.json"),
        os.path.join(here, "..", "..", "astrbot_plugin_journey", "data", "journey.json"),
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    return cands[0]


class JourneyDiary(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self._task = None
        try:
            if self._c("ssh_auto", False):
                self._task = asyncio.get_event_loop().create_task(self._auto_loop())
        except Exception:  # noqa: BLE001
            logger.warning("[journey_diary] 自动同步任务没起来", exc_info=True)
        for route, handler, method, desc in (
            (f"/{PLUGIN_NAME}/summary", self.page_summary, ["GET"], "Journey summary"),
            (f"/{PLUGIN_NAME}/diary", self.page_diary, ["GET"], "Diary page"),
            (f"/{PLUGIN_NAME}/schedule", self.page_schedule, ["GET"], "Today's schedule"),
        ):
            try:
                context.register_web_api(route, handler, method, desc)
            except Exception:  # noqa: BLE001
                logger.warning("[journey_diary] 可视化接口注册失败", exc_info=True)

    def _c(self, key, default=None):
        v = self.config.get(key)
        if v is None:
            for grp in ("data", "display", "ssh"):
                sub = self.config.get(grp)
                if isinstance(sub, dict) and sub.get(key) is not None:
                    v = sub[key]
                    break
        if v is None:
            return DEFAULTS.get(key, default)
        return v

    def _path(self) -> str:
        p = str(self._c("journey_path") or "").strip()
        return p if p else _guess_journey_path()

    def _load(self) -> dict:
        try:
            with open(self._path(), encoding="utf-8") as f:
                d = json.load(f)
            return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    # ---------------- 数据整理 ----------------
    def _days(self, data: dict) -> list[dict]:
        diary = data.get("diary") or []
        by_day = {}
        for d in diary:
            t = int(d.get("t") or 0)
            key = time.strftime("%Y-%m-%d", time.localtime(t))
            item = by_day.setdefault(key, {"date": key, "entries": []})
            item["entries"].append({"city": d.get("city", ""), "text": d.get("text", ""), "t": t})
        return sorted(by_day.values(), key=lambda x: x["date"], reverse=True)

    # ---------------- SSH 同步 ----------------
    def _ssh_conf(self) -> dict:
        return {
            "host": str(self._c("ssh_host") or "").strip(),
            "port": int(self._c("ssh_port") or 22),
            "user": str(self._c("ssh_user") or "").strip(),
            "password": str(self._c("ssh_password") or ""),
            "key": str(self._c("ssh_key") or "").strip(),
            "dir": str(self._c("ssh_remote_dir") or "").strip() or ".",
        }

    def _safe_conf(self) -> dict:
        c = self._ssh_conf()
        c["password"] = "***" if c["password"] else ""
        return c

    def _export_markdown(self, data: dict) -> str:
        days = self._days(data)
        s = self._summary(data)
        lines = [
            f"# 旅行日记 · {time.strftime('%Y-%m-%d')}",
            "",
            f"- 现在：{s['city']}" + (f"（{s['province']}{s['cityName']}）" if s["cityName"] else ""),
            f"- 出门：{s['daysOut']} 天 · 去过 {s['visited']} 处 · 日记 {s['diaryCount']} 条",
            "",
        ]
        for d in days:
            lines.append(f"## {d['date']}")
            for e in d["entries"]:
                lines.append(f"- **{e['city']}**：{e['text']}")
            lines.append("")
        return "\n".join(lines).strip() + "\n"

    def _push_hub(self, text: str) -> str:
        """把日记写进 DSH 的记忆中枢，DSH 那边就能查到。"""
        url = str(self._c("hub_url") or "").rstrip("/")
        if not url:
            return "没配置记忆中枢地址"
        payload = json.dumps({
            "text": text[:200],
            "tags": ["journey", "diary"],
            "source": "astrbot",
            "source_ref": "journey_diary",
        }).encode("utf-8")
        try:
            import urllib.request

            req = urllib.request.Request(url + "/v1/memories", data=payload,
                                         headers={"content-type": "application/json"})
            with urllib.request.urlopen(req, timeout=6) as r:
                ok = json.loads(r.read().decode("utf-8")).get("ok")
            return "已写进 DSH 记忆中枢（" + url + "）" if ok else "记忆中枢拒收了这条"
        except Exception as e:  # noqa: BLE001
            return f"写记忆中枢失败：{e}"

    def _upload_ssh(self, text: str, filename: str) -> str:
        """用 paramiko 上传；没有 paramiko 时退回系统 scp。返回结果说明。"""
        c = self._ssh_conf()
        if not c["host"]:
            return "还没配置 SSH 主机，去插件配置里填 ssh_host / 用户 / 密码或密钥。"
        remote = posixpath.join(c["dir"], filename)

        if _HAS_PARAMIKO:
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                kwargs = {"port": c["port"], "username": c["user"] or None,
                          "timeout": 15, "banner_timeout": 15, "auth_timeout": 15}
                if c["key"]:
                    for loader in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
                        try:
                            kwargs["pkey"] = loader.from_private_key_file(c["key"])
                            break
                        except Exception:  # noqa: BLE001
                            continue
                if "pkey" not in kwargs:
                    kwargs["password"] = c["password"] or None
                client.connect(c["host"], **kwargs)
                sftp = client.open_sftp()
                try:
                    try:
                        sftp.stat(c["dir"])
                    except IOError:
                        try:
                            sftp.mkdir(c["dir"])
                        except Exception:  # noqa: BLE001
                            pass
                    with sftp.file(remote, "w") as f:
                        f.write(text.encode("utf-8"))
                finally:
                    sftp.close()
                return f"已同步到 {c['host']}:{remote}（{len(text.encode('utf-8'))} 字节）"
            except Exception as e:  # noqa: BLE001
                return f"同步失败：{type(e).__name__}: {e}"
            finally:
                try:
                    client.close()
                except Exception:  # noqa: BLE001
                    pass

        # 退路：系统 scp（需要容器里有 ssh 客户端和密钥）
        try:
            with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False, encoding="utf-8") as f:
                f.write(text)
                local = f.name
            target = f"{c['user'] + '@' if c['user'] else ''}{c['host']}:{remote}"
            cmd = ["scp", "-P", str(c["port"])]
            if c["key"]:
                cmd += ["-i", c["key"]]
            cmd += ["-o", "StrictHostKeyChecking=accept-new", local, target]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
            os.unlink(local)
            if r.returncode == 0:
                return f"已同步到 {c['host']}:{remote}"
            return f"同步失败（scp）：{(r.stderr or '').strip()[:200]}"
        except Exception as e:  # noqa: BLE001
            return f"同步失败（没有 paramiko 也没有可用的 scp）：{e}"

    async def _auto_loop(self):
        hours = max(1, int(self._c("ssh_interval_hours", 6)))
        while True:
            try:
                await asyncio.sleep(hours * 3600)
                if not self._c("ssh_auto", False):
                    continue
                data = self._load()
                if not data:
                    continue
                days = self._days(data)
                if days and self._c("hub_sync", True):
                    latest = days[0]
                    brief = f"旅行日记 {latest['date']}：" + "；".join(
                        f"{e['city']} {e['text']}" for e in latest["entries"])[:180]
                    await asyncio.to_thread(self._push_hub, brief)
                if self._safe_conf()["host"]:
                    text = self._export_markdown(data)
                    await asyncio.to_thread(self._upload_ssh, text,
                                            f"journey-diary-{time.strftime('%Y%m%d')}.md")
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("[journey_diary] 自动同步失败", exc_info=True)

    def _summary(self, data: dict) -> dict:
        visited = data.get("visited") or []
        diary = data.get("diary") or []
        started = int(data.get("started_at") or 0)
        days = max(1, (int(time.time()) - started) // 86400 + 1) if started else 1
        cities = {}
        for d in diary:
            c = d.get("city") or "路上"
            cities[c] = cities.get(c, 0) + 1
        top = sorted(cities.items(), key=lambda x: -x[1])[:5]
        return {
            "city": data.get("city") or "—",
            "province": data.get("province") or "",
            "cityName": data.get("city_name") or "",
            "daysOut": days,
            "visited": len(visited),
            "diaryCount": len(diary),
            "furniture": len(data.get("furniture") or []),
            "pack": len(data.get("pack") or []),
            "topCities": [{"name": k, "count": v} for k, v in top],
            "budget": round(float(data.get("budget") or 0)),
        }

    def _schedule(self, data: dict) -> dict:
        today = data.get("today") or []
        stay = data.get("stay") or {}
        wf = data.get("weather") or {}
        hs = data.get("hotspot") or {}
        return {
            "city": data.get("city") or "—",
            "province": data.get("province") or "",
            "cityName": data.get("city_name") or "",
            "dayIndex": data.get("day_index", 1),
            "stayDays": data.get("stay_days", 1),
            "stay": stay,
            "weather": wf,
            "hotspot": hs,
            "today": [{"slot": a.get("slot", ""), "kind": a.get("kind", ""), "text": a.get("text", ""),
                       "money": a.get("money", 0)} for a in today],
        }

    # ---------------- 命令 ----------------
    @filter.command("diary")
    async def cmd_diary(self, event: AstrMessageEvent):
        arg = (getattr(event, "message_str", "") or "").strip()
        for p in ("/diary", "diary"):
            if arg.lower().startswith(p):
                arg = arg[len(p):].strip()
                break
        data = self._load()
        if not data:
            yield event.plain_result("还没读到她的旅行存档，确认「环游世界」插件已经跑过一天。")
            return

        if arg in ("同步", "sync"):
            days = self._days(data)
            if not days:
                yield event.plain_result("还没有日记可同步。")
                return
            latest = days[0]
            brief = f"旅行日记 {latest['date']}：" + "；".join(
                f"{e['city']} {e['text']}" for e in latest["entries"])[:180]
            yield event.plain_result("正在同步…")
            out = []
            if self._c("hub_sync", True):
                out.append(await asyncio.to_thread(self._push_hub, brief))
            text = self._export_markdown(data)
            conf = self._safe_conf()
            if conf["host"]:
                out.append(await asyncio.to_thread(
                    self._upload_ssh, text, f"journey-diary-{time.strftime('%Y%m%d')}.md"))
            yield event.plain_result("\n".join(out) or "没开任何同步目标（hub_sync 和 SSH 都是关的）")
            return

        days = self._days(data)
        if arg:
            kw = arg.strip()
            hits = []
            for d in days:
                for e in d["entries"]:
                    if kw in e["text"] or kw in e["city"]:
                        hits.append(f"{d['date']} {e['city']}：{e['text']}")
            if not hits:
                yield event.plain_result(f"日记里没找到「{kw}」。")
                return
            yield event.plain_result(f"搜到 {len(hits)} 条：\n" + "\n".join(hits[-8:]))
            return

        size = int(self._c("page_size", 10))
        out = []
        for d in days[:size]:
            for e in d["entries"]:
                out.append(f"{d['date']} {e['city']}：{e['text']}")
        if not out:
            yield event.plain_result("日记还是空的。")
            return
        yield event.plain_result(f"日记（最近 {len(out)} 条）：\n" + "\n".join(out))

    @filter.command("schedule")
    async def cmd_schedule(self, event: AstrMessageEvent):
        data = self._load()
        if not data:
            yield event.plain_result("还没读到她的旅行存档，确认「环游世界」插件已经跑过一天。")
            return
        s = self._schedule(data)
        wf = s["weather"] or {}
        stay = s["stay"] or {}
        sub = s['province'] if s['cityName'] == s['province'] else (s['province'] + s['cityName'])
        lines = [
            f"📍 {s['city']}（{sub}）第 {s['dayIndex']} 天",
            "天气：" + (f"{wf.get('text')} {wf.get('temp')}℃" if wf.get("text") and wf.get("temp") is not None else (wf.get("text") or "—")),
            "住处：" + (f"{stay.get('name')}（¥{stay.get('price')}，第 {stay.get('nights')} 晚）" if stay else "还没定"),
            f"计划待 {s['stayDays']} 天",
            "今日安排：",
        ]
        for a in s["today"]:
            lines.append(f"  · {a['slot']} {a['text']}")
        if s["hotspot"].get("text"):
            lines.append(f"热点：{s['hotspot']['text']}")
        yield event.plain_result("\n".join(lines))

    # ---------------- 可视化接口 ----------------
    async def page_summary(self):
        data = self._load()
        return json_response({"ok": True, "summary": self._summary(data)})

    async def page_diary(self):
        data = self._load()
        days = self._days(data)
        return json_response({"ok": True, "days": days[:60]})

    async def page_schedule(self):
        data = self._load()
        return json_response({"ok": True, "schedule": self._schedule(data)})
