# -*- coding: utf-8 -*-
"""AstrBot 插件：情感系统（emotion）

八维情感 + 人格特质/阶段 + 人格改写 + 主动消息素材。
方案见 docs/emotion-system-design.md（v1.0，含模拟校准）。

命令：
  /emotion            八维 + 人格阶段
  /emotion 解释        最近的判定
  /emotion 人格        特质详情
  /emotion 人格 傲娇=40 手动改写
  /emotion 人格 回滚   撤销上一次改写
  /emotion 人格 预设 温柔
  /emotion 人格 日志   演变记录
  /emotion 主动        看主动消息素材
  /emotion 静音 1d     今天别找
  /emotion 重置
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import os
import random
import time

from astrbot.api.event import filter, AstrMessageEvent
from astrbot.api.star import Context, Star

try:
    from astrbot.api.web import json_response
except Exception:  # noqa: BLE001
    def json_response(payload=None, **kw):
        return payload

try:
    from astrbot.api import logger
except Exception:  # noqa: BLE001
    import logging

    logger = logging.getLogger("emotion")

try:
    import aiohttp
    _HAS_AIOHTTP = True
except Exception:  # noqa: BLE001
    aiohttp = None
    _HAS_AIOHTTP = False


PLUGIN_NAME = "emotion"
DIMS = ["joy", "anger", "sadness", "fear", "envy", "shy", "disgust", "affection"]
DIM_CN = {"joy": "喜", "anger": "怒", "sadness": "哀", "fear": "惧",
          "envy": "嫉", "shy": "羞", "disgust": "厌", "affection": "亲"}
HALF_LIFE = {"joy": 12, "anger": 3, "sadness": 24, "fear": 12,
             "envy": 8, "shy": 2, "disgust": 4, "affection": 72}
BASELINE = {"joy": 35, "anger": 5, "sadness": 10, "fear": 5,
            "envy": 10, "shy": 10, "disgust": 5, "affection": 45}
INIT = {"joy": 45, "anger": 8, "sadness": 12, "fear": 6,
        "envy": 12, "shy": 20, "disgust": 5, "affection": 50}

TRAITS = ["傲娇", "粘人", "活泼", "温柔", "毒舌", "想念"]
TRAIT_INIT = {"傲娇": 70, "粘人": 30, "活泼": 60, "温柔": 55, "毒舌": 30, "想念": 30}
STAGES = {
    "傲娇·硬撑": "嘴上不承认，行动上照顾人",
    "别扭": "偶尔承认，别扭地关心",
    "软下来": "直球、粘人、会撒娇",
    "炸毛": "顶嘴、短句、句尾带刺",
}

DEFAULTS = {
    "daily_cap": 45,
    "travel_daily_cap": 30,
    "event_cooldown_min": 60,
    "settle_hours": 24,
    "rule_cooldown_hours": 72,
    "manual_grace_hours": 168,
    "inject_enabled": True,
    "inject_budget": 220,
    "expression_strength": 80,
    "hub_url": "http://127.0.0.1:7799",
    "hub_sync": True,
    "proactive_enabled": True,
    "proactive_silence_hours": 8,
    "proactive_threshold": 40,
    "proactive_daily_max": 3,
    "quiet_start": 23,
    "quiet_end": 8,
    "behaviour_path": "",
    "meme_enabled": True,
    "bili_events": True,
}

# 事件规则：关键词 -> (维度, 增量, 冷却分钟, 键)
ANCHOR_RULES = [
    ("约定", ("说好", "答应", "下次一定"), {"affection": 6, "粘人": 3}),
    ("失约", ("算了", "不去了", "忘了"), {"sadness": 8, "想念": 4, "傲娇": 3}),
    ("纪念", ("第一次", "周年"), {"affection": 8}),
    ("里程碑", ("第一次一起", "在一起"), {"affection": 10}),
]

INTENSIFIERS = ("很", "好", "超", "太", "最", "特别", "真的", "非常", "巨", "贼", "超级", "真")
NEGATORS = ("不", "没", "别", "才不", "并不", "没有", "不是")
PERSONA_HINTS = [
    (("傲娇", "嘴硬", "别扭", "不坦率"), {"傲娇": 85}),
    (("粘人", "黏人", "依赖", "爱撒娇"), {"粘人": 80}),
    (("活泼", "开朗", "元气", "外向", "话多"), {"活泼": 85}),
    (("温柔", "体贴", "治愈", "软", "耐心"), {"温柔": 85}),
    (("毒舌", "吐槽", "损", "犀利"), {"毒舌": 80}),
    (("害羞", "腼腆", "内向", "怕生"), {"shy": 70}),
    (("高冷", "寡言", "话少", "冷淡"), {"傲娇": 65, "活泼": 30}),
    (("开心", "快乐", "阳光", "乐观", "爱笑"), {"joy": 70}),
    (("忧郁", "伤感", "低落", "安静"), {"sadness": 60}),
    (("暴躁", "易怒", "脾气", "急性子"), {"anger": 55}),
    (("依赖", "想念", "牵挂"), {"想念": 60}),
]

STAGE_STYLE = {
    "傲娇·硬撑": "别太顺着。关心要用转折：才不是…只是…/哼，勉强…。不主动说想他。",
    "别扭": "偶尔松口，承认一半；会别扭地关心，不直接撒娇。",
    "软下来": "直接说想他、关心他；短句+撒娇，可以主动找话题。",
    "炸毛": "短句、反问、句尾带刺；不解释、不哄人，答非所问。",
}
DIM_STYLE = {
    "joy": "心情好：话可以多一点，用感叹号，开玩笑。",
    "sadness": "低落：话少、回得慢，不主动找话，别强撑开心。",
    "anger": "生气：语气冲，回复短，不爱搭理。",
    "shy": "害羞：停顿、省略号，不直视，被夸会嘴硬。",
    "affection": "亲近：主动关心，称呼亲一点，愿意说心里话。",
    "fear": "不安：语气软，会求安慰。",
    "envy": "比较心：会拐着弯问，带刺但不撕破脸。",
    "disgust": "嫌弃：用词冷淡，敷衍。",
}

JOURNEY_EVENTS = [
    (("丢了", "不见了"), "anger", 12, "lost"),
    (("宰", "被坑", "坑了"), "anger", 12, "scammed"),
    (("晚点", "堵了", "坏了"), "anger", 8, "delay"),
    (("看到", "风景", "日落", "星星", "湖", "山"), "joy", 8, "view"),
    (("庙会", "古镇", "古城", "博物馆", "展"), "joy", 6, "culture"),
    (("害怕", "吓", "夜路", "陌生"), "fear", 6, "scare"),
    (("难吃", "脏", "臭", "吵"), "disgust", 6, "gross"),
]

MEME_TAG = {"开心": "happy", "害羞": "shy", "生气": "angry",
            "难过": "sad", "亲近": "love", "平静": "calm"}

RULES = [
    # 喜：被夸、被谢、开心
    {"words": ("好可爱", "超可爱", "可爱", "太可爱", "可爱死", "萌死", "好萌", "真棒", "厉害", "好厉害", "乖",
               "好乖", "好听话", "真好", "太好啦", "开心", "高兴", "哈哈", "嘿嘿", "笑死",
               "有趣", "好玩", "喜欢你", "爱你", "谢谢", "多谢", "感谢"),
     "dim": "joy", "delta": 8, "cd": 30, "key": "praise"},
    # 怒：被骂、嫌烦、生气
    {"words": ("滚开", "滚", "烦死", "烦人", "好烦", "别烦", "讨厌", "闭嘴", "笨蛋", "废物",
               "蠢", "死开", "气死", "生气", "恼火", "可恶", "无语", "服了"),
     "dim": "anger", "delta": 15, "cd": 60, "key": "scold"},
    # 哀：失约、告别、低落
    {"words": ("算了", "不去了", "下次吧", "没空", "忘了", "不聊了", "拜拜", "再见", "走了",
               "不理你", "失落", "难过", "想哭", "呜呜"),
     "dim": "sadness", "delta": 8, "cd": 360, "key": "reject"},
    # 惧：被吓
    {"words": ("吓死", "惊了", "吓人", "好怕", "害怕", "恐怖", "突然"),
     "dim": "fear", "delta": 6, "cd": 180, "key": "startle"},
    # 嫉：被比较
    {"words": ("别人家", "人家更", "他比你", "她比你", "都比你", "别人都", "羡慕", "人家有"),
     "dim": "envy", "delta": 12, "cd": 120, "key": "praise_other"},
    # 羞：被逗、撒娇
    {"words": ("摸摸", "摸头", "揉", "捏", "rua", "贴贴", "抱抱", "亲亲", "抱", "脸红",
               "害羞", "撒娇", "么么"),
     "dim": "shy", "delta": 8, "cd": 60, "key": "pat"},
    # 厌：恶心、嫌弃
    {"words": ("恶心", "好烂", "很烂", "脏", "好臭", "受不了", "嫌弃"),
     "dim": "disgust", "delta": 10, "cd": 120, "key": "gross"},
    # 亲：陪伴、想念、晚安
    {"words": ("一起", "陪你", "在呢", "想你", "晚安", "早安", "在干嘛", "陪着你", "抱"),
     "dim": "affection", "delta": 5, "cd": 360, "key": "together"},
    # 想看她拍的照片 = 亲近
    {"words": ("发张照片", "发个照片", "拍张照", "看看照片", "来张照片"),
     "dim": "affection", "delta": 6, "cd": 120, "key": "want_photo"},
]


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


class EmotionSystem(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self.state = self._load()
        self._decay_since_last()
        try:
            asyncio.get_event_loop().create_task(self._loop())
        except Exception:  # noqa: BLE001
            pass
        for route, handler, method, desc in (
            (f"/{PLUGIN_NAME}/state", self.page_state, ["GET"], "Emotion state"),
            (f"/{PLUGIN_NAME}/events", self.page_events, ["GET"], "Recent events"),
            (f"/{PLUGIN_NAME}/persona", self.page_persona, ["GET"], "Persona"),
        ):
            try:
                context.register_web_api(route, handler, method, desc)
            except Exception:  # noqa: BLE001
                logger.warning("[emotion] 可视化接口注册失败", exc_info=True)

    # ---------------- 配置与存储 ----------------
    def _c(self, key, default=None):
        v = self.config.get(key)
        if v is None:
            for grp in ("base", "proactive", "hub"):
                sub = self.config.get(grp)
                if isinstance(sub, dict) and sub.get(key) is not None:
                    v = sub[key]
                    break
        return v if v is not None else DEFAULTS.get(key, default)

    def _dir(self) -> str:
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        d = os.path.join(data_root, "emotion")
        os.makedirs(d, exist_ok=True)
        return d

    def _path(self) -> str:
        return os.path.join(self._dir(), "state.json")

    def _load(self) -> dict:
        p = self._path()
        for cand in (p, p + ".bak.json", p + ".bak2.json"):
            try:
                with open(cand, encoding="utf-8") as f:
                    d = json.load(f)
                    if isinstance(d, dict) and d.get("emotions"):
                        d.setdefault("persona", {"traits": dict(TRAIT_INIT), "stage": "傲娇·硬撑",
                                                 "evolution": [], "lastSettle": 0, "ruleLast": {}})
                        d.setdefault("events", [])
                        d.setdefault("cooldowns", {})
                        d.setdefault("proactiveLog", [])
                        d.setdefault("history", [])
                        d.setdefault("mutedUntil", 0)
                        d.setdefault("daily", {"date": "", "net": 0, "travelNet": 0})
                        return d
            except Exception:  # noqa: BLE001
                continue
        fresh = {
            "v": 1,
            "emotions": dict(INIT),
            "updatedAt": int(time.time()),
            "events": [],
            "cooldowns": {},
            "persona": {"traits": dict(TRAIT_INIT), "stage": "傲娇·硬撑",
                        "evolution": [], "lastSettle": 0, "ruleLast": {}},
            "proactiveLog": [],
            "history": [],
            "mutedUntil": 0,
            "daily": {"date": time.strftime("%Y-%m-%d"), "net": 0, "travelNet": 0},
        }
        self.state = fresh
        self._apply_initial_persona()
        return self.state

    def _save(self):
        p = self._path()
        try:
            for i in (2, 1):
                src = p + ("" if i == 1 else f".bak{i}.json")
                dst = p + f".bak{i}.json"
                if i == 1:
                    src = p
                if os.path.exists(src):
                    try:
                        os.replace(src, dst)
                    except Exception:  # noqa: BLE001
                        pass
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001
            logger.warning("[emotion] 保存失败", exc_info=True)

    # ---------------- 初始设定 ----------------
    def _apply_initial_persona(self):
        """用配置里的一段提示词决定初始情感和人设。"""
        txt = str(self._c("initial_persona") or "").strip()
        if not txt:
            return
        self.state["base_persona"] = txt[:200]
        for words, changes in PERSONA_HINTS:
            if any(w in txt for w in words):
                for k, v in changes.items():
                    if k in TRAITS:
                        self.state["persona"]["traits"][k] = float(v)
                    elif k in DIMS:
                        self.state["emotions"][k] = float(v)

    # ---------------- 情感 ----------------
    def _decay_since_last(self):
        now = int(time.time())
        dt = max(0, now - int(self.state.get("updatedAt") or now))
        dt = min(dt, 7 * 86400)
        hours = dt / 3600.0
        if hours > 0:
            self._decay(hours)
        self.state["updatedAt"] = now
        self._roll_daily()
        self._save()

    def _decay(self, hours: float):
        for k in DIMS:
            base = BASELINE[k]
            v = float(self.state["emotions"].get(k, base))
            v = base + (v - base) * (0.5 ** (hours / HALF_LIFE[k]))
            self.state["emotions"][k] = round(_clamp(v, 0, 100), 1)

    def _roll_daily(self):
        today = time.strftime("%Y-%m-%d")
        d = self.state.setdefault("daily", {"date": "", "net": 0, "travelNet": 0})
        if d.get("date") != today:
            d["date"] = today
            d["net"] = 0
            d["travelNet"] = 0

    def add_event(self, dim: str, delta: float, src: str = "user", why: str = "", key: str = ""):
        if dim not in DIMS:
            return False
        self._roll_daily()
        delta = _clamp(delta, -15, 15)
        d = self.state["daily"]
        if abs(d.get("net", 0) + delta) > int(self._c("daily_cap", 45)):
            return False
        if src == "journey":
            if abs(d.get("travelNet", 0) + delta) > int(self._c("travel_daily_cap", 30)):
                return False
            d["travelNet"] = d.get("travelNet", 0) + delta
        # 去重键冷却
        if key:
            now = time.time()
            cd = self.state.setdefault("cooldowns", {})
            last = float(cd.get(key) or 0)
            if now - last < int(self._c("event_cooldown_min", 60)) * 60:
                return False
            cd[key] = now
        d["net"] = d.get("net", 0) + delta
        self.state["emotions"][dim] = round(_clamp(self.state["emotions"][dim] + delta, 0, 100), 1)
        self.state["events"] = (self.state.get("events") or [])[-50:] + [{
            "t": int(time.time()), "dim": dim, "delta": delta, "why": why or key, "src": src}]
        self.state["updatedAt"] = int(time.time())
        self._save()
        return True

    # ---------------- 人格 ----------------
    def _settle(self, forced: bool = False) -> bool:
        p = self.state["persona"]
        now = int(time.time())
        last = int(p.get("lastSettle") or 0)
        if not forced and now - last < int(self._c("settle_hours", 24)) * 3600:
            return False
        p["lastSettle"] = now
        recent = [e for e in (self.state.get("events") or []) if now - e["t"] <= 3 * 86400]
        counts = {d: 0 for d in DIMS}
        msgs = 0
        for e in recent:
            counts[e["dim"]] = counts.get(e["dim"], 0) + 1
            if e.get("src") == "user":
                msgs += 1
        means = self.state["emotions"]
        d = {t: 0.0 for t in TRAITS}
        rule_last = p.setdefault("ruleLast", {})
        grace = now < int(p.get("manualUntil") or 0)

        def rule_ok(name):
            if now - int(rule_last.get(name, 0)) < int(self._c("rule_cooldown_hours", 72)) * 3600:
                return False
            rule_last[name] = now
            return True

        if msgs >= 15 and rule_ok("interact"):
            d["傲娇"] -= 1
            d["粘人"] += 1
        if not msgs and rule_ok("ignored"):
            d["想念"] += 8
        if means["affection"] >= 70 and rule_ok("aff"):
            d["粘人"] += 2
            d["傲娇"] -= 1
        if means["anger"] >= 60 and rule_ok("anger"):
            d["傲娇"] += 2
            d["毒舌"] += 3
        if means["sadness"] >= 60 and rule_ok("sad"):
            d["温柔"] -= 2
            d["想念"] += 3
        if means["envy"] >= 60 and rule_ok("envy"):
            d["傲娇"] += 2
        if means["joy"] >= 70 and rule_ok("joy"):
            d["活泼"] += 2

        scale = 0.5 if grace else 1.0
        total = 0.0
        for t in TRAITS:
            v = _clamp(d[t] * scale, -8, 8)
            total += v
            d[t] = v
        if abs(total) > 15:
            f = 15 / abs(total)
            for t in TRAITS:
                d[t] *= f
        for t in TRAITS:
            p["traits"][t] = round(_clamp(p["traits"][t] + d[t], 0, 100), 1)

        # 阶段（滞回 + 冷却）
        target = self._target_stage()
        votes = p.setdefault("stageVotes", [])
        votes.append(target)
        p["stageVotes"] = votes[-2:]
        same_two = len(p["stageVotes"]) == 2 and p["stageVotes"][0] == p["stageVotes"][1]
        if same_two and target != p["stage"] and now - int(p.get("stageSince") or 0) >= 48 * 3600:
            p["evolution"].append({
                "day": time.strftime("%Y-%m-%d"), "stageFrom": p["stage"], "stageTo": target,
                "why": "阶段判定", "src": "auto"})
            p["stage"] = target
            p["stageSince"] = now
        # 每日快照（给曲线用）
        hist = self.state.setdefault("history", [])
        day = time.strftime("%Y-%m-%d")
        snap = {"day": day, "em": {k: round(float(v), 1) for k, v in self.state["emotions"].items()},
                "traits": {k: round(float(v), 1) for k, v in p["traits"].items()},
                "stage": p["stage"]}
        if hist and hist[-1].get("day") == day:
            hist[-1] = snap
        else:
            hist.append(snap)
        self.state["history"] = hist[-60:]
        self._save()
        return True

    def _target_stage(self) -> str:
        a = self.state["persona"]["traits"]["傲娇"]
        if self.state["emotions"]["anger"] >= 60:
            return "炸毛"
        if a >= 70:
            return "傲娇·硬撑"
        if a >= 40:
            return "别扭"
        return "软下来"

    # ---------------- 记忆锚点 ----------------
    def _angel_db(self) -> str:
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        cands = [
            os.path.join(data_root, "plugin_data", "astrbot_plugin_angel_memory",
                         "memory_center", "index", "simple_memory.db"),
            os.path.join(data_root, "plugin_data", "astrbot_plugin_angel_memory"),
        ]
        for c in cands:
            if os.path.exists(c):
                return c
        return ""

    def scan_anchors(self):
        """只读天使之魂的记忆库，把确定事件转成一次性人格锚点。"""
        if not self._c("anchor_enabled", True):
            return 0
        path = self._angel_db()
        if not path or not path.endswith(".db"):
            return 0
        import sqlite3

        applied = 0
        try:
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
            rows = conn.execute(
                "SELECT payload_json, created_at_us FROM memory_records "
                "ORDER BY created_at_us DESC LIMIT 30").fetchall()
            conn.close()
        except Exception:  # noqa: BLE001
            return 0
        cd = self.state.setdefault("cooldowns", {})
        now = time.time()
        for payload, _ts in rows:
            raw = str(payload or "")
            try:
                obj = json.loads(raw)
                text = json.dumps(obj, ensure_ascii=False)[:2000]
            except Exception:  # noqa: BLE001
                text = raw[:2000]
            for kind, words, changes in ANCHOR_RULES:
                hit = next((w for w in words if w in text), "")
                if not hit:
                    continue
                key = "anchor:" + hashlib.md5((kind + hit).encode("utf-8")).hexdigest()[:12]
                if now - float(cd.get(key) or 0) < 30 * 86400:
                    continue
                cd[key] = now
                applied += 1
                ev = []
                for name, delta in changes.items():
                    if name in DIM_CN.values() or name in DIMS:
                        dim = {"喜": "joy", "怒": "anger", "哀": "sadness", "惧": "fear",
                               "嫉": "envy", "羞": "shy", "厌": "disgust", "亲": "affection"}.get(name, name)
                        self.add_event(dim, delta, "anchor", f"锚点「{kind}」", "")
                    elif name in TRAITS:
                        p = self.state["persona"]
                        old = p["traits"][name]
                        p["traits"][name] = round(_clamp(old + delta, 0, 100), 1)
                        ev.append({"day": time.strftime("%Y-%m-%d"), "trait": name,
                                   "from": old, "to": p["traits"][name],
                                   "why": f"锚点「{kind}」", "src": "anchor"})
                if ev:
                    self.state["persona"].setdefault("evolution", []).extend(ev)
        if applied:
            self._save()
        return applied

    # ---------------- 旅行事件 ----------------
    def _journey_path(self) -> str:
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        return os.path.join(data_root, "journey_save", "journey.json")

    def _bili_dir(self) -> str:
        """找「我会自己刷B站」(astrbot_plugin_bilibili_ai_bot) 的数据目录。"""
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        pd = os.path.join(data_root, "plugin_data")
        try:
            for name in os.listdir(pd):
                d = os.path.join(pd, name)
                if not os.path.isdir(d):
                    continue
                if any(os.path.exists(os.path.join(d, f)) for f in
                       ("watch_log.json", "video_memory.json", "mood.json", "bilibot.sqlite3")):
                    return d
        except Exception:  # noqa: BLE001
            pass
        return ""

    BILI_MOOD = [
        ("joy", ("开心", "高兴", "兴奋", "期待", "愉快", "满足", "轻松", "元气", "快乐")),
        ("sadness", ("难过", "低落", "emo", "伤心", "失落", "孤独", "压抑", "想哭", "emo了")),
        ("anger", ("生气", "烦躁", "不满", "愤怒", "恼火", "气")),
        ("fear", ("害怕", "紧张", "不安", "恐惧", "担心")),
        ("shy", ("害羞", "脸红", "不好意思")),
        ("affection", ("喜欢", "心动", "爱", "亲近", "温暖", "治愈", "开心地")),
        ("disgust", ("嫌弃", "讨厌", "反感", "恶心")),
        ("envy", ("羡慕", "吃醋", "嫉妒")),
    ]

    def _bili_sentiment(self, text: str):
        if not text:
            return None
        for dim, words in self.BILI_MOOD:
            if any(w in text for w in words):
                return dim
        return None

    def _bili_items(self) -> list:
        """读 BiliBot 的观看记录（watch_log / video_memory），防御式兼容多种结构。"""
        d = self._bili_dir()
        if not d:
            return []
        out = []

        def add(o):
            if isinstance(o, list):
                for x in o:
                    add(x)
            elif isinstance(o, dict):
                title = o.get("title")
                if isinstance(title, str) and title.strip():
                    ts = 0
                    for k in ("captured_at", "watched_at", "updated_at", "created_at", "ts", "time", "t"):
                        v = o.get(k)
                        if isinstance(v, (int, float)) and v > 0:
                            ts = float(v)
                            break
                        if isinstance(v, str) and v:
                            try:
                                ts = float(v)
                                break
                            except Exception:  # noqa: BLE001
                                pass
                    out.append({
                        "title": title.strip(),
                        "score": o.get("score"),
                        "mood": o.get("mood"),
                        "review": o.get("review") or o.get("analysis") or o.get("summary") or "",
                        "ts": ts,
                        "ref": o.get("source_ref") or o.get("bvid") or "",
                    })
                else:
                    for v in o.values():
                        add(v)

        for fn in ("watch_log.json", "video_memory.json"):
            try:
                with open(os.path.join(d, fn), encoding="utf-8") as f:
                    add(json.load(f))
            except Exception:  # noqa: BLE001
                pass
        # 去重、按时间倒序
        seen = set()
        uniq = []
        for it in out:
            k = (it["ref"], it["title"])
            if k in seen:
                continue
            seen.add(k)
            uniq.append(it)
        uniq.sort(key=lambda x: -float(x.get("ts") or 0))
        return uniq

    def _bili_mood_text(self) -> str:
        d = self._bili_dir()
        if not d:
            return ""
        try:
            with open(os.path.join(d, "mood.json"), encoding="utf-8") as f:
                data = json.load(f)
        except Exception:  # noqa: BLE001
            return ""
        if isinstance(data, dict):
            for k in ("label", "mood", "text", "name", "state", "current", "desc", "summary"):
                v = data.get(k)
                if isinstance(v, str) and v.strip():
                    return v.strip()
            for k in ("score", "value", "valence"):
                v = data.get(k)
                if isinstance(v, (int, float)):
                    return "开心" if v >= 60 else ("难过" if v <= 30 else "")
        if isinstance(data, str):
            return data.strip()
        return ""

    def scan_bili(self) -> int:
        """刷B站联动：看过的视频、评分、心情 → 情感事件；摘要留给记忆中枢。"""
        if not self._c("bili_events", True):
            return 0
        items = self._bili_items()
        mood_text = self._bili_mood_text()
        st = self.state
        seen = st.setdefault("biliSeen", [])
        applied = 0
        day = time.strftime("%Y-%m-%d")
        titles = st.setdefault("biliTitles", {}).get(day) or []
        for it in items[:12]:
            ckey_raw = (it.get("ref") or "") + "|" + it["title"] + "|" + str(int(it.get("ts") or 0))
            ckey = "bili:" + hashlib.md5(ckey_raw.encode("utf-8")).hexdigest()[:12]
            if ckey in seen:
                continue
            dim = self._bili_sentiment(str(it.get("mood") or "")) or self._bili_sentiment(str(it.get("review") or ""))
            delta = 6
            if not dim:
                try:
                    sc = float(it.get("score"))
                    if sc >= 8:
                        dim, delta = "joy", 4
                    elif sc <= 3:
                        dim, delta = "sadness", 3
                except Exception:  # noqa: BLE001
                    pass
            seen.append(ckey)
            if dim and self.add_event(dim, delta, "bili", f"B站：看过《{it['title'][:16]}》", ckey):
                applied += 1
            if it["title"] not in titles:
                titles.append(it["title"])
        # 心情变化
        if mood_text:
            prev = st.get("biliMood") or ""
            if prev and prev != mood_text:
                dim = self._bili_sentiment(mood_text) or self._bili_sentiment(prev)
                if dim and self.add_event(dim, 4, "bili", f"B站心情：{mood_text[:16]}",
                                          "bili:mood:" + mood_text[:12]):
                    applied += 1
            st["biliMood"] = mood_text
        st["biliSeen"] = seen[-400:]
        st.setdefault("biliTitles", {})[day] = titles[-8:]
        st["biliTitles"] = {k: v for k, v in st["biliTitles"].items() if k >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 3 * 86400))}
        st["biliSummary"] = {"day": day, "titles": titles[-3:], "mood": mood_text}
        if applied or items:
            self._save()
        return applied

    def scan_journey(self) -> int:
        """把旅行插件今天的活动映射成情感事件；每天最多 3 条，带去重。"""
        if not self._c("journey_events", True):
            return 0
        path = self._journey_path()
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:  # noqa: BLE001
            return 0
        today = data.get("today") or []
        day = str(data.get("day_no") or "")
        applied = 0
        for act in today:
            text = str(act.get("text") or "")
            kind = str(act.get("kind") or "")
            # 先按活动类型映射
            if kind:
                km = {"nature": ("joy", 10, "view"), "culture": ("joy", 6, "culture"),
                      "photo": ("joy", 4, "photo"),
                      "lost": ("anger", 12, "lost"), "settle": ("affection", 8, "settle"),
                      "pet": ("affection", 6, "pet"), "travel": ("joy", 2, "travel")}.get(kind)
                if km:
                    dim, delta, key = km
                    ckey = "journey:" + hashlib.md5((day + key + text[:30]).encode("utf-8")).hexdigest()[:10]
                    if self.add_event(dim, delta, "journey", f"路上：{text[:18]}", ckey):
                        applied += 1
                    if applied >= 3:
                        break
                    continue
            if not text:
                continue
            for words, dim, delta, key in JOURNEY_EVENTS:
                hit = next((w for w in words if w in text), "")
                if not hit:
                    continue
                ckey = "journey:" + hashlib.md5((day + key + text[:30]).encode("utf-8")).hexdigest()[:10]
                if self.add_event(dim, delta, "journey", f"路上：{text[:18]}", ckey):
                    applied += 1
                break
            if applied >= 3:
                break
        return applied

    # ---------------- 行为文件 ----------------
    def write_behaviour(self):
        e = self.state["emotions"]
        t = self.state["persona"]["traits"]
        b = {"sight": 1.0, "fun": 1.0, "social": 1.0, "shop": 1.0,
             "work": 1.0, "stay_in": 0.0, "move_fast": 0.0}
        note = "照常"
        if e["sadness"] >= 60:
            b.update({"sight": 0.6, "fun": 0.7, "social": 0.4, "work": 0.5, "stay_in": 1.5})
            note = "想宅着"
        elif e["anger"] >= 50:
            b.update({"sight": 0.7, "fun": 0.8, "social": 0.3, "work": 1.2, "move_fast": 1.5})
            note = "想赶路"
        elif e["fear"] >= 50:
            b.update({"sight": 0.6, "fun": 0.8, "social": 0.7, "stay_in": 1.2})
            note = "想稳妥点"
        elif e["envy"] >= 50:
            b.update({"fun": 1.2, "shop": 1.8, "social": 0.8})
            note = "想逛街"
        elif e["joy"] >= 60 or e["affection"] >= 70:
            b.update({"sight": 1.3, "fun": 1.3, "social": 1.2})
            note = "想出门"
        proactive = _clamp(0.6 + 0.3 * e["affection"] / 100
                           + 0.3 * t["想念"] / 100 + 0.2 * t["粘人"] / 100, 0.6, 1.8)
        face = self._face()
        data = {"travel": b, "spend": 1.0, "proactive": round(proactive, 2),
                "note": note, "face": face}
        path = str(self._c("behaviour_path") or "") or os.path.join(self._dir(), "behaviour.json")
        try:
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
        except Exception:  # noqa: BLE001
            pass
        return data

    # ---------------- 共享 ----------------
    def _push_hub(self):
        if not self._c("hub_sync", True):
            return
        url = str(self._c("hub_url") or "").rstrip("/")
        if not url:
            return
        e = self.state["emotions"]
        p = self.state["persona"]
        text = (f"她的心情：喜{e['joy']:.0f} 怒{e['anger']:.0f} 哀{e['sadness']:.0f} "
                f"惧{e['fear']:.0f} 嫉{e['envy']:.0f} 羞{e['shy']:.0f} 厌{e['disgust']:.0f} 亲{e['affection']:.0f}；"
                f"人格：{p.get('stage')}（傲娇{p['traits']['傲娇']:.0f} 粘人{p['traits']['粘人']:.0f} "
                f"想念{p['traits']['想念']:.0f}）")
        payload = json.dumps({"text": text[:200], "tags": ["emotion", "persona"],
                              "source": "astrbot", "source_ref": "emotion"}).encode("utf-8")
        try:
            import urllib.request

            req = urllib.request.Request(url + "/v1/memories", data=payload,
                                         headers={"content-type": "application/json"})
            urllib.request.urlopen(req, timeout=5).read()
        except Exception:  # noqa: BLE001
            pass
        # 她的B站摘要
        try:
            bs = self.state.get("biliSummary") or {}
            if bs.get("day") == time.strftime("%Y-%m-%d") and (bs.get("titles") or bs.get("mood")):
                parts = []
                if bs.get("mood"):
                    parts.append("心情：" + str(bs["mood"])[:12])
                if bs.get("titles"):
                    parts.append("看了：" + "、".join(f"《{t[:14]}》" for t in bs["titles"][:3]))
                btext = ("她的B站：" + "；".join(parts))[:200]
                bp = json.dumps({"text": btext, "tags": ["bili", "watch"],
                                 "source": "astrbot", "source_ref": "bili"}).encode("utf-8")
                br = urllib.request.Request(url + "/v1/memories", data=bp,
                                            headers={"content-type": "application/json"})
                urllib.request.urlopen(br, timeout=5).read()
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 提示词 ----------------
    def render_prompt(self) -> str:
        if not self._c("inject_enabled", True):
            return ""
        p = self.state["persona"]
        e = self.state["emotions"]
        stage = p.get("stage") or "傲娇·硬撑"
        strength = max(0, min(100, int(self._c("expression_strength", 80))))
        base = str(self.state.get("base_persona") or "")[:80]
        head = (f"[你是什么样的人] {base}\n" if base else "") + f"[她现在] {stage}：{STAGES.get(stage, '')}。"
        # 心情一句
        if e["joy"] >= 60 and e["affection"] >= 60:
            mood = "心里偏暖。"
        elif e["sadness"] >= 55:
            mood = "有点低落，想被陪。"
        elif e["anger"] >= 55:
            mood = "还在生气。"
        elif e["shy"] >= 55:
            mood = "有点不好意思。"
        else:
            mood = "心情平常。"
        # 表达规则：阶段 + 最强情感维度（强度≥50 才加）
        lines = [STAGE_STYLE.get(stage, "")]
        strongest = sorted(DIMS, key=lambda k: -e[k])
        for dim in strongest:
            if e[dim] >= 55 and len(lines) < 4:
                lines.append(DIM_STYLE.get(dim, ""))
        # 强度：决定规则保留条数与是否加硬约束
        keep = 1 + int(round(strength / 100 * (len(lines) - 1)))
        rules = " ".join(x for x in lines[: max(1, keep)] if x)
        note = self.write_behaviour().get("note", "")
        body = f"{head}{mood}[这轮怎么说] {rules}[倾向] {note}。"
        budget = int(self._c("inject_budget", 220))
        if len(body) > budget:
            body = body[: budget - 1] + "…"
        return body

    # ---------------- 事件抽取 ----------------
    def _net_lexicon(self) -> dict:
        """读言谈插件建的网络表达库（30 秒缓存）。"""
        now = time.time()
        cached = getattr(self, "_net_cache", None)
        if cached and now - cached[1] < 30:
            return cached[0]
        data = {}
        try:
            here = os.path.dirname(os.path.abspath(__file__))
            data_root = os.path.dirname(os.path.dirname(here))
            if os.path.basename(data_root) != "data":
                data_root = os.path.dirname(here)
            with open(os.path.join(data_root, "speech", "net_lexicon.json"), encoding="utf-8") as f:
                d = json.load(f)
            data = d.get("entries") or {}
        except Exception:  # noqa: BLE001
            data = {}
        self._net_cache = (data, now)
        return data

    def _extract(self, text: str) -> list[tuple]:
        """细化抽取：否定跳过、程度加权、问句降敏、每组只取一个词。"""
        if not text or len(text) > 500:
            return []
        text = text.strip()
        is_question = ("?" in text or "？" in text or "吗" in text)
        hits = []
        seen_dims = set()
        for rule in RULES:
            dim, key = rule["dim"], rule["key"]
            if dim in seen_dims:
                continue
            for w in rule["words"]:
                idx = text.find(w)
                if idx < 0:
                    continue
                # 否定词紧邻（"不讨厌""才不是想你"）→ 不算
                pre = text[max(0, idx - 3):idx]
                if any(pre.endswith(n) for n in NEGATORS):
                    continue
                # 问句里的负面词（"你是不是讨厌我"）→ 不算骂
                if is_question and dim in ("anger", "disgust"):
                    continue
                # "滚去睡觉" 这种是自嘲/催睡，不是骂
                if dim == "anger" and w in ("滚", "滚开") and "滚去" in text:
                    continue
                delta = float(rule["delta"])
                pre4 = text[max(0, idx - 4):idx]
                if any(pre4.endswith(a) for a in INTENSIFIERS):
                    delta = min(15.0, delta * 1.3)
                hits.append((dim, delta, key, w))
                seen_dims.add(dim)
                break
        # 网络表达库：用户说了网络词 → 对应情感
        try:
            for term, it in self._net_lexicon().items():
                if len(term) >= 2 and term in text:
                    dim = it.get("emotion") or "neutral"
                    if dim in DIMS and dim not in seen_dims:
                        hits.append((dim, 6.0, "net_" + term, term))
                        seen_dims.add(dim)
        except Exception:  # noqa: BLE001
            pass
        hits.sort(key=lambda x: -x[1])
        return hits[:2]

    # ---------------- 钩子 ----------------
    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_message(self, event: AstrMessageEvent):
        text = (getattr(event, "message_str", "") or "").strip()
        if not text or len(text) > 500:
            return
        try:
            umo = getattr(event, "unified_msg_origin", "") or ""
            if umo:
                self.state["lastUmo"] = umo
                self.state["lastUserAt"] = int(time.time())
        except Exception:  # noqa: BLE001
            pass
        hits = self._extract(text)
        for dim, delta, key, word in hits:
            self.add_event(dim, delta, "user", f"提到「{word}」", key)
        if hits:
            self.write_behaviour()

    @filter.on_llm_request()
    async def inject(self, event: AstrMessageEvent, req):
        try:
            self._decay_since_last()
            self._settle()
            line = self.render_prompt()
            if line:
                sp = getattr(req, "system_prompt", "") or ""
                req.system_prompt = sp + "\n\n" + line + "\n"
        except Exception:  # noqa: BLE001
            logger.warning("[emotion] 注入失败", exc_info=True)

    def _meme_plugin(self):
        """表情包管理器（meme_manager）装了没有；它支持 &&happy&& 标记自动配图。"""
        try:
            md = self.context.get_registered_star("meme_manager")
            return md.star_cls if md and getattr(md, "star_cls", None) else None
        except Exception:  # noqa: BLE001
            return None

    def _face(self) -> str:
        e = self.state["emotions"]
        if e["joy"] >= 60:
            return "开心"
        if e["shy"] >= 55:
            return "害羞"
        if e["anger"] >= 55:
            return "生气"
        if e["sadness"] >= 55:
            return "难过"
        if e["affection"] >= 70:
            return "亲近"
        return "平静"

    def _with_meme_tag(self, text: str) -> str:
        if not self._c("meme_enabled", True):
            return text
        if self._meme_plugin() is None:
            return text
        tag = MEME_TAG.get(self._face(), "")
        return (text + f"&&{tag}&&") if tag else text

    def _proactive_text(self) -> tuple[str, str]:
        e = self.state["emotions"]
        t = self.state["persona"]["traits"]
        stage = self.state["persona"].get("stage")
        kind = random.choices(
            ["travel", "miss", "weather", "photo", "book"],
            weights=[40, 25, 15, 10, 10])[0]
        if kind == "travel":
            text = random.choice(["今天路上看到一片很好的云", "这边的风比想象中大",
                                  "刚在一家小馆子吃了碗面，还行"])
        elif kind == "weather":
            text = random.choice(["明天要降温，记得加件衣服", "这边下雨了，你那边呢"])
        elif kind == "photo":
            text = "拍了张照，等你忙完给你看"
        elif kind == "book":
            text = "书里有一句想读给你听，等你闲下来"
        else:
            text = random.choice(["在忙吗？", "没事，就是想让你知道我在", "今天怎么样"])
        if stage == "傲娇·硬撑":
            text = random.choice([f"才不是想你呢，{text}", f"就是顺路问问，{text}"])
        elif stage == "软下来":
            text = random.choice([f"{text}", f"{text}。想你了"])
        return kind, text

    async def check_proactive(self):
        if not self._c("proactive_enabled", True):
            return None
        now = int(time.time())
        if now < int(self.state.get("mutedUntil") or 0):
            return None
        umo = self.state.get("lastUmo") or ""
        if not umo:
            return None
        last_user = self.state.get("lastUserAt")
        if last_user is None:
            last_user = now
        silence_h = (now - int(last_user)) / 3600
        if silence_h < int(self._c("proactive_silence_hours", 8)):
            return None
        if self.state["persona"]["traits"]["想念"] < int(self._c("proactive_threshold", 40)):
            return None
        hour = time.localtime(now).tm_hour
        qs, qe = int(self._c("quiet_start", 23)), int(self._c("quiet_end", 8))
        quiet = (qs <= hour or hour < qe) if qs > qe else (qs <= hour < qe)
        if quiet:
            return None
        today = time.strftime("%Y-%m-%d")
        logs = [x for x in (self.state.get("proactiveLog") or []) if x.get("day") == today]
        if len(logs) >= int(self._c("proactive_daily_max", 3)):
            return None
        if logs and now - int(logs[-1].get("t") or 0) < 6 * 3600:
            return None
        kind, text = self._proactive_text()
        self.state.setdefault("proactiveLog", []).append(
            {"t": now, "day": today, "type": kind, "text": text, "sent": False})
        self.state["proactiveLog"] = self.state["proactiveLog"][-100:]
        self._save()
        try:
            from astrbot.api.message_components import Plain, MessageChain
            await self.context.send_message(umo, MessageChain().message(Plain(self._with_meme_tag(text))))
            self.state["proactiveLog"][-1]["sent"] = True
        except Exception:  # noqa: BLE001
            logger.warning("[emotion] 主动消息发送失败，已记录素材", exc_info=True)
        return text

    async def _loop(self):
        while True:
            try:
                await asyncio.sleep(1800)
                self._decay_since_last()
                self._settle()
                self.write_behaviour()
                self.scan_anchors()
                self.scan_journey()
                self.scan_bili()
                if int(time.time()) - int(self.state.get("hubPushedAt") or 0) > 6 * 3600:
                    self.state["hubPushedAt"] = int(time.time())
                    self._save()
                    self._push_hub()
                await self.check_proactive()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("[emotion] 定时失败", exc_info=True)

    # ---------------- 命令 ----------------
    @filter.command("emotion")
    async def cmd(self, event: AstrMessageEvent):
        arg = (getattr(event, "message_str", "") or "").strip()
        for p in ("/emotion", "emotion"):
            if arg.lower().startswith(p):
                arg = arg[len(p):].strip()
                break
        self._decay_since_last()
        e = self.state["emotions"]
        p = self.state["persona"]

        if arg in ("解释", "explain"):
            ev = (self.state.get("events") or [])[-5:]
            if not ev:
                yield event.plain_result("最近没有情感事件。")
                return
            lines = [f"{DIM_CN.get(x['dim'], x['dim'])} {x['delta']:+.0f}（{x['why']}）" for x in ev]
            yield event.plain_result("最近的判定：\n" + "\n".join(lines))
            return

        if arg.startswith("人格"):
            sub = arg[2:].strip()
            if sub in ("", "看"):
                t = p["traits"]
                yield event.plain_result(
                    f"人格：{p.get('stage')}（{STAGES.get(p.get('stage'), '')}）\n" +
                    " · ".join(f"{k} {v:.0f}" for k, v in t.items()) + "\n"
                    f"命令：/emotion 人格 傲娇=40 · 回滚 · 预设 温柔 · 日志")
                return
            if sub.startswith("预设"):
                name = sub[2:].strip()
                presets = {
                    "傲娇": {"傲娇": 85, "粘人": 20, "活泼": 55, "温柔": 45, "毒舌": 40, "想念": 30},
                    "温柔": {"傲娇": 25, "粘人": 55, "活泼": 45, "温柔": 85, "毒舌": 10, "想念": 50},
                    "活泼": {"傲娇": 40, "粘人": 50, "活泼": 90, "温柔": 50, "毒舌": 20, "想念": 40},
                    "毒舌": {"傲娇": 60, "粘人": 25, "活泼": 65, "温柔": 30, "毒舌": 85, "想念": 30},
                }
                if name not in presets:
                    yield event.plain_result("可用预设：傲娇 / 温柔 / 活泼 / 毒舌")
                    return
                old = dict(p["traits"])
                p["traits"] = dict(presets[name])
                p.setdefault("evolution", []).append({
                    "day": time.strftime("%Y-%m-%d"), "trait": "全部", "from": old, "to": dict(p["traits"]),
                    "why": f"预设 {name}", "src": "preset"})
                self._save()
                yield event.plain_result(f"换成「{name}」预设了，之后照常演变。")
                return
            if sub == "回滚":
                evs = [x for x in (p.get("evolution") or []) if x.get("trait") not in (None, "全部")]
                if not evs:
                    yield event.plain_result("没有可回滚的改写记录。")
                    return
                last = evs[-1]
                p["traits"][last["trait"]] = last["from"]
                p["evolution"].remove(last)
                self._save()
                yield event.plain_result(f"已撤销：{last['trait']} 回到 {last['from']:.0f}。")
                return
            if sub == "日志":
                evs = (p.get("evolution") or [])[-8:]
                if not evs:
                    yield event.plain_result("还没有演变记录。")
                    return
                lines = []
                for x in evs:
                    if x.get("trait") == "全部":
                        lines.append(f"{x['day']} 预设 {x.get('why','')}")
                    elif x.get("stageFrom"):
                        lines.append(f"{x['day']} 阶段 {x.get('stageFrom')}→{x.get('stageTo')}")
                    else:
                        lines.append(f"{x['day']} {x.get('trait')} {x.get('from')}→{x.get('to')}（{x.get('why','')}）")
                yield event.plain_result("演变日志：\n" + "\n".join(lines))
                return
            if "=" in sub:
                k, v = sub.split("=", 1)
                k = k.strip()
                if k not in TRAITS:
                    yield event.plain_result(f"没有这个特质。可用：{'、'.join(TRAITS)}")
                    return
                try:
                    nv = _clamp(float(v), 0, 100)
                except Exception:  # noqa: BLE001
                    yield event.plain_result("数值要 0–100。")
                    return
                old = p["traits"][k]
                p["traits"][k] = nv
                p["manualUntil"] = int(time.time()) + int(self._c("manual_grace_hours", 168)) * 3600
                p.setdefault("evolution", []).append({
                    "day": time.strftime("%Y-%m-%d"), "trait": k, "from": old, "to": nv,
                    "why": "手动改写", "src": "manual"})
                self._save()
                yield event.plain_result(f"{k} 从 {old:.0f} 改到 {nv:.0f}。手动改过后 7 天内自动演算减半。")
                return
            yield event.plain_result("用法：/emotion 人格 [傲娇=40|回滚|预设 温柔|日志]")
            return

        if arg == "主动":
            logs = (self.state.get("proactiveLog") or [])[-8:]
            if not logs:
                yield event.plain_result("最近没发过主动消息。")
                return
            lines = [f"{time.strftime('%m-%d %H:%M', time.localtime(x['t']))} {x.get('type')}：{x.get('text','')[:40]}"
                     for x in logs]
            yield event.plain_result("主动消息记录：\n" + "\n".join(lines))
            return

        if arg.startswith("静音"):
            self.state["mutedUntil"] = int(time.time()) + 86400
            self._save()
            yield event.plain_result("今天不找你了。")
            return

        if arg in ("重置", "reset"):
            self.state["emotions"] = dict(INIT)
            self.state["persona"]["traits"] = dict(TRAIT_INIT)
            self.state["persona"]["stage"] = "傲娇·硬撑"
            self.state["events"] = []
            self._apply_initial_persona()
            self._save()
            yield event.plain_result("情感和人格都归位了。")
            return

        if arg.startswith("灌"):
            parts = arg[1:].strip().split()
            if len(parts) == 2:
                dim = {"喜": "joy", "怒": "anger", "哀": "sadness", "惧": "fear",
                       "嫉": "envy", "羞": "shy", "厌": "disgust", "亲": "affection"}.get(parts[0], parts[0])
                try:
                    n = float(parts[1])
                    ok = self.add_event(dim, n, "manual", "调试灌入")
                    yield event.plain_result(f"{'灌入成功' if ok else '被上限或冷却挡住'}")
                except Exception:  # noqa: BLE001
                    yield event.plain_result("用法：/emotion 灌 喜 20")
                return

        t = p["traits"]
        yield event.plain_result(
            f"心情：{' '.join(f'{DIM_CN[k]}{e[k]:.0f}' for k in DIMS)}\n"
            f"人格：{p.get('stage')}｜" + " ".join(f"{k}{t[k]:.0f}" for k in TRAITS) + "\n"
            f"命令：解释 · 人格 · 主动 · 静音 1d · 重置")

    # ---------------- 页面 API ----------------
    def _state_view(self) -> dict:
        return {
            "emotions": {k: round(float(v), 1) for k, v in self.state["emotions"].items()},
            "persona": {
                "stage": self.state["persona"].get("stage"),
                "traits": {k: round(float(v), 1) for k, v in self.state["persona"]["traits"].items()},
                "evolution": (self.state["persona"].get("evolution") or [])[-15:],
            },
            "events": (self.state.get("events") or [])[-20:][::-1],
            "proactive": (self.state.get("proactiveLog") or [])[-10:][::-1],
            "history": (self.state.get("history") or [])[-30:],
            "updatedAt": self.state.get("updatedAt"),
        }

    async def page_state(self):
        self._decay_since_last()
        return json_response({"ok": True, "state": self._state_view()})

    async def page_events(self):
        return json_response({"ok": True, "events": (self.state.get("events") or [])[-30:][::-1]})

    async def page_persona(self):
        return json_response({"ok": True, "persona": self._state_view()["persona"]})
