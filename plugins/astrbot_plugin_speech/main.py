# -*- coding: utf-8 -*-
"""AstrBot 插件：言谈（speech）

让她的回复更像真人：句式有长短节奏、口语化、去 AI 公式腔；
素材来自自建联网（热榜/梗），人格只筛选素材类型不乘倍率；
会根据你的反馈学习表达偏好。

命令：
  /talk             状态
  /talk 刷新         立刻联网刷一次素材
  /talk 关 / 开      暂停/恢复
  /talk 解释         看这轮用了什么
  /talk 静 1d        静音 1 天
  /talk 后处理 开/关  回复后处理
  /talk 档 30        网络语用量 0-100
  /talk 学习         看学到的偏好
  /talk 学习 重置    清空学习
  /talk 源           看素材源状态
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import re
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

    logger = logging.getLogger("speech")

try:
    import aiohttp
    _HAS_AIOHTTP = True
except Exception:  # noqa: BLE001
    aiohttp = None
    _HAS_AIOHTTP = False

PLUGIN_NAME = "speech"

DEFAULTS = {
    "speech_enabled": True,
    "style_level": 30,
    "postprocess_enabled": True,
    "refresh_hours": 6,
    "timeout_sec": 8,
    "use_astrbot_search": True,
    "inject_budget": 120,
    "quote_cooldown_hours": 6,
    "sources": ["weibo", "bilibili", "baidu", "toutiao", "douyin", "cnmeme", "cnmeme_emotion", "cnmeme_meme"],
    "blacklist_words": [],
    "serious_topics": [],
    "net_enabled": True,
    "net_terms": [],
    "net_refresh_hours": 6,
    "min_score": 60,
}

UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Mobile Safari/537.36")

# ---------------- 人格 ----------------
STAGE_ALLOW = {
    "傲娇·硬撑": ("sarcasm", "selfmock", "neutral"),
    "别扭": ("neutral", "light"),
    "软下来": ("soft", "light", "neutral"),
    "炸毛": ("sarcasm", "selfmock"),
    "活泼": ("light", "soft", "neutral"),
}
STAGE_BLOCK = {
    "傲娇·硬撑": ("soft", "light"),
    "别扭": ("soft", "sarcasm"),
    "软下来": ("sarcasm",),
    "炸毛": ("soft", "light", "neutral"),
    "活泼": ("serious",),
}
STAGE_STYLE = {
    "傲娇·硬撑": "短句，带点转折，别太顺着；关心用「才不是…只是…」",
    "别扭": "短句，偶尔松口，留点白",
    "软下来": "直球，可以撒娇、用叠词",
    "炸毛": "很短，语气冲，不解释",
    "活泼": "轻快一点，可以夸张、开玩笑",
}
RHYTHM = "短句为主，偶尔一句长的；别每句一样长。"
TABOO = "别说「首先/其次/综上所述」「作为AI」「希望对你有帮助」这类公式腔。"

# ---------------- 素材源 ----------------
SOURCES = {
    "weibo": {"urls": ["https://weibo.com/ajax/side/hotSearch",
                       "https://weibo.com/ajax/statuses/hot_band"], "kind": "weibo"},
    "bilibili": {"urls": ["https://api.bilibili.com/x/web-interface/search/square?limit=10",
                          "https://app.bilibili.com/x/v2/search/trending/ranking?limit=50"],
                 "kind": "bilibili"},
    "baidu": {"urls": ["https://top.baidu.com/api/board?platform=wise&tab=realtime"], "kind": "baidu"},
    "toutiao": {"urls": ["https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"], "kind": "toutiao"},
    "douyin": {"urls": ["https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"], "kind": "douyin"},
    "cnmeme": {"urls": ["https://cnmeme.wiki/api/v1/public/memes?limit=10"], "kind": "cnmeme"},
    "cnmeme_emotion": {"urls": ["https://cnmeme.wiki/api/v1/public/memes?tag=%E6%83%85%E7%BB%AA%E8%A1%A8%E8%BE%BE&limit=20"],
                       "kind": "cnmeme", "cat": "emotion"},
    "cnmeme_meme": {"urls": ["https://cnmeme.wiki/api/v1/public/memes?tag=%E7%8E%A9%E6%A2%97&limit=20"],
                    "kind": "cnmeme", "cat": "meme"},
}

NET_TERMS = [
    "笑死", "绷不住", "破防", "emo", "无语", "绝了", "栓Q", "我真的会谢", "芭比Q", "阴阳怪气",
    "显眼包", "搭子", "躺平", "摆烂", "内卷", "主打一个", "尊嘟假嘟", "哈基米", "遥遥领先",
    "city不city", "班味", "松弛感", "红温", "水灵灵地", "家人们谁懂啊", "666", "yyds", "awsl",
    "xswl", "绝绝子", "蚌埠住了", "社恐", "社牛", "大冤种", "抽象", "整活", "电子榨菜",
    "情绪价值", "摸鱼", "乐子人", "嘴替", "i人", "e人", "MBTI", "偷感", "小孩哥", "猫meme",
    "citywalk", "特种兵", "精神状态良好", "我裂开了", "杀疯了", "封神", "泰裤辣", "孤寡",
    "真香", "凡尔赛", "打工人", "废话文学", "电子木鱼", "冤种", "神仙打架",
]
CAT_CN = {"emotion": "情感表达", "meme": "梗", "news": "时事热点"}
HUMAN_STYLE = "像微信聊天那样说话：用语气词、可以停顿和省略，别像播报、列点或客服。"
HUMAN_WORDS = [
    "啊", "呀", "嘛", "呢", "吧", "诶", "哎", "哈", "哦", "噢", "唔", "嗯", "我", "你",
    "咱", "谁", "真的", "居然", "竟然", "突然", "啥", "咋", "怎么", "为什么", "救命",
    "天哪", "我的天", "好家伙", "无语", "笑死", "不是吧", "不会吧", "其实", "反正",
    "有点", "挺", "超级", "巨", "贼", "可", "就", "才", "都", "还", "又", "也",
]
OFFICIAL_WORDS = [
    "据悉", "获悉", "通报", "数据显示", "同比", "环比", "宣布", "发布", "召开", "指出",
    "表示", "记者", "报道", "官方", "回应称", "推进", "深化", "落实", "统筹", "部署",
    "调研", "出席", "会见", "致辞", "座谈", "印发", "公布", "实施", "优化", "提升",
    "持续", "助力", "赋能", "高质量发展", "新质生产力", "全会", "报告指出", "增长",
    "下降", "举行", "开展", "组织", "要求", "强调", "明确",
]
HOT_SOURCES = {"weibo", "bilibili", "baidu", "toutiao", "douyin"}
EMOTION_WORDS = [
    "开心", "难过", "委屈", "生气", "心疼", "感动", "想你", "喜欢", "爱", "崩溃", "emo",
    "治愈", "温柔", "遗憾", "孤单", "焦虑", "烦恼", "快乐", "幸福", "温暖", "舍不得",
    "心累", "失落", "搞笑", "好笑", "泪目", "笑死", "无语", "绝了", "甜", "烦", "累",
    "委屈巴巴", "破防", "想哭", "害怕", "紧张", "害羞", "可爱", "抱抱", "早安", "晚安",
    "加油", "辛苦了", "懂你", "谁懂", "热死", "冷死", "困", "馋", "治愈系", "好家伙",
    "泪崩", "心酸", "暖心", "治愈", "上头", "下头", "意难平", "松弛", "内耗",
]
MEME_TERMS = NET_TERMS + [
    "梗", "表情包", "抽象", "整活", "弹幕", "赢麻", "麻了", "绝活", "整挺好", "蚌埠住",
    "lol", "233", "哈哈哈", "笑不活", "太秀", "离大谱", "离谱", "好家伙", "我服了", "发疯",
    "牛", "裤辣", "i人", "e人", "上头", "下头", "显眼包", "整挺好", "抽象文化", "乐子",
]
NEWS_HINTS = [
    "发布", "宣布", "回应", "通报", "警方", "官方", "新规", "政策", "上线", "升级",
    "夺冠", "比赛", "票房", "预售", "开幕", "闭幕", "曝光", "争议", "起诉", "调查",
    "销量", "价格", "涨价", "降价", "会议", "选举", "外交", "军事", "袭击", "地震",
    "台风", "暴雨", "回暖", "降温", "交通", "地铁", "航班", "考试", "放假", "春节",
    "国庆", "开学", "毕业", "就业", "医保", "天气", "预警", "名单", "排名", "成绩",
    "获刑", "判刑", "人事", "任命", "辞职", "发布会", "论坛", "峰会", "大会", "签约",
    "合作", "收购", "融资", "上市", "出口", "进口", "增长", "下降", "破纪录", "纪录",
    "年度报告", "来袭", "新闻", "回应", "数据", "报告", "强震", "震级",
]
AD_WORDS = [
    "优惠", "领券", "点击", "下载", "加群", "入群", "私信", "抽奖", "免费领", "报名",
    "购买", "下单", "二维码", "招商", "代理", "赚钱", "兼职", "广告", "推广", "秒杀",
    "折扣", "特价", "关注", "点赞", "转发", "评论区",
]

EMO_WORDS = [
    ("joy", ("好笑", "搞笑", "开心", "欢乐", "大笑", "幽默", "玩梗", "轻松")),
    ("sadness", ("难过", "伤心", "哭", "悲伤", "失落", "抑郁", "emo", "破防", "心碎")),
    ("anger", ("生气", "愤怒", "不满", "暴躁", "气死")),
    ("affection", ("可爱", "喜欢", "沉迷", "磕", "甜", "亲昵")),
    ("shy", ("害羞", "脸红", "不好意思")),
    ("fear", ("害怕", "恐惧", "惊恐", "吓人")),
    ("disgust", ("嫌弃", "恶心", "厌恶")),
]
ATT_WORDS = [
    ("sarcasm", ("反讽", "阴阳", "嘲讽", "讽刺", "调侃")),
    ("selfmock", ("自嘲", "自黑")),
    ("soft", ("撒娇", "卖萌", "可爱")),
    ("light", ("轻松", "玩笑", "开心", "玩梗")),
]
EMO_CN = {"joy": "喜", "sadness": "哀", "anger": "怒", "affection": "亲",
          "shy": "羞", "fear": "惧", "disgust": "厌", "neutral": "中性"}
ATT_CN = {"sarcasm": "反讽", "selfmock": "自嘲", "soft": "撒娇", "light": "轻松", "neutral": "中性"}

BUILTIN = [
    {"text": "今天有点累，但还行", "tag": "light", "cat": "emotion"},
    {"text": "这天气挺舒服的", "tag": "light"},
    {"text": "路上风有点大", "tag": "light"},
    {"text": "这会儿正好发呆", "tag": "neutral"},
    {"text": "还行吧", "tag": "neutral"},
    {"text": "晚点再说", "tag": "neutral"},
    {"text": "想你了", "tag": "soft"},
    {"text": "抱抱", "tag": "soft"},
    {"text": "早点睡", "tag": "soft"},
    {"text": "路上小心", "tag": "soft"},
    {"text": "你可真行", "tag": "sarcasm"},
    {"text": "又来了", "tag": "sarcasm"},
    {"text": "服了你了", "tag": "sarcasm"},
    {"text": "我这记性", "tag": "selfmock"},
    {"text": "又迷路了", "tag": "selfmock"},
]

# ---------------- 安全 ----------------
BUILTIN_BLOCK = [
    "台独", "六四", "法轮", "习近平", "傻逼", "操你", "妈的", "去死", "自杀", "毒品",
    "赌博", "诈骗", "约炮", "裸聊", "色情", "色情网站",
]
SERIOUS_WORDS = [
    "地震", "强震", "震级", "事故", "伤亡", "去世", "病逝", "灾难", "车祸", "战争",
    "空难", "疫情", "传染病", "葬礼", "火灾", "溺水", "遇难", "遗体", "爆炸", "塌方",
    "中毒", "死亡", "刑事强制", "判决", "获刑", "查处", "造假", "骗局", "袭击", "恶性",
]

# ---------------- 去 AI 公式腔 ----------------
AI_RULES = [
    (r"首先[，,、]\s*", ""),
    (r"其次[，,、]\s*", ""),
    (r"最后[，,、]\s*", ""),
    (r"再次[，,、]\s*", ""),
    (r"此外[，,]\s*", ""),
    (r"另外[，,]\s*", ""),
    (r"综上所述[，,]?", ""),
    (r"总而言之[，,]?", ""),
    (r"总的来说[，,]?", ""),
    (r"值得注意的是[，,]?", ""),
    (r"需要指出的是[，,]?", ""),
    (r"需要说明的是[，,]?", ""),
    (r"值得一提的是[，,]?", ""),
    (r"不可否认的是[，,]?", ""),
    (r"作为(一个)?(AI|人工智能|大语言模型)[，,]?\s*", ""),
    (r"我作为(一个)?(AI|人工智能)[，,]?\s*", ""),
    (r"希望对(你|您)(有|有所)?帮助[。！!]?", ""),
    (r"如果还有(什么)?问题.{0,12}(随时|可以).{0,8}问[我我]?[。！!]?", ""),
    (r"有问题随时问我[。！!]?", ""),
    (r"以上就是(我的回答|全部内容)[。！!]?", ""),
    (r"希望以上内容对(你|您)有帮助[。！!]?", ""),
    (r"我会尽量\s*", ""),
    (r"以下是我为(你|您)整理的[：:]?", ""),
    (r"让我们一步步来[，,。]?\s*", ""),
    (r"我们可以从以下几个方面.{0,8}[：:]?\s*", ""),
    (r"首先我们需要明确[，,]?\s*", ""),
    (r"那么接下来[，,]?\s*", ""),
    (r"以下是.{0,16}[：:]\s*", ""),
    (r"！{2,}", "！"),
    (r"。。。+", "…"),
]

POS_WORDS = ("哈哈", "笑死", "可爱", "谢谢", "继续", "好耶", "不错", "喜欢", "好玩")
NEG_WORDS = ("别这么说话", "正常点", "太油", "太做作", "好奇怪", "好机械", "像机器人", "太啰嗦", "太短")


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def fmt_ts(ts) -> str:
    if not ts:
        return "还没抓过"
    return time.strftime("%m-%d %H:%M", time.localtime(int(ts)))


def _md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8", "ignore")).hexdigest()[:10]


class SpeechSystem(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        self.state = self._load()
        try:
            self._normalize_cache()
        except Exception:  # noqa: BLE001
            pass
        self._pending = None
        self._last_err = {}
        self._emo_cache = ((0, ""), 0.0)
        try:
            asyncio.get_event_loop().create_task(self._loop())
        except Exception:  # noqa: BLE001
            pass
        for route, handler, method, desc in (
            (f"/{PLUGIN_NAME}/state", self.page_state, ["GET"], "Speech state"),
            (f"/{PLUGIN_NAME}/refresh", self.page_refresh, ["POST"], "Refresh sources"),
        ):
            try:
                context.register_web_api(route, handler, method, desc)
            except Exception:  # noqa: BLE001
                logger.warning("[speech] 可视化接口注册失败", exc_info=True)

    # ---------------- 配置/存储 ----------------
    def _c(self, key, default=None):
        v = self.config.get(key)
        if v is None:
            for grp in ("base", "learn"):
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
        d = os.path.join(data_root, "speech")
        os.makedirs(d, exist_ok=True)
        return d

    def _path(self) -> str:
        return os.path.join(self._dir(), "state.json")

    def _default_state(self) -> dict:
        return {
            "v": 1,
            "cache": [],
            "used": {},
            "style": {"lastRefresh": 0, "failures": {}, "degradeUntil": 0},
            "feedback": {"mutedUntil": 0, "level": int(self._c("style_level", 30)), "lastComplaint": 0},
            "counter": {"postprocessEdited": 0, "injected": 0},
            "learn": {
                "prefs": {"short": 0.5, "mid": 0.3, "long": 0.2, "toneWords": 0.5, "meme": 0.4},
                "tagWeight": {"light": 0.5, "soft": 0.5, "sarcasm": 0.5, "selfmock": 0.5, "neutral": 0.5},
                "patterns": [],
                "lexicon": [],
                "lastLearn": 0,
                "samples": 0,
            },
        }

    def _load(self) -> dict:
        p = self._path()
        for cand in (p, p + ".bak1.json", p + ".bak2.json"):
            try:
                with open(cand, encoding="utf-8") as f:
                    d = json.load(f)
                    if isinstance(d, dict) and d.get("v"):
                        d.setdefault("cache", [])
                        d.setdefault("used", {})
                        d.setdefault("style", {"lastRefresh": 0, "failures": {}, "degradeUntil": 0})
                        d.setdefault("feedback", {"mutedUntil": 0, "level": 30, "lastComplaint": 0})
                        d.setdefault("counter", {"postprocessEdited": 0, "injected": 0})
                        d.setdefault("learn", self._default_state()["learn"])
                        return d
            except Exception:  # noqa: BLE001
                continue
        return self._default_state()

    def _save(self):
        p = self._path()
        try:
            if os.path.exists(p):
                try:
                    import shutil as _sh

                    _sh.copyfile(p, p + ".bak1.json")
                except Exception:  # noqa: BLE001
                    pass
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=1)
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001
            logger.warning("[speech] 保存失败", exc_info=True)

    # ---------------- 读别的插件 ----------------
    def _data_root(self) -> str:
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        return data_root

    def _emotion_info(self) -> dict:
        """读情感插件的阶段和八维（30 秒缓存）。"""
        now = time.time()
        cached = getattr(self, "_emo_full", None)
        if cached and now - cached[1] < 30:
            return cached[0]
        info = {"stage": "", "emotions": {}}
        try:
            with open(os.path.join(self._data_root(), "emotion", "state.json"), encoding="utf-8") as f:
                d = json.load(f)
            info["stage"] = str((d.get("persona") or {}).get("stage") or "")
            em = d.get("emotions") or {}
            info["emotions"] = {k: float(em.get(k, 0)) for k in
                                ("joy", "anger", "sadness", "fear", "envy", "shy", "disgust", "affection")}
        except Exception:  # noqa: BLE001
            pass
        self._emo_full = (info, now)
        return info

    def _emotion_stage(self) -> str:
        return self._emotion_info().get("stage") or ""

    def _journey_city(self) -> str:
        try:
            with open(os.path.join(self._data_root(), "journey_save", "journey.json"), encoding="utf-8") as f:
                d = json.load(f)
            return str(d.get("city") or "")
        except Exception:  # noqa: BLE001
            return ""

    # ---------------- 安全 ----------------
    def _safe(self, text: str) -> bool:
        if not text or len(text) < 2 or len(text) > 60:
            return False
        if "http" in text or "@" in text:
            return False
        if not re.search(r"[\u4e00-\u9fff]", text):
            return False
        for w in BUILTIN_BLOCK + list(self._c("blacklist_words", []) or []):
            if w and w in text:
                return False
        return True

    def _serious(self, text: str) -> bool:
        words = SERIOUS_WORDS + list(self._c("serious_topics", []) or [])
        return any(w and w in text for w in words)

    # ---------------- 网络表达库 ----------------
    def _net_path(self) -> str:
        return os.path.join(self._dir(), "net_lexicon.json")

    def _load_net(self) -> dict:
        try:
            with open(self._net_path(), encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    d.setdefault("entries", {})
                    d.setdefault("lastFetch", 0)
                    return d
        except Exception:  # noqa: BLE001
            pass
        return {"v": 1, "entries": {}, "lastFetch": 0}

    def _save_net(self, d: dict):
        try:
            tmp = self._net_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self._net_path())
        except Exception:  # noqa: BLE001
            logger.warning("[speech] 网络词库保存失败", exc_info=True)

    @staticmethod
    def _guess_emotion(text: str) -> str:
        for emo, words in EMO_WORDS:
            if any(w in text for w in words):
                return emo
        return "neutral"

    @staticmethod
    def _guess_attitude(text: str) -> str:
        for att, words in ATT_WORDS:
            if any(w in text for w in words):
                return att
        return "neutral"

    async def refresh_lexicon(self, max_new: int = 15) -> int:
        """向 cnmeme.wiki 公开接口查网络表达释义，建本地库。"""
        net = self._load_net()
        entries = net.get("entries") or {}
        terms = list(NET_TERMS) + list(self._c("net_terms", []) or [])
        todo = [t for t in terms if t not in entries][:max_new]
        if not todo:
            net["lastFetch"] = int(time.time())
            self._save_net(net)
            return 0
        sem = asyncio.Semaphore(3)
        timeout = int(self._c("timeout_sec", 8))

        async def one(term: str):
            url = "https://cnmeme.wiki/api/v1/public/memes?q=" + __import__("urllib.parse").parse.quote(term) + "&limit=2"
            async with sem:
                try:
                    if _HAS_AIOHTTP:
                        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
                            async with s.get(url, headers={"User-Agent": "CNMemeWikiPlugin/1.0"}) as r:
                                if r.status != 200:
                                    return None
                                d = json.loads(await r.text())
                    else:
                        import urllib.request

                        req = urllib.request.Request(url, headers={"User-Agent": "CNMemeWikiPlugin/1.0"})
                        with urllib.request.urlopen(req, timeout=timeout) as r:
                            d = json.loads(r.read().decode("utf-8", "ignore"))
                except Exception:  # noqa: BLE001
                    return None
            items = d.get("items") or []
            best = None
            for it in items:
                title = str(it.get("title") or "")
                aliases = it.get("aliases") or []
                score = 0
                if term == title:
                    score = 4
                elif term in aliases:
                    score = 3
                elif term in title:
                    score = 2
                if score and (best is None or score > best[0]):
                    best = (score, it)
            if best:
                it = best[1]
                title = str(it.get("title") or "")
                summary = re.sub(r"\s+", " ", str(it.get("summary") or ""))
                summary = re.sub(r"^(来源|出处)\s*", "", summary).strip()
                meaning = summary[:48] if summary else title
                blob = title + " " + meaning + " " + " ".join(it.get("tags") or [])
                return {
                    "term": term, "title": title, "meaning": meaning,
                    "emotion": self._guess_emotion(blob), "attitude": self._guess_attitude(blob),
                    "tags": (it.get("tags") or [])[:6], "source": "cnmeme", "ts": int(time.time()),
                }
            return None

        results = await asyncio.gather(*[one(t) for t in todo])
        added = 0
        for r in results:
            if r:
                entries[r["term"]] = r
                added += 1
        net["entries"] = entries
        net["lastFetch"] = int(time.time())
        self._save_net(net)
        return added

    def _match_lexicon(self, text: str) -> list:
        if not text:
            return []
        net = self._load_net()
        entries = net.get("entries") or {}
        hits = []
        for term, it in entries.items():
            if len(term) >= 2 and term in text:
                hits.append(it)
        hits.sort(key=lambda x: -len(x.get("term", "")))
        return hits[:3]

    # ---------------- 抓取 ----------------
    async def _get_text(self, url: str):
        """先 urllib（尊重环境代理），失败再试 aiohttp。返回 (body, err)。"""
        timeout = int(self._c("timeout_sec", 8))
        parts = url.split("/")
        referer = parts[0] + "//" + parts[2] + "/" if len(parts) > 2 else ""
        headers = {"User-Agent": UA, "Referer": referer,
                   "Accept": "application/json,text/plain,*/*",
                   "Accept-Language": "zh-CN,zh;q=0.9"}

        def _urllib():
            import urllib.request

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "ignore")

        err = ""
        try:
            status, body = await asyncio.to_thread(_urllib)
            if status == 200:
                return body, ""
            err = f"HTTP {status}"
        except Exception as e:  # noqa: BLE001
            code = getattr(e, "code", "")
            err = f"{type(e).__name__}" + (f" {code}" if code else "")

        if _HAS_AIOHTTP:
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
                    async with s.get(url, headers=headers) as r:
                        if r.status == 200:
                            return await r.text(errors="ignore"), ""
                        err = err + f" / HTTP {r.status}"
            except Exception as e:  # noqa: BLE001
                err = err + f" / {type(e).__name__}"
        return "", err

    async def _fetch_one(self, kind: str, spec: dict) -> list[str]:
        urls = spec.get("urls") or ([spec["url"]] if spec.get("url") else [])
        body = ""
        err = ""
        for u in urls:
            body, err = await self._get_text(u)
            if body:
                break
        if not body:
            self._last_err[kind] = err or "请求失败"
            return []
        out = []
        try:
            if kind == "weibo":
                d = json.loads(body)
                data = d.get("data") or {}
                for it in (data.get("realtime") or []):
                    w = it.get("word") or it.get("note") or ""
                    if w:
                        out.append(str(w))
                for it in (data.get("band_list") or []):
                    w = it.get("word") or it.get("note") or ""
                    if w:
                        out.append(str(w))
            elif kind == "bilibili":
                d = json.loads(body)
                data = d.get("data") or {}
                lst = ((data.get("trending") or {}).get("list") or data.get("list") or [])
                for it in lst:
                    w = it.get("keyword") or it.get("show_name") or ""
                    if w:
                        out.append(str(w))
            elif kind == "baidu":
                d = json.loads(body)

                def walk(o):
                    res = []
                    if isinstance(o, dict):
                        w = o.get("word")
                        if isinstance(w, str) and w:
                            res.append(w)
                        for v in o.values():
                            res.extend(walk(v))
                    elif isinstance(o, list):
                        for v in o:
                            res.extend(walk(v))
                    return res

                out = walk(d)[:15]
            elif kind == "toutiao":
                d = json.loads(body)
                for it in d.get("data") or []:
                    w = it.get("Title") or ""
                    if w:
                        out.append(str(w))
            elif kind == "douyin":
                d = json.loads(body)
                for it in d.get("word_list") or []:
                    w = it.get("word") or ""
                    if w:
                        out.append(str(w))
            elif kind == "cnmeme":
                d = json.loads(body)
                for it in d.get("items") or []:
                    w = it.get("title") or ""
                    if w:
                        out.append(str(w))
        except Exception as e:  # noqa: BLE001
            self._last_err[kind] = f"解析失败：{type(e).__name__}"
            return []
        seen = set()
        res = []
        for w in out:
            w = w.strip()
            if w and w not in seen and self._safe(w):
                seen.add(w)
                res.append(w)
            if len(res) >= 8:
                break
        return res

    def _min_score(self) -> int:
        return int(self._c("min_score", 60))

    def _classify(self, text: str, source: str = "", hint: str = "") -> str:
        """素材分类：情感表达 / 梗 / 时事热点；其他丢弃。"""
        t = str(text or "").strip()
        if not t or len(t) < 2:
            return ""
        if any(w in t for w in AD_WORDS):
            return ""
        detected = ""
        if any(w in t for w in NEWS_HINTS):
            detected = "news"
        elif any(w in t for w in MEME_TERMS):
            detected = "meme"
        elif any(w in t for w in EMOTION_WORDS):
            detected = "emotion"
        elif source in HOT_SOURCES:
            detected = "news"
        hint = hint if hint in CAT_CN else ""
        if detected == "news":
            return "news"
        if hint:
            return hint
        return detected

    def _score_material(self, text: str, cat: str, source: str = "") -> int:
        """给素材打分 0-100，只有高分才入库。"""
        t = str(text or "").strip()
        n = len(t)
        if n < 2 or n > 42:
            return 0
        if any(w in t for w in AD_WORDS):
            return 0
        if any(w in t for w in BUILTIN_BLOCK):
            return 0
        base = {"emotion": 55, "meme": 58, "news": 50}.get(cat, 0)
        if not base:
            return 0
        s = base
        if n <= 8:
            s += 20
        elif n <= 16:
            s += 16
        elif n <= 26:
            s += 10
        elif n <= 42:
            s += 4
        words = EMOTION_WORDS if cat == "emotion" else MEME_TERMS if cat == "meme" else NEWS_HINTS
        cnt = sum(t.count(w) for w in words)
        s += min(12, cnt * 6)
        # 拟人度：口语词、语气词、第一二人称加分；官腔/播报词扣分
        human = sum(1 for w in HUMAN_WORDS if w in t)
        s += min(12, human * 2)
        official = sum(1 for w in OFFICIAL_WORDS if w in t)
        s -= min(28, official * 12)
        if any(w in t for w in SERIOUS_WORDS):
            s -= 25
        if t.endswith(("？", "?", "…", "吧", "啊", "呀", "呢", "嘛")):
            s += 4
        s += {"cnmeme_emotion": 8, "cnmeme_meme": 8, "builtin": 8}.get(source, 0)
        s += random.randint(-3, 3)
        return _clamp(s, 0, 100)

    def _normalize_cache(self):
        """老缓存重新分类、打分、过滤。"""
        out = []
        for it in self.state.get("cache") or []:
            t = str(it.get("text") or "")
            src = it.get("source") or ""
            if "cat" not in it or "score" not in it:
                cat = self._classify(t, src, "")
                if not cat:
                    continue
                if src == "builtin":
                    cat = "emotion"
                sc = self._score_material(t, cat, src)
                if sc < self._min_score():
                    continue
                it["cat"] = cat
                it["score"] = sc
            elif it.get("cat") not in CAT_CN:
                continue
            elif int(it.get("score") or 0) < self._min_score():
                continue
            iid = _md5(t)
            if any(o.get("id") == iid for o in out):
                continue
            it["id"] = iid
            out.append(it)
        self.state["cache"] = out

    def _guess_tag(self, text: str) -> str:
        if any(w in text for w in ("撒娇", "可爱", "萌", "抱抱", "想你")):
            return "soft"
        if any(w in text for w in ("吐槽", "无语", "笑死", "离谱", "服了")):
            return "sarcasm"
        if any(w in text for w in ("迷路", "记性", "我认路")):
            return "selfmock"
        return "light"

    async def refresh(self) -> int:
        now = time.time()
        style = self.state.setdefault("style", {})
        if now < float(style.get("degradeUntil") or 0):
            return 0
        enabled = set(self._c("sources", DEFAULTS["sources"]) or [])
        added = 0
        stats = {"raw": 0, "dropped": 0, "accepted": 0,
                 "byCat": {"emotion": 0, "meme": 0, "news": 0}}
        cache = self.state.setdefault("cache", [])
        have = {it.get("id") for it in cache}
        min_score = self._min_score()
        for key, spec in SOURCES.items():
            if key not in enabled:
                continue
            if int((style.get("failures") or {}).get(key, 0)) >= 3:
                continue
            items = await self._fetch_one(spec["kind"], spec)
            if not items:
                style.setdefault("failures", {})[key] = int((style.get("failures") or {}).get(key, 0)) + 1
                style.setdefault("errors", {})[key] = self._last_err.get(key, "解析为空")
                continue
            style.setdefault("failures", {})[key] = 0
            (style.get("errors") or {}).pop(key, None)
            stats["raw"] += len(items)
            scored = []
            for w in items:
                cat = self._classify(w, key, spec.get("cat") or "")
                if not cat:
                    stats["dropped"] += 1
                    continue
                sc = self._score_material(w, cat, key)
                if sc < min_score:
                    stats["dropped"] += 1
                    continue
                scored.append((sc, w, cat))
            scored.sort(key=lambda x: -x[0])
            for sc, w, cat in scored[:8]:
                iid = _md5(w)
                if iid in have:
                    continue
                cache.append({"id": iid, "text": w[:40], "tag": self._guess_tag(w),
                              "cat": cat, "score": int(sc), "source": key, "ts": int(now)})
                have.add(iid)
                added += 1
                stats["accepted"] += 1
                stats["byCat"][cat] += 1
        # 内置词库兜底常驻（情感表达类）
        for b in BUILTIN:
            iid = _md5(b["text"])
            if iid in have:
                continue
            bcat = b.get("cat") or "emotion"
            bsc = max(self._min_score(), self._score_material(b["text"], bcat, "builtin"))
            cache.append({"id": iid, "text": b["text"], "tag": b["tag"], "cat": bcat,
                          "score": int(bsc), "source": "builtin", "ts": int(now)})
            have.add(iid)
        cache[:] = [it for it in cache if now - (it.get("ts") or 0) <= 7 * 86400][-200:]
        style["lastRefresh"] = int(now)
        style["lastStats"] = dict(stats, t=int(now))
        self._save()
        return added

    # ---------------- 挑选 ----------------
    def _level(self) -> int:
        lv = int(self._c("style_level", 30))
        fb = self.state.get("feedback") or {}
        if fb.get("level") is not None:
            lv = int(fb["level"])
        return _clamp(lv, 0, 100)

    def _n_for_level(self, level: int) -> int:
        if level <= 20:
            return 0
        if level <= 40:
            return 1
        if level <= 70:
            return 2
        return 3

    def _pick(self, user_text: str, stage: str, n: int) -> list[dict]:
        if n <= 0:
            return []
        now = time.time()
        used = self.state.setdefault("used", {})
        cd = int(self._c("quote_cooldown_hours", 6)) * 3600
        allow = STAGE_ALLOW.get(stage, ("neutral", "light"))
        block = STAGE_BLOCK.get(stage, ())
        learn = self.state.setdefault("learn", {})
        tag_w = learn.get("tagWeight") or {}
        cands = []
        for it in self.state.get("cache") or []:
            tag = it.get("tag") or "light"
            if tag in block or tag not in allow:
                continue
            if now - float(used.get(it.get("id")) or 0) < cd:
                continue
            if now - (it.get("ts") or 0) > 7 * 86400:
                continue
            if not self._safe(it.get("text", "")):
                continue
            rel = self._rel(it["text"], user_text)
            if it.get("cat") == "news" and rel < 0.12:
                continue
            score = (0.45 * rel
                     + 0.22 * random.random()
                     + 0.18 * float(tag_w.get(tag, 0.5))
                     + 0.15 * (float(it.get("score") or 60) / 100.0))
            cands.append((score, it))
        cands.sort(key=lambda x: -x[0])
        picks = []
        news_n = 0
        for _s, it in cands:
            if len(picks) >= n:
                break
            if it.get("cat") == "news":
                if news_n >= 1:
                    continue
                news_n += 1
            picks.append(it)
        for it in picks:
            used[it.get("id")] = now
        return picks

    @staticmethod
    def _rel(a: str, b: str) -> float:
        aa = re.sub(r"\W", "", a or "")
        bb = re.sub(r"\W", "", b or "")
        if len(aa) < 2 or len(bb) < 2:
            return 0.0
        sa = {aa[i:i + 2] for i in range(len(aa) - 1)}
        sb = {bb[i:i + 2] for i in range(len(bb) - 1)}
        return len(sa & sb) / max(1, min(len(sa), len(sb)))

    # ---------------- 学习 ----------------
    @staticmethod
    def _signal(text: str) -> int:
        if not text:
            return 0
        if any(w in text for w in NEG_WORDS):
            return -1
        if any(w in text for w in POS_WORDS):
            return 1
        return 0

    def _reply_features(self, text: str) -> dict:
        sents = [s for s in re.split(r"[。！？!?…\n]+", text or "") if s.strip()]
        total = max(1, len(sents))
        short = sum(1 for s in sents if len(s) <= 10)
        tone = sum((text or "").count(c) for c in "呀嘛呢啦哈嗯")
        return {
            "short": round(short / total, 2),
            "tone": tone,
            "question": 1 if "？" in (text or "") or "?" in (text or "") else 0,
            "ellipsis": 1 if "…" in (text or "") or "。。。" in (text or "") else 0,
        }

    def _learn_from(self, picks: list, feats: dict, signal: int):
        learn = self.state.setdefault("learn", {})
        tw = learn.setdefault("tagWeight", {})
        for it in picks or []:
            tag = it.get("tag") or "light"
            w = float(tw.get(tag, 0.5))
            w = w + 0.1 * (1 - w) if signal > 0 else w * 0.75
            tw[tag] = round(_clamp(w, 0.05, 1), 3)
        learn["samples"] = int(learn.get("samples", 0)) + 1
        learn["lastLearn"] = int(time.time())

    def _apply_feedback(self, signal: int):
        if signal == 0 or not self._pending:
            return
        self._learn_from(self._pending.get("picks") or [], {}, signal)
        if signal < 0:
            fb = self.state.setdefault("feedback", {})
            fb["level"] = max(0, int(self._level()) - 10)
            fb["lastComplaint"] = int(time.time())
        self._pending = None
        self._save()

    # ---------------- 注入 ----------------
    def _render_block(self, stage: str, picks: list, emotions: dict = None, hits: list = None) -> str:
        e = emotions or {}
        mood = []
        if e.get("joy", 0) >= 60:
            mood.append("轻快一点")
        if e.get("sadness", 0) >= 55:
            mood.append("话少、慢")
        if e.get("shy", 0) >= 55:
            mood.append("停顿、省略号")
        if e.get("anger", 0) >= 55:
            mood.append("短句、反问")
        if e.get("affection", 0) >= 70:
            mood.append("称呼亲近")
        tone = STAGE_STYLE.get(stage, STAGE_STYLE["傲娇·硬撑"]) + ("；" + "，".join(mood) if mood else "")
        sections = []
        if hits:
            segs = []
            for h in hits[:2]:
                emo = EMO_CN.get(h.get("emotion") or "", "")
                att = ATT_CN.get(h.get("attitude") or "", "")
                segs.append(f"「{h['term']}」={h.get('meaning', '')[:22]}（{emo}{'/' + att if att else ''}）")
            sections.append("读懂用户：" + "；".join(segs))
        sections.append("语气：" + tone)
        sections.append("说话：" + HUMAN_STYLE)
        say = [p for p in picks if p.get("cat") != "news"]
        topics = [p for p in picks if p.get("cat") == "news"]
        if say:
            sections.append("可用说法（借语气/梗，别照抄）：" + "；".join(p["text"] for p in say))
        if topics:
            sections.append("可聊的话题（自然带一句就行）：" + "；".join(p["text"] for p in topics))
        sections.append("节奏：" + RHYTHM)
        sections.append("禁忌：" + TABOO)
        head = "[这轮怎么说]"
        budget = int(self._c("inject_budget", 120))
        keep = (1 if hits else 0) + 1
        while len(sections) > keep and len("\n".join([head] + sections)) > budget:
            sections.pop()
        body = "\n".join([head] + sections)
        if len(body) > budget:
            body = body[: budget - 1] + "…"
        return body

    @filter.on_llm_request()
    async def inject(self, event: AstrMessageEvent, req):
        if not self._c("speech_enabled", True):
            return
        try:
            now = time.time()
            fb = self.state.get("feedback") or {}
            if now < float(fb.get("mutedUntil") or 0):
                return
            user_text = str(getattr(event, "message_str", "") or "")
            sig = self._signal(user_text)
            if sig:
                self._apply_feedback(sig)
            einfo = self._emotion_info()
            stage = einfo.get("stage") or "傲娇·硬撑"
            picks = []
            if not self._serious(user_text):
                ctx_text = user_text + " " + self._journey_city()
                picks = self._pick(ctx_text, stage, self._n_for_level(self._level()))
            hits = []
            if self._c("net_enabled", True) and not self._serious(user_text):
                hits = self._match_lexicon(user_text)
            self._pending = {"t": now, "picks": picks, "stage": stage, "hits": hits}
            block = self._render_block(stage, picks, einfo.get("emotions"), hits)
            sp = getattr(req, "system_prompt", "") or ""
            req.system_prompt = sp + "\n\n" + block + "\n"
            self.state.setdefault("counter", {})["injected"] = \
                int(self.state["counter"].get("injected", 0)) + 1
        except Exception:  # noqa: BLE001
            logger.warning("[speech] 注入失败", exc_info=True)

    # ---------------- 后处理 ----------------
    def _clean_text(self, text: str) -> str:
        if not text or len(text) < 6:
            return text
        protected = []

        def prot(m):
            protected.append(m.group(0))
            return "\u0000%d\u0000" % (len(protected) - 1)

        t = re.sub(r"```[\s\S]*?```", prot, text)
        t = re.sub(r"`[^`\n]+`", prot, t)
        t = re.sub(r"https?://\S+", prot, t)
        lines = []
        for line in t.split("\n"):
            if line.strip().startswith(("|", "/")) or re.search(
                    r"\d+\s*(?:km|kg|元|%|字|集|天|小时|分钟)", line):
                lines.append(line)
                continue
            orig = line
            new = line
            for pat, rep in AI_RULES:
                new = re.sub(pat, rep, new)
            if orig and abs(len(new) - len(orig)) / max(1, len(orig)) > 0.8:
                new = orig
            if new != orig:
                self.state.setdefault("counter", {})["postprocessEdited"] = \
                    int(self.state["counter"].get("postprocessEdited", 0)) + 1
            lines.append(new)
        out = "\n".join(lines)
        for i, p in enumerate(protected):
            out = out.replace("\u0000%d\u0000" % i, p)
        return out

    @filter.on_decorating_result()
    async def decorate(self, event: AstrMessageEvent):
        if not self._c("postprocess_enabled", True):
            return
        try:
            result = event.get_result()
            chain = getattr(result, "chain", None) or []
            changed = False
            for comp in chain:
                text = getattr(comp, "text", None)
                if isinstance(text, str) and text:
                    new = self._clean_text(text)
                    if new != text:
                        try:
                            comp.text = new
                            changed = True
                        except Exception:  # noqa: BLE001
                            pass
                    if self._pending and not self._pending.get("feat"):
                        self._pending["feat"] = self._reply_features(new)
            if changed:
                self._save()
        except Exception:  # noqa: BLE001
            logger.warning("[speech] 后处理失败", exc_info=True)

    # ---------------- 定时 ----------------
    async def _loop(self):
        await asyncio.sleep(8)
        while True:
            try:
                style = self.state.get("style") or {}
                if time.time() - int(style.get("lastRefresh") or 0) >= int(self._c("refresh_hours", 6)) * 3600:
                    await self.refresh()
                net = self._load_net()
                if self._c("net_enabled", True) and \
                        time.time() - int(net.get("lastFetch") or 0) >= int(self._c("net_refresh_hours", 6)) * 3600:
                    await self.refresh_lexicon()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("[speech] 定时刷新失败", exc_info=True)
            await asyncio.sleep(600)

    # ---------------- 命令 ----------------
    @filter.command("talk")
    async def cmd(self, event: AstrMessageEvent):
        arg = (getattr(event, "message_str", "") or "").strip()
        for p in ("/talk", "talk"):
            if arg.lower().startswith(p):
                arg = arg[len(p):].strip()
                break
        st = self.state
        stage = self._emotion_stage() or "傲娇·硬撑"

        if arg in ("刷新", "refresh"):
            yield event.plain_result("正在联网刷素材…")
            n = await self.refresh()
            stt = (st.get("style") or {}).get("lastStats") or {}
            by = stt.get("byCat") or {}
            tail = ""
            if stt:
                tail = (f"\n分类：情感 {by.get('emotion', 0)} · 梗 {by.get('meme', 0)} · 时事 {by.get('news', 0)}"
                        f"（过滤 {stt.get('dropped', 0)} 条，门槛 {self._min_score()} 分）")
            yield event.plain_result(f"刷到 {n} 条新素材，缓存共 {len(st.get('cache') or [])} 条。{tail}")
            return

        if arg in ("关", "off"):
            st.setdefault("feedback", {})["mutedUntil"] = int(time.time()) + 365 * 86400
            self._save()
            yield event.plain_result("言谈优化关了。")
            return

        if arg in ("开", "on"):
            st.setdefault("feedback", {})["mutedUntil"] = 0
            self._save()
            yield event.plain_result("言谈优化开了。")
            return

        if arg.startswith("静"):
            st.setdefault("feedback", {})["mutedUntil"] = int(time.time()) + 86400
            self._save()
            yield event.plain_result("静音一天。")
            return

        if arg in ("解释", "explain"):
            if not self._pending:
                yield event.plain_result("还没记录到最近一轮。")
                return
            picks = self._pending.get("picks") or []
            txt = "\n".join(
                f"· {p['text']}（{CAT_CN.get(p.get('cat'), p.get('tag', ''))}"
                + (f" · {p.get('score')}分" if p.get('score') else "") + "）"
                for p in picks) or "（这轮没用素材）"
            yield event.plain_result(f"最近一轮：{self._pending.get('stage')}\n用了：{txt}")
            return

        if arg.startswith("后处理"):
            sub = arg[3:].strip()
            if sub in ("关", "off"):
                st.setdefault("feedback", {})["postprocess"] = False
                yield event.plain_result("后处理关了。")
            elif sub in ("开", "on"):
                st.setdefault("feedback", {})["postprocess"] = True
                yield event.plain_result("后处理开了。")
            else:
                yield event.plain_result("用法：/talk 后处理 开|关")
            return

        if arg.startswith("档"):
            try:
                nv = _clamp(int(arg[1:].strip()), 0, 100)
            except Exception:  # noqa: BLE001
                yield event.plain_result("用法：/talk 档 30")
                return
            st.setdefault("feedback", {})["level"] = nv
            self._save()
            yield event.plain_result(f"网络语用量改成 {nv}（每轮最多 {self._n_for_level(nv)} 个）。")
            return

        if arg.startswith("表达") or arg.startswith("词库"):
            sub = arg[2:].strip()
            net = self._load_net()
            entries = net.get("entries") or {}
            if sub in ("刷新", "refresh"):
                yield event.plain_result("正在联网扒网络表达…")
                n = await self.refresh_lexicon()
                entries = self._load_net().get("entries") or {}
                yield event.plain_result(f"新增 {n} 条，网络表达库共 {len(entries)} 条。")
                return
            if sub.startswith("查"):
                w = sub[1:].strip()
                it = entries.get(w)
                if it:
                    yield event.plain_result(
                        f"「{w}」：{it.get('meaning')}\n情绪 {EMO_CN.get(it.get('emotion'), '')} · 态度 {ATT_CN.get(it.get('attitude'), '')}")
                else:
                    yield event.plain_result(f"词库里还没有「{w}」，先 /talk 表达 刷新。")
                return
            yield event.plain_result(
                f"网络表达库：{len(entries)} 条 · 最近抓取 {fmt_ts(net.get('lastFetch') or 0)}\n"
                "命令：/talk 表达 刷新 · /talk 表达 查 破防")
            return

        if arg.startswith("学习"):
            sub = arg[2:].strip()
            learn = st.setdefault("learn", {})
            if sub in ("重置", "reset"):
                learn["tagWeight"] = {k: 0.5 for k in ("light", "soft", "sarcasm", "selfmock", "neutral")}
                learn["samples"] = 0
                learn["lastLearn"] = 0
                self._save()
                yield event.plain_result("学习偏好已清空。")
                return
            tw = learn.get("tagWeight") or {}
            yield event.plain_result(
                f"学到的素材偏好：{', '.join(f'{k} {round(v, 2)}' for k, v in tw.items())}\n"
                f"样本数 {learn.get('samples', 0)}")
            return

        if arg in ("源", "sources"):
            style = st.get("style") or {}
            fails = style.get("failures") or {}
            errors = style.get("errors") or {}
            lines = []
            for k in SOURCES:
                line = f"{k}: 失败 {fails.get(k, 0)} 次"
                if k in errors:
                    line += f"（{errors[k]}）"
                lines.append(line)
            lines.append("内置词库: 常驻")
            yield event.plain_result("素材源状态：\n" + "\n".join(lines))
            return

        yield event.plain_result(
            f"言谈：{'开' if self._c('speech_enabled', True) else '关'} · 档位 {self._level()}（每轮 {self._n_for_level(self._level())} 个）\n"
            f"人格：{stage} · 缓存素材 {len(st.get('cache') or [])} 条\n"
            "命令：/talk 刷新 · 解释 · 关/开 · 静 1d · 后处理 开/关 · 档 30 · 学习 · 源")

    # ---------------- 页面 API ----------------
    def _lexicon_view(self) -> dict:
        net = self._load_net()
        entries = net.get("entries") or {}
        terms = sorted(entries.keys())[:20]
        return {"count": len(entries), "lastFetch": net.get("lastFetch", 0),
                "terms": [{"term": t, "meaning": (entries[t].get("meaning") or "")[:40],
                           "emotion": entries[t].get("emotion", ""),
                           "attitude": entries[t].get("attitude", "")} for t in terms]}

    def _view(self) -> dict:
        st = self.state
        learn = st.get("learn") or {}
        return {
            "enabled": bool(self._c("speech_enabled", True)),
            "level": self._level(),
            "perTurn": self._n_for_level(self._level()),
            "stage": self._emotion_stage() or "傲娇·硬撑",
            "cacheCount": len(st.get("cache") or []),
            "lastRefresh": (st.get("style") or {}).get("lastRefresh", 0),
            "sources": (st.get("style") or {}).get("failures") or {},
            "tagWeight": learn.get("tagWeight") or {},
            "samples": learn.get("samples", 0),
            "postprocess": bool(self._c("postprocess_enabled", True)),
            "cache": (st.get("cache") or [])[-30:][::-1],
            "lexicon": self._lexicon_view(),
            "minScore": self._min_score(),
            "lastStats": (st.get("style") or {}).get("lastStats") or {},
        }

    async def page_state(self):
        return json_response({"ok": True, "speech": self._view()})

    async def page_refresh(self):
        n = await self.refresh()
        return json_response({"ok": True, "added": n, "speech": self._view()})
