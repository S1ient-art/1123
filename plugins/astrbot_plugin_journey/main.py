# -*- coding: utf-8 -*-
"""AstrBot 插件：环游世界（journey）

她带着预算走遍中国所有市县（34 省、340+ 市、3100+ 县级单位）。
每天按时间在城里做事：吃当地美食、逛景点、买特产、打零工赚路费。

命令：
  /journey            现在的行程、钱包、背包
  /journey 日记        最近几条旅行日记
  /journey 前进        手动推进一天（测试用）
  /journey 重置        回出发城市重新开始
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import time
import urllib.parse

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

    logger = logging.getLogger("journey")

try:
    import aiohttp

    _HAS_AIOHTTP = True
except Exception:  # noqa: BLE001
    aiohttp = None
    _HAS_AIOHTTP = False


PLUGIN_NAME = "journey"

DEFAULTS = {
    "home_city": "无锡",
    "budget": 8000,
    "daily_cost": 30,
    "min_stay_days": 1,
    "max_stay_days": 3,
    "inject_enabled": True,
    "hub_url": "http://127.0.0.1:7799",
    "write_hub": True,
    "check_interval_sec": 1800,
    "time_scale": 24,
    "weather_enabled": True,
    "hunger_enabled": True,
    "photo_prefetch": True,
    "prefecture_rate": 50,
    "fun_rate": 60,
    "online_rate": 60,
    "hotspot_enabled": True,
    "furniture_enabled": True,
    "pet_enabled": True,
    "pet_adopt_rate": 5,
    "phone_enabled": True,
    "max_pack": 12,
}

SLOTS = ["早上", "中午", "下午", "晚上"]
WEATHER = ["晴", "多云", "小雨", "阴", "有点风"]

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
DIVISIONS_PATH = os.path.join(DATA_DIR, "china_divisions.json")

# 省级特色（全国 34 个省级行政区）
PROVINCE_FEATURES = {
    "北京市": {"foods": ["烤鸭", "炸酱面", "卤煮", "豆汁"], "sights": ["故宫", "长城", "颐和园", "天坛"], "goods": ["兔儿爷", "景泰蓝"], "jobs": ["胡同小店帮忙", "景区检票"]},
    "天津市": {"foods": ["煎饼馃子", "狗不理包子", "耳朵眼炸糕"], "sights": ["五大道", "意式风情区", "天津之眼"], "goods": ["泥人张", "十八街麻花"], "jobs": ["茶馆跑堂", "早点摊帮忙"]},
    "河北省": {"foods": ["驴肉火烧", "沧州火锅鸡", "缸炉烧饼"], "sights": ["承德避暑山庄", "山海关", "白洋淀"], "goods": ["衡水内画", "白洋淀苇编"], "jobs": ["农家乐帮工", "景区讲解"]},
    "山西省": {"foods": ["刀削面", "平遥牛肉", "过油肉"], "sights": ["平遥古城", "云冈石窟", "壶口瀑布"], "goods": ["老陈醋", "平遥推光漆器"], "jobs": ["醋坊帮忙", "古城民宿整理"]},
    "内蒙古自治区": {"foods": ["手把肉", "奶茶", "烤羊排"], "sights": ["呼伦贝尔草原", "响沙湾", "成吉思汗陵"], "goods": ["羊绒围巾", "奶豆腐"], "jobs": ["牧家乐帮忙", "草原向导"]},
    "辽宁省": {"foods": ["锅包肉", "鸡架", "焖子"], "sights": ["沈阳故宫", "老虎滩", "鸭绿江断桥"], "goods": ["岫岩玉", "海产干货"], "jobs": ["烧烤店帮忙", "海边摊看摊"]},
    "吉林省": {"foods": ["延吉冷面", "锅包肉", "打糕"], "sights": ["长白山", "净月潭", "伪满皇宫"], "goods": ["人参", "松子"], "jobs": ["滑雪场整理", "冷面店帮忙"]},
    "黑龙江省": {"foods": ["锅包肉", "红肠", "大列巴"], "sights": ["中央大街", "冰雪大世界", "索菲亚教堂"], "goods": ["红肠", "桦树皮画"], "jobs": ["冰雕场打杂", "列巴房帮忙"]},
    "上海市": {"foods": ["小笼包", "生煎", "葱油饼"], "sights": ["外滩", "豫园", "武康路"], "goods": ["雪花膏", "梨膏糖"], "jobs": ["咖啡店兼职", "弄堂小店看店"]},
    "江苏省": {"foods": ["小笼包", "鸭血粉丝汤", "阳澄湖大闸蟹"], "sights": ["拙政园", "中山陵", "瘦西湖"], "goods": ["苏绣", "紫砂壶"], "jobs": ["茶馆端茶", "园林检票"]},
    "浙江省": {"foods": ["片儿川", "小笼包", "宁波汤圆"], "sights": ["西湖", "乌镇", "普陀山"], "goods": ["龙井茶", "丝绸"], "jobs": ["民宿打扫", "茶园帮忙"]},
    "安徽省": {"foods": ["臭鳜鱼", "毛豆腐", "牛肉汤"], "sights": ["黄山", "宏村", "九华山"], "goods": ["徽墨", "宣纸"], "jobs": ["客栈帮工", "景区摆摊"]},
    "福建省": {"foods": ["沙茶面", "佛跳墙", "土笋冻"], "sights": ["鼓浪屿", "武夷山", "土楼"], "goods": ["漆线雕", "铁观音"], "jobs": ["民宿打扫", "茶叶店帮忙"]},
    "江西省": {"foods": ["瓦罐汤", "炒粉", "三杯鸡"], "sights": ["庐山", "滕王阁", "婺源"], "goods": ["景德镇瓷器", "夏布"], "jobs": ["陶艺坊帮忙", "民宿整理"]},
    "山东省": {"foods": ["煎饼卷大葱", "把子肉", "鲅鱼水饺"], "sights": ["泰山", "趵突泉", "栈桥"], "goods": ["潍坊风筝", "阿胶"], "jobs": ["海鲜市场称重", "景区摊贩"]},
    "河南省": {"foods": ["胡辣汤", "烩面", "灌汤包"], "sights": ["少林寺", "龙门石窟", "清明上河园"], "goods": ["钧瓷", "道口烧鸡"], "jobs": ["早餐店帮忙", "景区讲解"]},
    "湖北省": {"foods": ["热干面", "豆皮", "鸭脖"], "sights": ["黄鹤楼", "三峡", "东湖"], "goods": ["汉绣", "热干面礼盒"], "jobs": ["早餐店帮工", "江边摊看摊"]},
    "湖南省": {"foods": ["臭豆腐", "剁椒鱼头", "糖油粑粑"], "sights": ["张家界", "岳麓山", "凤凰古城"], "goods": ["湘绣", "剁椒酱"], "jobs": ["夜市帮摊", "民宿整理"]},
    "广东省": {"foods": ["肠粉", "烧鹅", "早茶点心"], "sights": ["广州塔", "开平碉楼", "丹霞山"], "goods": ["广绣", "凉茶"], "jobs": ["茶楼推车", "夜市帮忙"]},
    "广西壮族自治区": {"foods": ["螺蛳粉", "桂林米粉", "啤酒鱼"], "sights": ["漓江", "阳朔", "德天瀑布"], "goods": ["壮锦", "罗汉果"], "jobs": ["竹筏帮工", "米粉店帮忙"]},
    "海南省": {"foods": ["海南粉", "椰子鸡", "清补凉"], "sights": ["天涯海角", "亚龙湾", "骑楼老街"], "goods": ["椰雕", "胡椒"], "jobs": ["海边摊看摊", "民宿打扫"]},
    "重庆市": {"foods": ["小面", "酸辣粉", "火锅"], "sights": ["洪崖洞", "长江索道", "磁器口"], "goods": ["火锅底料", "陈麻花"], "jobs": ["火锅店帮忙", "街边摊看摊"]},
    "四川省": {"foods": ["担担面", "冒菜", "蛋烘糕"], "sights": ["九寨沟", "都江堰", "宽窄巷子"], "goods": ["蜀绣", "竹叶青"], "jobs": ["茶馆跑堂", "小吃摊帮忙"]},
    "贵州省": {"foods": ["酸汤鱼", "肠旺面", "丝娃娃"], "sights": ["黄果树瀑布", "千户苗寨", "荔波小七孔"], "goods": ["苗银", "蜡染"], "jobs": ["苗寨客栈帮忙", "酸汤店帮忙"]},
    "云南省": {"foods": ["米线", "乳扇", "酸辣鱼"], "sights": ["洱海", "玉龙雪山", "丽江古城"], "goods": ["扎染布", "普洱茶饼"], "jobs": ["客栈帮工", "摆摊卖手作"]},
    "西藏自治区": {"foods": ["酥油茶", "藏面", "牦牛肉"], "sights": ["布达拉宫", "纳木错", "八廓街"], "goods": ["藏银", "转经筒"], "jobs": ["甜茶馆帮忙", "客栈整理"]},
    "陕西省": {"foods": ["肉夹馍", "泡馍", "甑糕"], "sights": ["兵马俑", "城墙", "华山"], "goods": ["皮影", "石榴"], "jobs": ["书院门摆摊", "景区讲解"]},
    "甘肃省": {"foods": ["牛肉面", "酿皮子", "杏皮水"], "sights": ["莫高窟", "鸣沙山", "嘉峪关"], "goods": ["敦煌壁画复制品", "百合干"], "jobs": ["骆驼队牵缰", "夜市帮忙"]},
    "青海省": {"foods": ["青海酸奶", "手抓羊肉", "酿皮"], "sights": ["青海湖", "茶卡盐湖", "塔尔寺"], "goods": ["藏毯", "牦牛肉干"], "jobs": ["环湖民宿帮忙", "盐湖景区指引"]},
    "宁夏回族自治区": {"foods": ["羊肉臊子面", "手抓羊肉", "八宝茶"], "sights": ["沙坡头", "西夏王陵", "镇北堡影城"], "goods": ["枸杞", "滩羊皮"] , "jobs": ["枸杞园帮忙", "景区摊贩"]},
    "新疆维吾尔自治区": {"foods": ["烤包子", "手抓饭", "大盘鸡"], "sights": ["喀什老城", "天山天池", "赛里木湖"], "goods": ["英吉沙小刀", "葡萄干"], "jobs": ["巴扎看摊", "果园帮忙"]},
    "香港特别行政区": {"foods": ["港式早茶", "云吞面", "菠萝包"], "sights": ["维多利亚港", "太平山", "旺角"], "goods": ["蛋卷", "药油"], "jobs": ["茶餐厅帮忙", "小店看店"]},
    "澳门特别行政区": {"foods": ["葡挞", "猪扒包", "水蟹粥"], "sights": ["大三巴", "妈阁庙", "路环"], "goods": ["手信饼干", "杏仁饼"], "jobs": ["手信店看店", "茶餐厅帮忙"]},
    "台湾省": {"foods": ["牛肉面", "卤肉饭", "珍珠奶茶"], "sights": ["日月潭", "故宫博物院", "夜市"], "goods": ["凤梨酥", "茶叶"], "jobs": ["夜市摆摊", "民宿整理"]},
}
WEATHER_CODES = {
    0: "晴", 1: "晴间多云", 2: "多云", 3: "阴", 45: "有雾", 48: "雾凇",
    51: "毛毛雨", 53: "毛毛雨", 55: "毛毛雨", 56: "冻毛毛雨", 57: "冻毛毛雨",
    61: "小雨", 63: "中雨", 65: "大雨", 66: "冻雨", 67: "冻雨",
    71: "小雪", 73: "中雪", 75: "大雪", 77: "雪粒",
    80: "阵雨", 81: "强阵雨", 82: "暴雨", 85: "阵雪", 86: "强阵雪",
    95: "雷阵雨", 96: "雷阵雨伴冰雹", 99: "雷阵雨伴冰雹",
}
GEO_CACHE = os.path.join(DATA_DIR, "geo_cache.json")
WX_CACHE = os.path.join(DATA_DIR, "weather_cache.json")

FURNITURE = [
    {"name": "小台灯", "price": 120, "mood": 2},
    {"name": "懒人沙发", "price": 380, "mood": 5},
    {"name": "书架", "price": 260, "mood": 4},
    {"name": "绿植", "price": 70, "mood": 2},
    {"name": "地毯", "price": 180, "mood": 3},
    {"name": "挂画", "price": 90, "mood": 2},
    {"name": "小冰箱", "price": 620, "mood": 5},
    {"name": "香薰", "price": 50, "mood": 2},
    {"name": "暖光吊灯", "price": 210, "mood": 3},
    {"name": "猫窝", "price": 150, "mood": 4},
]

PET_GOODS = [
    {"name": "猫粮", "price": 58, "for": "food", "pet": "cat"},
    {"name": "小鱼干", "price": 26, "for": "food", "pet": "cat"},
    {"name": "狗粮", "price": 52, "for": "food", "pet": "dog"},
    {"name": "小米", "price": 18, "for": "food", "pet": "bird"},
    {"name": "宠物窝", "price": 99, "for": "pack", "pet": "any"},
    {"name": "牵引绳", "price": 45, "for": "pack", "pet": "dog"},
    {"name": "逗猫棒", "price": 25, "for": "pack", "pet": "cat"},
]

ONLINE_GOODS = [
    {"name": "旅行枕", "price": 45}, {"name": "充电宝", "price": 129},
    {"name": "折叠伞", "price": 39}, {"name": "保温杯", "price": 89},
    {"name": "胶卷相机", "price": 320}, {"name": "零食大礼包", "price": 69},
    {"name": "地图册", "price": 35}, {"name": "明信片套装", "price": 28},
    {"name": "降噪耳机", "price": 260}, {"name": "速干外套", "price": 180},
    {"name": "登山鞋", "price": 240}, {"name": "手账本", "price": 32},
]

ENTERTAIN = {
    "outdoor": [
        {"name": "爬山", "cost": (0, 20), "text": "爬了趟山，出了一身汗"},
        {"name": "骑行", "cost": (0, 30), "text": "骑了会儿车，风挺大"},
        {"name": "钓鱼", "cost": (0, 40), "text": "在河边钓了半天鱼，一条没钓到"},
        {"name": "划船", "cost": (20, 60), "text": "租了条船划了半圈"},
        {"name": "露营", "cost": (30, 100), "text": "找了个营地露营，夜里看了会儿星星"},
        {"name": "放风筝", "cost": (0, 20), "text": "在广场放了会儿风筝"},
        {"name": "看日落", "cost": (0, 0), "text": "找了块高处看日落，天红得很慢"},
    ],
    "indoor": [
        {"name": "电影院", "cost": (35, 60), "text": "看了场电影，出来天已经黑了"},
        {"name": "剧本杀", "cost": (50, 90), "text": "玩了一局剧本杀，没猜出凶手"},
        {"name": "密室逃脱", "cost": (60, 100), "text": "密室逃脱，差点没出来"},
        {"name": "桌游店", "cost": (30, 50), "text": "在桌游店坐了一下午"},
        {"name": "电玩城", "cost": (30, 60), "text": "在电玩城打通了一关，手心冒汗"},
        {"name": "网吧", "cost": (15, 30), "text": "在网吧待了两小时，旁边的人一直在喊"},
    ],
    "art": [
        {"name": "看展", "cost": (20, 60), "text": "看了一个展，在门口坐了一会儿"},
        {"name": "话剧", "cost": (60, 150), "text": "看了场话剧，散场时还在想台词"},
        {"name": "音乐会", "cost": (50, 200), "text": "听了场小型音乐会"},
        {"name": "书店", "cost": (0, 40), "text": "在书店翻了一下午书"},
    ],
    "leisure": [
        {"name": "咖啡馆", "cost": (25, 50), "text": "在咖啡馆坐了一下午，看街上的人"},
        {"name": "茶馆", "cost": (15, 40), "text": "在茶馆坐了一下午，听人聊天"},
        {"name": "按摩", "cost": (60, 120), "text": "去按了个摩，肩松了不少"},
        {"name": "泡脚", "cost": (30, 60), "text": "泡了个脚，睡得特别沉"},
        {"name": "江边散步", "cost": (0, 0), "text": "沿着江边走了很久"},
    ],
    "sport": [
        {"name": "游泳", "cost": (20, 50), "text": "游了会儿泳，胳膊有点酸"},
        {"name": "健身房", "cost": (30, 60), "text": "去健身房练了一小时"},
        {"name": "羽毛球", "cost": (20, 40), "text": "打了会儿羽毛球，出了一身汗"},
        {"name": "滑雪", "cost": (100, 200), "text": "去滑雪，摔了两跤"},
        {"name": "滑冰", "cost": (40, 80), "text": "在冰场滑了一下午，屁股摔疼了"},
    ],
    "night": [
        {"name": "夜市", "cost": (20, 60), "text": "逛了夜市，吃了好几样小吃"},
        {"name": "酒吧", "cost": (50, 120), "text": "在酒吧坐到很晚"},
        {"name": "看夜景", "cost": (0, 0), "text": "看了会儿夜景"},
        {"name": "KTV", "cost": (50, 100), "text": "去唱了两小时歌，嗓子有点哑"},
    ],
}

FUN_POOL = [
    {"name": "夜市", "cost": (20, 60), "text": "逛夜市，吃了一路小吃"},
    {"name": "电影院", "cost": (30, 60), "text": "看了场电影，出来天已经黑了"},
    {"name": "游戏厅", "cost": (20, 50), "text": "在游戏厅打了两把，输得挺开心"},
    {"name": "小酒馆", "cost": (40, 120), "text": "坐在小酒馆里听人唱了一晚上"},
    {"name": "茶馆", "cost": (20, 50), "text": "在茶馆坐了一下午，听人聊天"},
    {"name": "公园", "cost": (0, 10), "text": "在公园里喂了会儿鸽子"},
    {"name": "KTV", "cost": (50, 120), "text": "去唱了两小时歌，嗓子有点哑"},
    {"name": "剧本杀", "cost": (60, 150), "text": "玩了一局剧本杀，没猜出凶手"},
    {"name": "温泉", "cost": (80, 200), "text": "泡了个温泉，出来浑身松快"},
    {"name": "看日落", "cost": (0, 0), "text": "找了个高处看日落，坐到天黑"},
]
PROVINCE_FUN = {
    "北京市": ["听相声", "逛胡同"],
    "天津市": ["听快板", "逛古文化街"],
    "河北省": ["听河北梆子", "逛庙会"],
    "山西省": ["听晋剧", "逛古城墙根"],
    "内蒙古自治区": ["看那达慕", "在草原上骑了马"],
    "辽宁省": ["看二人转", "逛夜市"],
    "吉林省": ["看朝鲜族歌舞", "逛早市"],
    "黑龙江省": ["看冰灯", "听东北大鼓"],
    "上海市": ["逛武康路", "看了一场展"],
    "江苏省": ["听评弹", "逛园林"],
    "浙江省": ["逛西湖边", "听越剧"],
    "安徽省": ["听黄梅戏", "逛老街"],
    "福建省": ["看木偶戏", "泡茶听海风"],
    "江西省": ["看瓷都老窑", "逛老街"],
    "山东省": ["听吕剧", "逛啤酒节"],
    "河南省": ["听豫剧", "看杂技"],
    "湖北省": ["听楚剧", "逛江滩"],
    "湖南省": ["听花鼓戏", "夜游湘江"],
    "广东省": ["听粤剧", "逛花市"],
    "广西壮族自治区": ["听刘三姐", "逛夜市"],
    "海南省": ["赶海", "在椰林里发呆"],
    "重庆市": ["看川剧变脸", "坐轻轨看夜景"],
    "四川省": ["看川剧变脸", "茶馆听评书"],
    "贵州省": ["看苗族歌舞", "逛苗寨"],
    "云南省": ["逛花市", "看民族歌舞"],
    "西藏自治区": ["跟着转经", "看辩经"],
    "陕西省": ["听秦腔", "逛城墙根"],
    "甘肃省": ["听花儿", "逛夜市"],
    "青海省": ["看盐湖", "听藏族民歌"],
    "宁夏回族自治区": ["听花儿", "逛夜市"],
    "新疆维吾尔自治区": ["听木卡姆", "逛巴扎"],
    "香港特别行政区": ["看粤剧", "逛庙街"],
    "澳门特别行政区": ["逛老街", "看水舞间"],
    "台湾省": ["逛夜市", "泡茶"],
}

MODERN_FOODS = [
    {"name": "奶茶", "cost": (12, 25), "text": "点了杯奶茶，三分糖去冰"},
    {"name": "咖啡", "cost": (18, 35), "text": "在咖啡店买了杯拿铁，提神"},
    {"name": "外卖", "cost": (20, 45), "text": "点了份外卖，在住处吃"},
    {"name": "便利店饭团", "cost": (10, 25), "text": "在便利店随便买了个饭团"},
    {"name": "烧烤", "cost": (30, 80), "text": "在路边摊吃了顿烧烤"},
    {"name": "麻辣烫", "cost": (15, 40), "text": "吃了碗麻辣烫"},
    {"name": "炸鸡汉堡", "cost": (20, 45), "text": "点了汉堡炸鸡，配了杯可乐"},
    {"name": "煎饼果子", "cost": (8, 16), "text": "在路边买了个煎饼果子当早饭"},
    {"name": "关东煮", "cost": (12, 30), "text": "在便利店买了关东煮，热乎的"},
]
DAILY_ACTS = [
    {"name": "点外卖", "cost": (15, 40), "text": "点了份外卖，等骑手等了二十分钟"},
    {"name": "取快递", "cost": (0, 20), "text": "去驿站取了个快递，拆开发现买小了"},
    {"name": "共享单车", "cost": (2, 5), "text": "扫了辆共享单车，骑了两公里"},
    {"name": "网约车", "cost": (15, 50), "text": "打了个车，司机一路都在放老歌"},
    {"name": "充电宝", "cost": (3, 9), "text": "手机快没电了，租了个充电宝"},
    {"name": "便利店", "cost": (8, 25), "text": "去便利店买了瓶水和关东煮"},
    {"name": "远程办公", "cost": (0, 0), "text": "在咖啡馆开了个线上会议，网络有点卡"},
    {"name": "刷手机", "cost": (0, 0), "text": "躺床上刷手机，刷到忘记时间"},
]

ONLINE_FUN = [
    {"name": "刷短视频", "cost": (0, 5), "text": "窝在住处刷短视频，一刷刷到半夜"},
    {"name": "看直播", "cost": (0, 20), "text": "看了一场直播，主播在教做菜"},
    {"name": "追剧", "cost": (0, 15), "text": "追了两集剧，看到要紧处睡着了"},
    {"name": "云游戏", "cost": (20, 60), "text": "在线打了两把游戏，网有点卡"},
    {"name": "逛论坛", "cost": (0, 0), "text": "在论坛里跟人吵了一架，又觉得好笑"},
    {"name": "视频通话", "cost": (0, 10), "text": "跟老朋友视频聊了半小时，笑得腮帮子疼"},
]
GAME_POOL = [
    {"name": "手游", "cost": (0, 30), "text": "躺在被窝里打手游，输输赢赢"},
    {"name": "联机游戏", "cost": (0, 40), "text": "跟网上认识的队友打了一晚上"},
    {"name": "街机", "cost": (20, 60), "text": "在街机厅打通了一关，手心冒汗"},
    {"name": "桌游", "cost": (30, 80), "text": "在桌游店跟陌生人拼桌，玩到店打烊"},
    {"name": "主机游戏", "cost": (30, 70), "text": "在电玩店试了会儿新游戏"},
]
SOCIAL_POOL = [
    {"name": "青旅聊天", "cost": (0, 20), "text": "在青旅大堂跟人聊到很晚，交换了各自的路线"},
    {"name": "旅伴", "cost": (0, 40), "text": "跟路上认识的旅伴一起走了半天"},
    {"name": "当地朋友", "cost": (0, 80), "text": "被本地人带去吃了顿家常菜"},
    {"name": "集市搭子", "cost": (0, 50), "text": "在集市上跟摊主聊成了朋友"},
    {"name": "拼桌游戏", "cost": (0, 30), "text": "在青旅跟人拼桌玩了一晚上牌"},
]
HOTSPOTS = {
    "festival": ["{city}今天有庙会", "{city}在办丰收节", "{city}晚上有烟火", "{city}有场露天戏"],
    "hype": ["{city}的{spot}最近很火", "{city}的网红墙排起长队", "{city}的早市上了本地热搜"],
    "warning": ["{city}暴雨预警", "{city}景区人流爆满", "{city}青旅坐地起价", "{city}部分路段封路"],
    "news": ["{city}的老街要改造了", "{city}新开了一个小展览", "{city}有人拍到了江豚"],
}
HOTSPOT_OPINIONS = {
    "festival": ["热闹是真热闹，就是人太多", "一年一次，挤一挤也值"],
    "hype": ["排队一时爽，出来累成狗", "拍到了，发出去不少人点赞"],
    "warning": ["算了，不去凑这个热闹", "改了计划，在附近转转"],
    "news": ["有点舍不得，老地方都要变了", "去看了，比想象中小，但挺有意思"],
}

PET_BREEDS = [
    {"kind": "cat", "breed": "橘猫", "food": "小鱼干",
     "lines": ["趴在窗台上晒太阳", "在行李箱上打呼噜", "追着一只飞蛾上蹿下跳"]},
    {"kind": "cat", "breed": "狸花猫", "food": "小鱼干",
     "lines": ["蹲在门口等开饭", "把爪子搭在我脚上", "在青旅大堂巡了一圈"]},
    {"kind": "dog", "breed": "柯基", "food": "狗粮",
     "lines": ["短腿跑起来一颠一颠", "在集市上被人摸头", "看见吃的就坐得笔直"]},
    {"kind": "dog", "breed": "土狗", "food": "狗粮",
     "lines": ["一路跟着走，赶不走", "在村口跟别的狗吵了一架", "下雨天缩在屋檐下"]},
    {"kind": "bird", "breed": "虎皮鹦鹉", "food": "小米",
     "lines": ["站在肩膀上不肯下来", "学着说了半句话", "把旅馆的窗帘啄了个洞"]},
]

LODGING = {
    "hostel": {"names": ["青年旅舍", "青旅床位", "小旅店"], "cost": (40, 80),
               "notes": ["六人间，隔壁床在打呼", "公共浴室要排队", "老板娘给了张手绘地图", "同屋的人聊了会儿路上的事"]},
    "guesthouse": {"names": ["民宿", "家庭旅馆", "老宅客栈"], "cost": (120, 260),
                   "notes": ["窗外能看到山", "院子里有只猫", "房东留了一壶热水", "早餐是现做的粥"]},
    "hotel": {"names": ["快捷酒店", "商务酒店"], "cost": (150, 300),
              "notes": ["房间干净，就是隔音一般", "楼下有便利店", "床垫偏软", "看了眼窗外的高楼，有点想家"]},
    "nice": {"names": ["湖景房", "老宅改造的客栈", "带小院的房间"], "cost": (300, 600),
             "notes": ["推开窗就是水", "浴缸很大，泡了很久", "早餐有现磨的咖啡", "夜里很安静，睡得很好"]},
    "camp": {"names": ["帐篷", "露营点", "车里的睡袋"], "cost": (0, 30),
             "notes": ["夜里风有点大", "抬头能看到星星", "被蚊子咬了几个包", "地面有点硬，翻来覆去才睡着"]},
    "home": {"names": ["家里"], "cost": (0, 0),
             "notes": ["回到自己的地方，睡得踏实", "自己的床，怎么躺都舒服", "熟悉的味道，睡得很沉"]},
}
GOAL_TEMPLATES = {
    "short": [
        {"kind": "eat_local", "text": "今天吃一顿当地特色", "need": 1},
        {"kind": "nature", "text": "今天去个自然景观", "need": 1},
        {"kind": "culture", "text": "今天逛个古迹", "need": 1},
        {"kind": "social", "text": "今天跟人聊几句", "need": 1},
        {"kind": "photo", "text": "今天拍张照片", "need": 1},
        {"kind": "fun", "text": "今天找点乐子", "need": 1},
    ],
    "medium": [
        {"kind": "new_cities", "text": "再去 3 个新地方", "need": 3},
        {"kind": "nice_stay", "text": "住一次湖景房", "need": 1},
        {"kind": "buy_vehicle", "text": "买一辆自己的车", "need": 1},
        {"kind": "save_money", "text": "攒到 12000", "need": 12000},
        {"kind": "nature3", "text": "去 3 个自然景观", "need": 3},
        {"kind": "culture3", "text": "逛 3 个古迹", "need": 3},
    ],
    "long": [
        {"kind": "provinces_10", "text": "走遍 10 个省", "need": 10},
        {"kind": "visited_30", "text": "去过 30 个地方", "need": 30},
        {"kind": "save_30000", "text": "存款到 30000", "need": 30000},
        {"kind": "nice_3", "text": "住 3 次好房间", "need": 3},
        {"kind": "photo_50", "text": "拍 50 张照片", "need": 50},
    ],
}
GOAL_LEVEL_CN = {"short": "短期", "medium": "中期", "long": "长期"}
GOAL_REWARD = {"short": 10, "medium": 30, "long": 100}

VEHICLES = {
    "oil": {"label": "油车", "price": (40000, 150000), "max_km": 5000,
            "fuel_cost": (55, 90),
            "brands": [("大众", ["朗逸", "速腾", "帕萨特"], 1.0), ("丰田", ["卡罗拉", "凯美瑞", "RAV4"], 1.1),
                       ("本田", ["思域", "雅阁", "CR-V"], 1.05), ("吉利", ["星越L", "博越", "星瑞"], 0.95),
                       ("长安", ["CS75", "逸动", "UNI-K"], 0.9), ("日产", ["轩逸", "天籁", "奇骏"], 1.0),
                       ("哈弗", ["H6", "大狗", "猛龙"], 0.9)],
            "notes": ["高速上堵了半小时", "在服务区加了一箱油", "找车位绕了三圈",
                      "后备箱塞得满满的，挺好"]},
    "ev": {"label": "电动车", "price": (35000, 120000), "max_km": 800,
           "fuel_cost": (18, 40),
           "brands": [("比亚迪", ["海豹", "汉", "元PLUS"], 1.0), ("特斯拉", ["Model 3", "Model Y"], 1.4),
                      ("蔚来", ["ES6", "ET5"], 1.3), ("小鹏", ["P7", "G6"], 1.2),
                      ("理想", ["L7", "L8"], 1.35), ("五菱", ["宏光MINI", "缤果"], 0.6),
                      ("埃安", ["AION Y", "AION S"], 0.9)],
           "notes": ["在快充桩上等了四十分钟", "电量掉得比想象中快", "高速上不敢开太快",
                     "找了个充电站，顺便吃了碗面"]},
    "ebike": {"label": "电动自行车", "price": (2000, 6000), "max_km": 200,
              "fuel_cost": (2, 8),
              "brands": [("雅迪", ["冠能", "DE3"], 1.0), ("爱玛", ["晴天", "A130"], 0.95),
                         ("台铃", ["豹子", "超能"], 0.95), ("九号", ["F90", "N70C"], 1.2),
                         ("小牛", ["UQI", "NQI"], 1.3)],
              "notes": ["风吹得眼睛有点干", "半路没电，蹬了一段", "在路边小店借了个插座",
                        "被一辆公交别了一下，吓了一跳"]},
    "moto": {"label": "摩托", "price": (8000, 30000), "max_km": 900,
             "fuel_cost": (25, 50),
             "brands": [("豪爵", ["DR300", "USR125"], 1.0), ("春风", ["250SR", "450SR"], 1.2),
                        ("隆鑫", ["无极300"], 0.9), ("本田", ["CB400", "PCX160"], 1.3),
                        ("雅马哈", ["飞致", "NMAX"], 1.25)],
             "notes": ["戴着头盔还是被风吹得耳朵疼", "在加油站拧了瓶水", "山路上压弯压得很爽",
                       "下了一场雨，浑身湿透"]},
}
VEHICLE_COLORS = ["白色", "黑色", "银色", "灰色", "红色", "蓝色", "青色"]
PLATE_PROV = ["京", "津", "冀", "晋", "蒙", "辽", "吉", "黑", "沪", "苏", "浙", "皖", "闽", "赣",
              "鲁", "豫", "鄂", "湘", "粤", "桂", "琼", "渝", "川", "贵", "云", "藏", "陕", "甘",
              "青", "宁", "新"]


def _make_plate() -> str:
    import string as _s

    letter = random.choice(_s.ascii_uppercase)
    num = "".join(random.choice("0123456789") for _ in range(5))
    return f"{random.choice(PLATE_PROV)}{letter}·{num}"

ROADS = {
    "national": [
        "G101 京哈线", "G102 京沪线", "G103 京塘线", "G104 京岚线", "G105 京澳线",
        "G106 京广线", "G107 京深线", "G108 京昆线", "G109 京拉线", "G110 京银线",
        "G111 京漠线", "G201 鹤大线", "G202 黑大线", "G203 明沈线", "G204 烟沪线",
        "G205 山深线", "G206 烟汕线", "G207 锡海线", "G208 二淅线", "G209 呼北线",
        "G210 满防线", "G211 银榕线", "G212 兰渝线", "G213 策磨线", "G214 西澜线",
        "G301 绥满线", "G302 珲乌线", "G303 集阿线", "G304 丹霍线", "G305 庄西线",
        "G307 岐银线", "G308 青石线", "G309 青兰线", "G310 连共线", "G312 沪霍线",
        "G314 乌红线", "G315 西吐线", "G316 长同线", "G317 成那线", "G318 沪聂线",
        "G319 厦成线", "G320 沪瑞线", "G321 广成线", "G322 瑞友线", "G323 瑞清线",
        "G324 福昆线", "G325 广南线", "G326 秀河线", "G327 连固线", "G328 启老线",
        "G329 舟鲁线", "G330 洞合线", "G331 丹阿线", "G332 萝额线", "G333 三莫线",
        "G334 龙东线", "G335 承塔线", "G336 津神线", "G337 黄榆线", "G338 海天线",
        "G339 滨榆线", "G340 东子线", "G341 胶海线", "G342 日凤线", "G343 大卢线",
        "G344 东灵线", "G345 启那线", "G346 上安线", "G347 南德线", "G348 武大线",
        "G349 察萨线", "G350 利炉线", "G351 台小线", "G352 张巧线", "G353 宁福线",
        "G354 南兴线", "G355 福巴线", "G356 湄西线", "G357 东泸线", "G358 石水线",
        "G359 佛富线",
    ],
    "highway": [
        "G1 京哈高速", "G2 京沪高速", "G3 京台高速", "G4 京港澳高速", "G5 京昆高速",
        "G6 京藏高速", "G7 京新高速", "G10 绥满高速", "G11 鹤大高速", "G12 珲乌高速",
        "G15 沈海高速", "G16 丹锡高速", "G18 荣乌高速", "G20 青银高速", "G22 青兰高速",
        "G25 长深高速", "G30 连霍高速", "G35 济广高速", "G36 宁洛高速", "G40 沪陕高速",
        "G42 沪蓉高速", "G45 大广高速", "G50 沪渝高速", "G55 二广高速", "G56 杭瑞高速",
        "G60 沪昆高速", "G65 包茂高速", "G69 银百高速", "G70 福银高速", "G72 泉南高速",
        "G75 兰海高速", "G76 厦蓉高速", "G78 汕昆高速", "G80 广昆高速", "G85 渝昆高速",
        "G90 环线高速", "G92 杭州湾环线", "G94 珠三角环线", "G95 首都环线", "G98 海南环线",
    ],
    "provincial": [f"S{i}" for i in range(101, 400, 11)],
    "county": [f"X{i}" for i in range(101, 300, 9)],
}

ROAD_TRAVEL = {
    "rural": {"modes": ["乡道上的摩托", "三轮车", "徒步走乡道"], "cost": (0, 30),
              "notes": ["乡道两边是刚收割的田", "路坑坑洼洼，颠得厉害", "经过晒谷场，一条狗追了两步",
                        "路边有人在烧秸秆，烟很大"]},
    "provincial": {"modes": ["省道上的大巴", "搭了辆货车", "网约车拼车"], "cost": (20, 80),
                   "notes": ["省道边的杨树一排排往后退", "司机把收音机开得很大声", "在服务区停了二十分钟",
                             "下高速后被路政拦下来查了个证"]},
    "national": {"modes": ["国道上的长途客车", "国道边搭车", "骑行国道"], "cost": (30, 150),
                 "notes": ["国道上全是货车，一辆接一辆", "路边有卖西瓜的棚子", "骑了一下午，腿都不是自己的",
                           "经过一个收费站，窗外天已经擦黑"]},
}
NATURE = {
    "北京市": ["香山", "十渡峡", "灵山"],
    "上海市": ["崇明东滩", "佘山"],
    "天津市": ["盘山", "七里海湿地"],
    "重庆市": ["武隆喀斯特", "金佛山", "小三峡"],
    "河北省": ["野三坡", "白石山", "北戴河"],
    "山西省": ["五台山", "壶口瀑布", "太行山大峡谷"],
    "内蒙古自治区": ["呼伦贝尔草原", "响沙湾", "阿尔山森林"],
    "辽宁省": ["千山", "大连海滨", "红海滩"],
    "吉林省": ["长白山天池", "净月潭"],
    "黑龙江省": ["镜泊湖", "五大连池", "大兴安岭"],
    "江苏省": ["太湖", "瘦西湖", "天目湖"],
    "浙江省": ["西湖", "千岛湖", "雁荡山", "莫干山"],
    "安徽省": ["黄山", "九华山", "天柱山"],
    "福建省": ["武夷山", "鼓浪屿", "泰宁大金湖"],
    "江西省": ["庐山", "三清山", "鄱阳湖"],
    "山东省": ["泰山", "崂山", "趵突泉"],
    "河南省": ["云台山", "老君山", "太行大峡谷"],
    "湖北省": ["神农架", "三峡", "东湖"],
    "湖南省": ["张家界", "洞庭湖", "衡山"],
    "广东省": ["丹霞山", "巽寮湾", "鼎湖山"],
    "广西壮族自治区": ["漓江", "涠洲岛", "德天瀑布"],
    "海南省": ["亚龙湾", "五指山", "天涯海角"],
    "四川省": ["九寨沟", "峨眉山", "稻城亚丁", "四姑娘山"],
    "贵州省": ["黄果树瀑布", "荔波小七孔", "梵净山"],
    "云南省": ["洱海", "玉龙雪山", "泸沽湖", "西双版纳雨林"],
    "西藏自治区": ["纳木错", "珠峰大本营", "雅鲁藏布大峡谷"],
    "陕西省": ["华山", "太白山", "壶口瀑布"],
    "甘肃省": ["敦煌鸣沙山", "张掖丹霞", "崆峒山"],
    "青海省": ["青海湖", "茶卡盐湖", "可可西里"],
    "宁夏回族自治区": ["沙坡头", "贺兰山"],
    "新疆维吾尔自治区": ["天山天池", "喀纳斯", "那拉提草原", "塔克拉玛干沙漠"],
    "香港特别行政区": ["太平山", "南丫岛"],
    "澳门特别行政区": ["路环岛"],
    "台湾省": ["阿里山", "日月潭", "太鲁阁"],
}
CULTURE = {
    "北京市": [("故宫", "明清两朝的皇宫"), ("天坛", "明清皇帝祭天的地方"), ("八达岭长城", "明代修的边墙")],
    "上海市": [("豫园", "明代私家园林"), ("外滩", "近代的银行一条街")],
    "天津市": [("五大道", "近代的小洋楼群"), ("独乐寺", "辽代木构")],
    "重庆市": [("磁器口", "明清的老码头"), ("白帝城", "三国蜀汉旧地"), ("大足石刻", "唐宋摩崖造像")],
    "河北省": [("承德避暑山庄", "清朝的行宫"), ("山海关", "明长城东端"), ("隆兴寺", "隋代古刹")],
    "山西省": [("平遥古城", "明清县城原样"), ("云冈石窟", "北魏皇家石窟"), ("晋祠", "北宋祠堂")],
    "内蒙古自治区": [("成吉思汗陵", "蒙古人的祖陵"), ("大召寺", "明代藏传寺庙")],
    "辽宁省": [("沈阳故宫", "清入关前的皇宫"), ("北陵", "清太宗陵"), ("辽阳白塔", "辽代砖塔")],
    "吉林省": [("伪满皇宫", "近代傀儡政权的宫殿"), ("高句丽遗迹", "高句丽王城")],
    "黑龙江省": [("圣索菲亚教堂", "近代的东正教堂"), ("金上京遗址", "金代早期的都城")],
    "江苏省": [("明孝陵", "明代开国皇帝陵"), ("苏州园林", "明清的私家园林"), ("瘦西湖", "清代的湖上园林")],
    "浙江省": [("雷峰塔", "吴越国始建"), ("乌镇", "明清水乡"), ("河姆渡遗址", "七千年前的新石器村落")],
    "安徽省": [("宏村", "明清徽派村落"), ("西递", "明清商宅群"), ("寿县古城", "宋代城墙")],
    "福建省": [("鼓浪屿", "近代的万国建筑"), ("福建土楼", "明清客家土楼"), ("泉州开元寺", "唐代古刹")],
    "江西省": [("滕王阁", "唐代名楼"), ("景德镇古窑", "宋代瓷窑"), ("婺源古村", "明清徽派村落")],
    "山东省": [("曲阜三孔", "孔子的故里"), ("岱庙", "汉代祭泰山的神庙"), ("蓬莱阁", "宋代海防楼阁")],
    "河南省": [("龙门石窟", "北魏到唐的皇家石窟"), ("少林寺", "北魏禅宗祖庭"), ("开封府", "北宋京城官署")],
    "湖北省": [("黄鹤楼", "三国始建的名楼"), ("武当山古建筑群", "明代的皇家道观"), ("荆州古城", "三国古城墙")],
    "湖南省": [("岳麓书院", "宋代四大书院之一"), ("岳阳楼", "三国始建"), ("凤凰古城", "明清苗疆边城")],
    "广东省": [("陈家祠", "清代宗祠"), ("开平碉楼", "近代侨乡碉楼"), ("南海神庙", "隋代海神庙")],
    "广西壮族自治区": [("靖江王城", "明代藩王府"), ("灵渠", "秦代开凿的运河"), ("程阳八寨", "侗族村寨")],
    "海南省": [("五公祠", "宋代贬官祠堂"), ("骑楼老街", "近代南洋风格街道")],
    "四川省": [("武侯祠", "三国蜀汉君臣祠堂"), ("杜甫草堂", "唐代诗人旧居"), ("三星堆", "商周古蜀遗址")],
    "贵州省": [("镇远古城", "明清河运码头"), ("青岩古镇", "明代屯堡"), ("增冲鼓楼", "清代侗寨鼓楼")],
    "云南省": [("大理古城", "南诏国旧都"), ("丽江古城", "纳西人的古城"), ("建水文庙", "元代的孔庙")],
    "西藏自治区": [("布达拉宫", "吐蕃王朝的宫殿"), ("大昭寺", "唐代的藏传寺庙"), ("扎什伦布寺", "明代班禅驻锡地")],
    "陕西省": [("兵马俑", "秦始皇的陪葬坑"), ("大雁塔", "唐代佛塔"), ("西安城墙", "明代城墙")],
    "甘肃省": [("莫高窟", "十六国到元的石窟"), ("嘉峪关", "明代关隘"), ("麦积山石窟", "后秦始凿")],
    "青海省": [("塔尔寺", "明代黄教寺庙"), ("日月山", "唐代文成公主往事")],
    "宁夏回族自治区": [("西夏王陵", "西夏帝王陵"), ("镇北堡", "明清土堡")],
    "新疆维吾尔自治区": [("交河故城", "汉唐的交河城"), ("喀什老城", "宋元的西域民居"), ("克孜尔石窟", "龟兹石窟")],
    "香港特别行政区": [("黄大仙祠", "近代的道观"), ("大埔墟", "近代的墟市")],
    "澳门特别行政区": [("大三巴牌坊", "明代的教堂残壁"), ("妈阁庙", "明代的妈祖庙")],
    "台湾省": [("赤崁楼", "明郑时期的官署"), ("台北故宫", "近代的文物馆")],
}
CULTURE_NOTES = ["在门前站了很久", "摸了把石狮子", "里面很静", "香火很旺",
                 "碑上的字快看不清了", "檐角的风铃响了一下午", "游客不多，慢慢逛"]

NATURE_NOTES = ["山风带着凉意", "水很清，能看到底", "人不多，安静", "拍了张照片",
                "走了很久，腿有点酸", "云很低，像要下雨", "坐在岸边发了会儿呆"]

NEARBY_SIGHTS = [
    "{n}水库", "{n}边上的山", "{n}古镇", "{n}湿地", "{n}观景台",
    "{n}的稻田", "{n}河滩", "{n}老街", "{n}后山", "{n}的早市",
    "{n}附近的小湖", "{n}上的石桥", "{n}的竹林",
]
SEASON_NAMES = {"春": "春天", "夏": "夏天", "秋": "秋天", "冬": "冬天"}
SEASON_LINES = {
    "春": ["路边的花开了", "风里有股青草味"],
    "夏": ["热得只想找树荫", "蝉叫得震耳朵"],
    "秋": ["树叶一片片往下掉", "早晚已经有点凉了"],
    "冬": ["哈气是白的", "手插在兜里不肯拿出来"],
}

TRAVEL = {
    "short": {"modes": ["大巴", "绿皮火车", "拼车", "长途汽车"],
              "cost": (20, 80),
              "notes": ["窗外的田一直退到山脚下", "车上有小孩在数电线杆", "中途在加油站停了十分钟",
                        "邻座的人一路在剥橘子", "上山的路绕得有点晕"]},
    "long": {"modes": ["高铁", "火车"],
             "cost": (120, 420),
             "notes": ["窗外的风景整片整片地往后退", "车厢里有人在吃泡面", "对面的人睡着了，头一点一点的",
                       "过了好几个隧道，耳朵嗡嗡的", "广播里报的站名一个比一个陌生"]},
    "flight": {"modes": ["飞机"],
               "cost": (400, 1200),
               "notes": ["起飞时耳朵堵了一下", "云层上面阳光亮得睁不开眼", "落地时腿有点麻",
                         "在候机厅看飞机起降看了半小时", "靠窗的位置，下面是成片的田和河"]},
}
PROVINCE_ECONOMY = {
    "北京市": 1.55, "上海市": 1.55, "天津市": 1.25, "重庆市": 1.10,
    "浙江省": 1.30, "江苏省": 1.25, "广东省": 1.30, "福建省": 1.15,
    "山东省": 1.00, "湖北省": 0.95, "湖南省": 0.95, "河南省": 0.90,
    "四川省": 0.95, "安徽省": 0.90, "河北省": 0.90, "陕西省": 0.90,
    "辽宁省": 0.90, "吉林省": 0.85, "黑龙江省": 0.85, "山西省": 0.85,
    "江西省": 0.85, "云南省": 0.80, "贵州省": 0.80, "广西壮族自治区": 0.80,
    "海南省": 1.00, "内蒙古自治区": 0.85, "宁夏回族自治区": 0.80,
    "甘肃省": 0.75, "青海省": 0.75, "新疆维吾尔自治区": 0.80,
    "西藏自治区": 0.85, "香港特别行政区": 1.80, "澳门特别行政区": 1.60, "台湾省": 1.20,
}
ECONOMY_LABEL = [(1.25, "偏贵"), (1.05, "正常偏上"), (0.9, "正常"), (0.0, "便宜")]

PROVINCE_CAPITAL = {
    "北京市": "北京", "天津市": "天津", "河北省": "石家庄", "山西省": "太原",
    "内蒙古自治区": "呼和浩特", "辽宁省": "沈阳", "吉林省": "长春", "黑龙江省": "哈尔滨",
    "上海市": "上海", "江苏省": "南京", "浙江省": "杭州", "安徽省": "合肥",
    "福建省": "福州", "江西省": "南昌", "山东省": "济南", "河南省": "郑州",
    "湖北省": "武汉", "湖南省": "长沙", "广东省": "广州", "广西壮族自治区": "南宁",
    "海南省": "海口", "重庆市": "重庆", "四川省": "成都", "贵州省": "贵阳",
    "云南省": "昆明", "西藏自治区": "拉萨", "陕西省": "西安", "甘肃省": "兰州",
    "青海省": "西宁", "宁夏回族自治区": "银川", "新疆维吾尔自治区": "乌鲁木齐",
    "香港特别行政区": "香港", "澳门特别行政区": "澳门", "台湾省": "台北",
}

GENERIC_FEATURES = {"foods": ["当地小吃", "家常面食", "夜市烧烤"], "sights": ["老城区", "河边步道", "当地市场"],
                    "goods": ["明信片", "冰箱贴"], "jobs": ["小店看店", "街边摊帮忙"]}

# 手工覆盖：知名城市的市级特色（键为市名或县级市名）
CITY_FEATURES = {
    "无锡市": {"foods": ["小笼包", "酱排骨", "阳澄湖大闸蟹"], "sights": ["鼋头渚", "南长街", "惠山古镇"], "goods": ["宜兴紫砂", "惠山泥人"], "jobs": ["茶馆端茶", "酱排骨店帮忙"]},
    "大理": {"foods": ["乳扇", "酸辣鱼", "喜洲粑粑"], "sights": ["洱海", "大理古城", "崇圣寺三塔"], "goods": ["扎染布", "普洱茶饼"], "jobs": ["客栈帮工", "摆摊卖手作"]},
    "丽江市": {"foods": ["腊排骨", "鸡豆凉粉"], "sights": ["束河古镇", "玉龙雪山"], "goods": ["银饰", "手织披肩"], "jobs": ["青旅前台"]},
    "成都市": {"foods": ["担担面", "冒菜", "蛋烘糕"], "sights": ["人民公园", "宽窄巷子"], "goods": ["蜀绣", "茶叶"], "jobs": ["茶馆跑堂"]},
    "重庆市": {"foods": ["小面", "酸辣粉"], "sights": ["洪崖洞", "长江索道"], "goods": ["火锅底料", "陈麻花"], "jobs": ["街边摊帮忙"]},
    "西安市": {"foods": ["泡馍", "肉夹馍", "甑糕"], "sights": ["城墙", "大雁塔"], "goods": ["皮影", "石榴"], "jobs": ["书院门摆摊"]},
    "青岛市": {"foods": ["蛤蜊", "袋装啤酒"], "sights": ["栈桥", "八大关"], "goods": ["海螺壳", "啤酒杯"], "jobs": ["海鲜市场称重"]},
    "厦门市": {"foods": ["沙茶面", "土笋冻"], "sights": ["鼓浪屿", "环岛路"], "goods": ["漆线雕", "馅饼"], "jobs": ["民宿打扫"]},
    "杭州市": {"foods": ["片儿川", "龙井虾仁"], "sights": ["西湖", "灵隐寺"], "goods": ["龙井茶", "丝绸"], "jobs": ["茶馆端茶"]},
    "苏州市": {"foods": ["糖粥", "松鼠桂鱼"], "sights": ["拙政园", "平江路"], "goods": ["苏绣", "檀香扇"], "jobs": ["园林检票"]},
    "南京市": {"foods": ["鸭血粉丝汤", "盐水鸭"], "sights": ["明城墙", "梧桐大道"], "goods": ["雨花石", "云锦"], "jobs": ["书店理货"]},
    "长沙市": {"foods": ["臭豆腐", "糖油粑粑"], "sights": ["橘子洲", "岳麓山"], "goods": ["湘绣", "茶颜杯"], "jobs": ["夜市帮摊"]},
    "武汉市": {"foods": ["热干面", "豆皮"], "sights": ["长江大桥", "东湖"], "goods": ["汉绣", "热干面礼盒"], "jobs": ["早餐店帮工"]},
    "广州市": {"foods": ["肠粉", "艇仔粥"], "sights": ["骑楼老街", "沙面"], "goods": ["广绣", "凉茶"], "jobs": ["茶楼推车"]},
    "桂林市": {"foods": ["米粉", "啤酒鱼"], "sights": ["漓江", "象鼻山"], "goods": ["竹编", "桂花糕"], "jobs": ["竹筏帮工"]},
    "哈尔滨市": {"foods": ["锅包肉", "冻梨"], "sights": ["中央大街", "索菲亚教堂"], "goods": ["套娃", "红肠"], "jobs": ["冰雪大世界售票"]},
    "敦煌市": {"foods": ["驴肉黄面", "杏皮水"], "sights": ["鸣沙山", "莫高窟"], "goods": ["敦煌壁画复制品", "葡萄干"], "jobs": ["骆驼队牵缰"]},
    "拉萨市": {"foods": ["酥油茶", "藏面"], "sights": ["布达拉宫", "八廓街"], "goods": ["藏银", "转经筒"], "jobs": ["甜茶馆帮忙"]},
    "厦门": {"foods": ["沙茶面", "土笋冻"], "sights": ["鼓浪屿", "环岛路"], "goods": ["漆线雕", "馅饼"], "jobs": ["民宿打扫"]},
}

_DIVISIONS = None
_COUNTIES = None


def _load_divisions():
    global _DIVISIONS, _COUNTIES
    if _COUNTIES is not None:
        return
    try:
        with open(DIVISIONS_PATH, encoding="utf-8") as f:
            _DIVISIONS = json.load(f)
    except Exception:  # noqa: BLE001
        _DIVISIONS = {}
    # 排除各类产业园区/开发区，旅行目的地只留正经行政区
    skip = ("园区", "开发区", "高新区", "工业区", "保税区", "管理区", "示范区", "合作区")
    counties = []
    for prov, cities in _DIVISIONS.items():
        for city, names in cities.items():
            for name in names:
                if any(w in name for w in skip):
                    continue
                counties.append((prov, city, name))
    _COUNTIES = counties


class Journey(Star):
    def __init__(self, context: Context, config: dict = None):
        super().__init__(context)
        self.config = config or {}
        _load_divisions()
        self._state = self._load()
        self._task = None
        try:
            self._task = asyncio.get_event_loop().create_task(self._loop())
        except Exception:  # noqa: BLE001
            logger.warning("[journey] 定时任务没起来")
        for route, handler, method, desc in (
            (f"/{PLUGIN_NAME}/status", self.page_status, ["GET"], "Journey status"),
            (f"/{PLUGIN_NAME}/advance", self.page_advance, ["POST"], "Advance a day"),
            (f"/{PLUGIN_NAME}/reset", self.page_reset, ["POST"], "Reset journey"),
        ):
            try:
                context.register_web_api(route, handler, method, desc)
            except Exception:  # noqa: BLE001
                logger.warning("[journey] 可视化接口注册失败（AstrBot 版本过低？）", exc_info=True)

    # ---------------- 配置与存储 ----------------
    def _c(self, key, default=None):
        v = self.config.get(key)
        if v is None:
            # 新配置按组嵌套（trip / rhythm / dialog），兼容旧的扁平配置
            for grp in ("trip", "rhythm", "dialog", "life", "online", "pet", "phone"):
                sub = self.config.get(grp)
                if isinstance(sub, dict) and sub.get(key) is not None:
                    v = sub[key]
                    break
        return v if v is not None else DEFAULTS.get(key, default)

    def _dir(self) -> str:
        """存档放插件目录外面（data/journey_save），卸载重装插件不会丢。"""
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)  # 非标准布局时退到上一级
        d = os.path.join(data_root, "journey_save")
        try:
            os.makedirs(d, exist_ok=True)
            # 老版本把存档放在插件里，启动时搬一次
            legacy = os.path.join(here, "data", "journey.json")
            target = os.path.join(d, "journey.json")
            if not os.path.exists(target) and os.path.exists(legacy):
                import shutil

                shutil.copy2(legacy, target)
            return d
        except Exception:  # noqa: BLE001
            os.makedirs(DATA_DIR, exist_ok=True)
            return DATA_DIR

    def _path(self) -> str:
        return os.path.join(self._dir(), "journey.json")

    def _load(self) -> dict:
        for cand in (self._path(), self._path() + ".bak1.json"):
            try:
                with open(cand, encoding="utf-8") as f:
                    st = json.load(f)
                    if st.get("city"):
                        if cand != self._path():
                            logger.warning("[journey] 主存档损坏，已从备份恢复")
                        return st
            except Exception:  # noqa: BLE001
                continue
        return self._fresh()

    def _fresh(self, home: str = "") -> dict:
        home = str(home or self._c("home_city") or "无锡")
        prov = city = county = ""
        for p, c, n in (_COUNTIES or []):
            if home in (n, c, c.replace("市", ""), n.replace("市", "")):
                prov, city, county = p, c, n
                break
        return {
            "city": county or home,
            "province": prov,
            "city_name": city,
            "day_index": 1,
            "stay_days": 1,
            "arrived_at": int(time.time()),
            "started_at": int(time.time()),
            "budget": float(self._c("budget")),
            "visited": [home],
            "pack": [],
            "food": [],
            "hunger": 80,
            "mood": 60,
            "day_no": 0,
            "orders": [],
            "furniture": [],
            "pet": None,
            "vehicle": None,
            "home": home,
            "goals": [],
            "counters": {},
            "provinces_seen": [],
            "phone": {"battery": 85, "signal": 4, "photos": [], "posts": []},
            "diary": [],
            "today": [],
            "last_advance": self._today(),
            "last_note": "",
        }

    def _save(self):
        p = self._path()
        try:
            tmp = p + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self._state, f, ensure_ascii=False, indent=1)
            if os.path.exists(p):
                try:
                    import shutil as _sh

                    _sh.copyfile(p, p + ".bak1.json")
                except Exception:  # noqa: BLE001
                    pass
            os.replace(tmp, p)
        except Exception:  # noqa: BLE001
            logger.warning("[journey] 存档失败", exc_info=True)

    @staticmethod
    def _today() -> str:
        return time.strftime("%Y-%m-%d")

    def _features(self, province: str, city: str, county: str) -> dict:
        for key in (county, city, city.replace("市", "")):
            f = CITY_FEATURES.get(key)
            if f:
                return {**GENERIC_FEATURES, **f}
        f = PROVINCE_FEATURES.get(province)
        if f:
            return {**GENERIC_FEATURES, **f}
        return dict(GENERIC_FEATURES)

    def _city(self) -> dict:
        st = self._state
        name = st.get("city") or "路上"
        prov = st.get("province") or ""
        city = st.get("city_name") or ""
        feat = self._features(prov, city, name)
        return {"name": name, "province": prov, "city": city, **feat}

    # ---------------- 经济水平 ----------------
    @staticmethod
    def _is_hot(c: tuple) -> bool:
        """直辖市和省会：消费高，但也值得去。"""
        prov, city_name = c[0], c[1]
        if prov in ("北京市", "上海市", "天津市", "重庆市",
                    "香港特别行政区", "澳门特别行政区"):
            return True
        cap = PROVINCE_CAPITAL.get(prov, "")
        return bool(cap) and city_name == cap

    # ---------------- 拍照发送 ----------------
    async def _send_today_photo(self, acts: list):
        if not self._c("photo_auto_send", True):
            return
        umo = str(self._state.get("last_umo") or "")
        if not umo:
            return
        today_key = str(self._state.get("day_no") or "")
        if self._state.get("photo_sent_day") == today_key:
            return
        act = next((a for a in acts if a.get("kind") == "photo" and a.get("photo_path")), None)
        if not act:
            return
        path = act.get("photo_path")
        if not path or not os.path.exists(path):
            return
        try:
            from astrbot.api.message_components import Image, MessageChain
            try:
                comp = Image.fromFileSystem(path)
            except Exception:  # noqa: BLE001
                comp = Image(path)
            try:
                chain = MessageChain([comp])
            except Exception:  # noqa: BLE001
                chain = MessageChain().image(comp)
            await self.context.send_message(umo, chain)
            self._state["photo_sent_day"] = today_key
            self._save()
        except Exception:  # noqa: BLE001
            logger.warning("[journey] 自动发照片失败", exc_info=True)

    # ---------------- 目标 ----------------
    def _goals_summary(self) -> str:
        goals = self._state.get("goals") or []
        parts = [f"{GOAL_LEVEL_CN.get(g.get('level'), '')} {g.get('text')} {g.get('progress', 0)}/{g.get('need', 1)}"
                 for g in goals[:4]]
        return ("她的目标：" + "；".join(parts)) if parts else ""


    def _new_goal(self, level: str):
        st = self._state
        used = {g.get("kind") for g in (st.get("goals") or []) + (st.get("goals_done") or [])}
        pool = [t for t in GOAL_TEMPLATES.get(level, []) if t["kind"] not in used]
        if not pool:
            pool = list(GOAL_TEMPLATES.get(level, []))
        if not pool:
            return None
        t = random.choice(pool)
        c = st.get("counters") or {}
        v = st.get("visited") or []
        base = {
            "new_cities": len(v), "nature3": c.get("nature", 0),
            "culture3": c.get("culture", 0), "nice_stay": c.get("nice", 0),
            "nice_3": c.get("nice", 0), "photo_50": c.get("photo", 0),
        }.get(t["kind"], 0)
        return {"level": level, "kind": t["kind"], "text": t["text"],
                "need": t["need"], "base": base, "progress": 0,
                "created": int(st.get("day_no", 0))}

    def _check_goals(self, acts: list):
        st = self._state
        c = st.setdefault("counters", {})
        for a in acts or []:
            k = a.get("kind")
            if k in ("nature", "culture", "fun", "photo", "social"):
                c[k] = c.get(k, 0) + 1
            if k == "lodging" and (st.get("stay") or {}).get("kind") == "nice":
                c["nice"] = c.get("nice", 0) + 1
        goals = st.setdefault("goals", [])
        if not goals:
            for lv in ("short", "medium", "long"):
                g = self._new_goal(lv)
                if g:
                    goals.append(g)
        kinds_today = {a.get("kind") for a in (acts or [])}
        short_map = {"eat_local": "food", "nature": "nature", "culture": "culture",
                     "social": "social", "photo": "photo", "fun": "fun"}
        done = []
        for g in goals:
            kind = g.get("kind")
            need = int(g.get("need") or 1)
            base = int(g.get("base") or 0)
            if kind in short_map:
                progress = 1 if short_map[kind] in kinds_today else int(g.get("progress") or 0)
            elif kind == "new_cities":
                progress = len(st.get("visited") or []) - base
            elif kind == "nature3":
                progress = c.get("nature", 0) - base
            elif kind == "culture3":
                progress = c.get("culture", 0) - base
            elif kind == "nice_stay":
                progress = c.get("nice", 0) - base
            elif kind == "nice_3":
                progress = c.get("nice", 0) - base
            elif kind == "buy_vehicle":
                progress = 1 if st.get("vehicle") else 0
            elif kind == "save_money":
                progress = int(float(st.get("budget", 0)))
            elif kind == "save_30000":
                progress = int(float(st.get("budget", 0)))
            elif kind == "provinces_10":
                progress = len(st.get("provinces_seen") or [])
            elif kind == "visited_30":
                progress = len(st.get("visited") or [])
            elif kind == "photo_50":
                progress = c.get("photo", 0)
            else:
                progress = int(g.get("progress") or 0)
            g["progress"] = min(progress, need)
            if progress >= need:
                done.append(g)
        for g in done:
            if g in goals:
                goals.remove(g)
            st.setdefault("goals_done", []).append({**g, "finished": st.get("day_no")})
            st["mood"] = min(100, int(st.get("mood", 60)) + GOAL_REWARD.get(g["level"], 10))
            ng = self._new_goal(g["level"])
            if ng:
                goals.append(ng)
        # 短目标当天没完成就换一个，别卡住
        for g in list(goals):
            if g.get("level") == "short" and g not in done and (g.get("progress") or 0) < 1:
                goals.remove(g)
                ng = self._new_goal("short")
                if ng:
                    goals.append(ng)
        return done

    @staticmethod
    def _is_district(c: tuple) -> bool:
        """地级市的市辖区（区）——比县更热闹、消费更高。"""
        return (c[2] or "").endswith("区")

    def _pick_city(self, pool: list):
        """三成挑省会/直辖市；地级市市区按 prefecture_rate（默认五成）加权，其余随机。"""
        if not pool:
            return None
        hot = [c for c in pool if self._is_hot(c)]
        if hot and random.random() < 0.3:
            return random.choice(hot)
        urban = [c for c in pool if not self._is_hot(c) and self._is_district(c)]
        rate = max(0.0, min(1.0, float(self._c("prefecture_rate", 50)) / 100.0))
        if urban and random.random() < rate:
            return random.choice(urban)
        return random.choice(pool)

    def _economy(self, city: dict) -> float:
        prov = city.get("province") or ""
        base = float(PROVINCE_ECONOMY.get(prov, 1.0))
        cap = PROVINCE_CAPITAL.get(prov, "")
        name = city.get("name") or ""
        cname = city.get("city") or ""
        if cap and (name == cap or cname == cap):
            base += 0.15
        elif name.endswith(("县", "旗")):
            base -= 0.05
        return round(max(0.5, min(2.0, base)), 2)

    @staticmethod
    def _economy_label(pf: float) -> str:
        for threshold, label in ECONOMY_LABEL:
            if pf >= threshold:
                return label
        return "便宜"

    # ---------------- 收消息（记最近聊天） ----------------
    PHOTO_WORDS = ("发张照片", "发个照片", "拍张照", "拍个照", "看看照片", "来张照片",
                   "发照片", "给我看看", "拍给我看")

    def _emotion_stage(self) -> str:
        import time as _t
        now = _t.time()
        cached = getattr(self, "_emo_cache", None)
        if cached and now - cached[1] < 60:
            return cached[0]
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        stage = ""
        try:
            with open(os.path.join(data_root, "emotion", "state.json"), encoding="utf-8") as f:
                d = json.load(f)
            stage = str((d.get("persona") or {}).get("stage") or "")
        except Exception:  # noqa: BLE001
            stage = ""
        self._emo_cache = (stage, now)
        return stage

    def _photo_thought(self, place: str = "") -> str:
        city = self._city()
        season = self._season()
        wf = self._state.get("weather") or {}
        weather = str(wf.get("text") or "")
        stage = self._emotion_stage()
        where = place or random.choice(city.get("sights") or [city["name"]])
        base = [
            f"{where}，{season}天{('，' + weather) if weather else ''}。风不大，就多站了一会儿。",
            f"路过{where}拍的。这种时候不太想说话，光看着就挺好。",
            f"{where}的{season}天都这样，安静得让人舍不得走。",
        ]
        if stage == "傲娇·硬撑":
            base = [f"才不是特意拍给你看的，刚好路过{where}。", f"拍都拍了……{where}，你看一眼也行。"]
        elif stage == "软下来":
            base = [f"想你了，给你看看{where}。{season}天这儿挺好看的。", f"{where}这会儿光线正好，想让你也看看。"]
        elif stage == "炸毛":
            base = [f"{where}。就这样。", "拍了，自己看。"]
        elif stage == "别扭":
            base = [f"{where}，还行吧，就是风有点大。", f"顺手拍的{where}，不怎么样。"]
        return random.choice(base)

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_message(self, event):
        try:
            umo = getattr(event, "unified_msg_origin", "") or ""
            if umo:
                self._state["last_umo"] = umo
        except Exception:  # noqa: BLE001
            pass
        text = str(getattr(event, "message_str", "") or "")
        # "发张照片看看" 这类请求：现扒一张 + 配一句感悟
        if text and any(w in text for w in self.PHOTO_WORDS):
            now = int(time.time())
            if now - int(self._state.get("last_photo_ask") or 0) < 20:
                return
            self._state["last_photo_ask"] = now
            self._save()
            city = self._city()
            made = []
            for a in (self._state.get("today") or []):
                p = a.get("photo_path")
                if a.get("kind") == "photo" and p and os.path.exists(p):
                    made.append(a)
            place = made[0].get("name") if made else ""
            path = made[0].get("photo_path") if made else ""
            if not path:
                # 先从库里的长期图找（秒回）
                hit = self._lib_find(city=city["name"], level="long")
                if not hit:
                    for a in (self._state.get("today") or []):
                        if a.get("kind") in ("sight", "nature", "culture"):
                            hit = self._lib_find(hint=a.get("name") or "", city=city["name"])
                            if hit:
                                break
                if not hit:
                    hit = self._lib_find(hint=city["name"], city=city["name"])
                if hit:
                    path = hit.get("path")
                    place = place or hit.get("name") or ""
                else:
                    path, title, _site = await self._fetch_image(f"{city['name']} 风景")
                    if path:
                        self._lib_store(path, title or "", _site or "", city["name"],
                                        place or city["name"], "short", f"{city['name']} 风景")
            if not path:
                yield event.plain_result("这会儿网不太好，没找到合适的照片。")
                return
            if not made:
                ph = self._state.setdefault("phone", {})
                ph["photos"] = (ph.get("photos") or [])[-20:] + [
                    {"city": city["name"], "name": place or "你找她要的",
                     "day": int(self._state.get("day_no", 0)), "source": "ask"}]
                c = self._state.setdefault("counters", {})
                c["photo"] = c.get("photo", 0) + 1
                self._save()
            yield event.image_result(path)
            yield event.plain_result(self._photo_thought(place))

    # ---------------- 情感联动 ----------------
    def _emotion_behaviour(self) -> dict:
        """读情感插件写的 behaviour.json；60 秒缓存，读不到返回空。"""
        import time as _t
        now = _t.time()
        cached = getattr(self, "_bh_cache", None)
        if cached and now - cached[1] < 60:
            return cached[0]
        here = os.path.dirname(os.path.abspath(__file__))
        data_root = os.path.dirname(os.path.dirname(here))
        if os.path.basename(data_root) != "data":
            data_root = os.path.dirname(here)
        p = os.path.join(data_root, "emotion", "behaviour.json")
        data = {}
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f) or {}
        except Exception:  # noqa: BLE001
            data = {}
        self._bh_cache = (data, now)
        return data

    def _weight_for(self, kind: str, tw: dict, weather_kind: str = "") -> float:
        """把情感、天气、季节、预算、心情、饱食合在一起决定今天干什么。"""
        st = self._state
        try:
            w = max(0.01, float(tw.get(kind, 1.0)))
        except Exception:  # noqa: BLE001
            w = 1.0
        budget = float(st.get("budget", 0))
        mood = int(st.get("mood", 60))
        hunger = int(st.get("hunger", 60))
        weather = weather_kind or (st.get("weather") or {}).get("kind") or ""
        rainy = weather in ("rain", "drizzle", "shower", "thunder", "snow", "fog", "storm")
        season = self._season()
        # 天气
        if rainy:
            if kind in ("nature", "sight"):
                w *= 0.45
            elif kind == "fun":
                w *= 1.3
        # 季节
        if season == "冬" and kind in ("nature", "sight"):
            w *= 0.7
        if season == "夏" and kind == "nature":
            w *= 1.2
        # 钱少：多打工、少花钱
        if budget < 800:
            if kind == "work":
                w *= 3.0
            elif kind in ("sight", "nature", "culture"):
                w *= 0.4
            elif kind == "shop":
                w *= 0.5
        # 心情差：找乐子/看风景/走走
        if mood < 40:
            if kind in ("fun", "nature", "culture"):
                w *= 1.6
            elif kind == "work":
                w *= 1.3
        # 饿了先吃饭
        if hunger < 30:
            if kind == "food":
                w *= 3.0
        return max(0.01, w)

    # ---------------- 季节与近处 ----------------
    @staticmethod
    def _season() -> str:
        m = int(time.strftime("%m"))
        if m in (3, 4, 5):
            return "春"
        if m in (6, 7, 8):
            return "夏"
        if m in (9, 10, 11):
            return "秋"
        return "冬"

    def _nearby(self, city: dict) -> list[str]:
        name = city.get("name") or ""
        return [random.choice(NEARBY_SIGHTS).format(n=name) for _ in range(3)]

    # ---------------- 路上 -----------------
    def _travel(self, frm: dict, to: dict):
        """换城时的路上见闻。返回 (活动, 票价)。"""
        same_prov = frm.get("province") == to.get("province")
        budget = float(self._state.get("budget", 0))

        # 有车的话，优先自己开
        v = self._state.get("vehicle")
        if v and v.get("key") in VEHICLES:
            spec0 = VEHICLES[v["key"]]
            km = random.randint(60, 350) if same_prov else random.randint(300, 1200)
            if km <= int(spec0.get("max_km", 0)):
                cost = int(km / 100 * random.randint(*spec0["fuel_cost"]))
                cost = min(cost, int(budget))
                v["odo"] = int(v.get("odo", 0)) + km
                v["fuel"] = max(0, int(v.get("fuel", 100)) - int(km / max(1, spec0["max_km"]) * 160))
                note = random.choice(spec0["notes"])
                if v["fuel"] < 20:
                    refuel = random.randint(30, 90) if v["key"] != "ebike" else 5
                    if float(self._state.get("budget", 0)) >= refuel:
                        v["fuel"] = 100
                        cost += refuel
                        note += "，顺便加满了" if v["key"] in ("oil", "moto") else "，顺便充满了电"
                hw = random.choice(ROADS["highway"])
                text = f"开着自己的{v.get('label') or spec0['label']}走{hw}去{to['name']}，{note}" + (f"，花了 ¥{cost}" if cost else "")
                return [{"slot": "路上", "kind": "travel", "name": spec0["label"], "text": text, "money": -cost}], cost
        if same_prov:
            cat = random.choices(["rural", "provincial", "long"], weights=[40, 30, 30])[0]
            spec = ROAD_TRAVEL.get(cat) or TRAVEL.get(cat) or TRAVEL["short"]
        else:
            cat = random.choices(["national", "long", "flight"], weights=[35, 40, 25])[0]
            if cat == "flight" and budget < 800:
                cat = "long"
            spec = ROAD_TRAVEL.get(cat) or TRAVEL.get(cat) or TRAVEL["long"]
        mode = random.choice(spec["modes"])
        cost = random.randint(*spec["cost"])
        if cost > budget:
            cost = 0
        note = random.choice(spec["notes"])
        road = ""
        if cat == "national":
            road = "走" + random.choice(ROADS["national"])
        elif cat == "provincial":
            road = "走" + random.choice(ROADS["provincial"])
        elif cat == "rural":
            road = "走" + random.choice(ROADS["county"])
        elif cat == "long":
            tpre = random.choice(["G", "D"]) if mode in ("高铁", "动车") else random.choice(["K", "T", "Z"])
            road = f"{tpre}{random.randint(1, 999)}次"
        sep = " " if road.endswith("次") else ""
        text = f"坐{mode}{sep}{road}去{to['name']}，{note}" + (f"，票价 ¥{cost}" if cost else "")
        acts = [{"slot": "路上", "kind": "travel", "name": mode, "text": text, "money": -cost}]

        if cat == "flight":
            # 飞机餐按出发地的地域特色
            prov = frm.get("province") or to.get("province") or ""
            pool = (PROVINCE_FEATURES.get(prov) or {}).get("foods") or GENERIC_FEATURES["foods"]
            food = random.choice(pool)
            drink = random.choice(["番茄汁", "橙汁", "茶", "咖啡", "矿泉水", "苹果汁"])
            meal = random.choice([
                f"飞机餐是{food}，配了杯{drink}。",
                f"空乘端来{food}和{drink}，落地前刚好吃完。",
                f"飞机餐是{food}，味道一般但热乎，又要了杯{drink}。",
                f"餐盒里是{food}，旁边小盒是{drink}，吃完正好开始下降。",
            ])
            acts.append({"slot": "路上", "kind": "meal", "name": food, "text": meal, "money": 0})
        return acts, cost

    # ---------------- 天气 ----------------
    def _load_json(self, path: str) -> dict:
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
                return d if isinstance(d, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def _save_json(self, path: str, data: dict):
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, path)
        except Exception:  # noqa: BLE001
            pass

    async def _get_json(self, url: str, headers: dict = None, timeout: int = 8):
        h = headers or {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}

        def _urllib():
            import urllib.request

            req = urllib.request.Request(url, headers=h)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "ignore")

        try:
            st, body = await asyncio.to_thread(_urllib)
            if st == 200:
                return json.loads(body)
        except Exception:  # noqa: BLE001
            pass
        try:
            if _HAS_AIOHTTP:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
                    async with s.get(url, headers=h) as r:
                        if r.status != 200:
                            return None
                        return await r.json()
        except Exception:  # noqa: BLE001
            return None
        return None

    async def _get_text(self, url: str, referer: str = "", timeout: int = 8, ua: str = ""):
        headers = {"User-Agent": ua or "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
        if referer:
            headers["Referer"] = referer

        def _urllib():
            import urllib.request

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read().decode("utf-8", "ignore")

        try:
            st, body = await asyncio.to_thread(_urllib)
            if st == 200:
                return body
        except Exception:  # noqa: BLE001
            pass
        try:
            if _HAS_AIOHTTP:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
                    async with s.get(url, headers=headers) as r:
                        if r.status == 200:
                            return await r.text(errors="ignore")
        except Exception:  # noqa: BLE001
            pass
        return None

    async def _geo(self, county: str, city_name: str, province: str = ""):
        """按县/市名查坐标，结果缓存在 data/geo_cache.json。

        同名的村/镇很多（比如"怀仁"在广西也有），所以要用 geocoding 返回的
        admin1（省）和当前省份对一下，对不上就不认；再退到省会。
        """
        prov_key = province or ""
        for suf in ("省", "市", "自治区", "特别行政区"):
            if prov_key.endswith(suf) and len(prov_key) > len(suf):
                prov_key = prov_key[: -len(suf)]
                break

        def prov_ok(r) -> bool:
            if not prov_key:
                return True
            admin1 = str(r.get("admin1") or "")
            return prov_key in admin1 or admin1 in prov_key

        names = [n for n in (county, city_name) if n]
        for n in list(names):
            for suf in ("市", "县", "区", "自治州", "地区", "盟", "自治县"):
                if n.endswith(suf) and len(n) > len(suf):
                    names.append(n[: -len(suf)])
                    break
        capital = PROVINCE_CAPITAL.get(province or "", "")
        if capital:
            names.append(capital)

        cache = self._load_json(GEO_CACHE)
        for name in names:
            if name and cache.get(name, {}).get("lat"):
                return cache[name]
        for name in names:
            if not name:
                continue
            url = ("https://geocoding-api.open-meteo.com/v1/search?name="
                   + urllib.parse.quote(name) + "&language=zh&count=5&country=CN")
            d = await self._get_json(url)
            res = (d or {}).get("results") or []
            for r in res[:5]:
                lat, lon = float(r.get("latitude") or 0), float(r.get("longitude") or 0)
                # 只接受落在中国范围内的坐标，避免同名地名把天气带偏
                if not (18.0 <= lat <= 54.0 and 73.0 <= lon <= 135.0):
                    continue
                if not prov_ok(r):
                    continue
                entry = {"lat": lat, "lon": lon, "name": r.get("name"), "admin1": r.get("admin1")}
                cache[name] = entry
                self._save_json(GEO_CACHE, cache)
                return entry
        return None

    @staticmethod
    def _weather_kind(code: int) -> str:
        if code in (0, 1):
            return "clear"
        if code in (2, 3):
            return "cloudy"
        if code in (45, 48):
            return "fog"
        if 51 <= code <= 67 or 80 <= code <= 82 or 95 <= code <= 99:
            return "rain"
        if 71 <= code <= 77 or code in (85, 86):
            return "snow"
        return "clear"

    async def _weather(self, city: dict):
        """当前城市的实时天气；失败返回 None（调用方回退随机天气）。"""
        if not self._c("weather_enabled"):
            return None
        key = f"{city.get('city')}/{city.get('name')}"
        cache = self._load_json(WX_CACHE)
        now = time.time()
        hit = cache.get(key)
        if hit and now - float(hit.get("ts") or 0) < 1800:
            return hit
        coords = await self._geo(city.get("name") or "", city.get("city") or "", city.get("province") or "")
        if not coords:
            return None
        url = (f"https://api.open-meteo.com/v1/forecast?latitude={coords['lat']}"
               f"&longitude={coords['lon']}&current=temperature_2m,weather_code")
        d = await self._get_json(url)
        cur = (d or {}).get("current") or {}
        if not cur:
            return None
        code = int(cur.get("weather_code") or 0)
        info = {"ts": now, "code": code, "kind": self._weather_kind(code),
                "text": WEATHER_CODES.get(code, "多云"), "temp": cur.get("temperature_2m")}
        cache[key] = info
        if len(cache) > 300:
            cache = dict(list(cache.items())[-200:])
        self._save_json(WX_CACHE, cache)
        return info

    # ---------------- 时间 ----------------
    def _step_seconds(self) -> float:
        """一个游戏日对应多少真实秒。time_scale=1 是 1 天=24 小时，24 是 1 天=1 小时。"""
        try:
            scale = float(self._c("time_scale") or 24)
        except Exception:  # noqa: BLE001
            scale = 24.0
        return max(60.0, 86400.0 / max(0.1, scale))

    def _due(self) -> int:
        """该推进几天（最多补 7 天，避免离线太久一次推爆）。"""
        st = self._state
        step = self._step_seconds()
        now = time.time()
        ga = float(st.get("game_at") or 0)
        if ga <= 0:
            st["game_at"] = now
            return 0
        n = int((now - ga) // step)
        return max(0, min(n, 7))

    # ---------------- 线上玩、游戏、社交 ----------------
    def _pick_act(self, city, pool, slot, mood_gain=10, poor_gain=3):
        st = self._state
        b = float(st.get("budget", 0))
        pf = self._economy(city)
        item = random.choice(pool)
        cost = int(random.randint(*item["cost"]) * pf)
        paid = cost if b >= cost else 0
        st["mood"] = min(100, int(st.get("mood", 60)) + (mood_gain if paid else poor_gain))
        text = f"{slot}{item['text']}" + (f"，花了 ¥{paid}" if paid else "，没花钱")
        return {"slot": slot, "kind": "fun", "name": item["name"], "text": text, "money": -paid}, -paid

    def _social(self, city: dict, slot: str):
        st = self._state
        act, money = self._pick_act(city, SOCIAL_POOL, slot, mood_gain=14, poor_gain=6)
        # 社交有机会带来下一站推荐
        if random.random() < 0.35:
            visited = set(st.get("visited") or [])
            pool = [c for c in (_COUNTIES or []) if c[2] not in visited]
            if pool:
                nxt = random.choice(pool)[2]
                st["next_hint"] = nxt
                act["text"] += f"，听说{nxt}不错，记下了"
        return act, money

    def _hotspot(self, city: dict) -> dict:
        """今天这座城的热点：节庆/网红/预警/小新闻，以及她怎么看。"""
        if random.random() < 0.45:
            return {}
        kind = random.choice(["festival", "hype", "warning", "news", "festival", "hype"])
        spot = random.choice(city.get("sights") or ["老街"])
        tpl = random.choice(HOTSPOTS[kind])
        text = tpl.format(city=city["name"], spot=spot)
        opinion = random.choice(HOTSPOT_OPINIONS[kind])
        return {"kind": kind, "text": text, "opinion": opinion, "day": int(self._state.get("day_no", 0))}

    # ---------------- 网购 ----------------
    def _online(self, city: dict, slot: str):
        st = self._state
        pet = st.get("pet")
        is_furn = bool(self._c("furniture_enabled", True)) and not pet and random.random() < 0.25
        is_pet = bool(pet) and random.random() < 0.3
        if is_furn:
            item = random.choice(FURNITURE)
        elif is_pet:
            kind = (pet or {}).get("kind")
            pool = [g for g in PET_GOODS if g.get("pet") in ("any", kind)]
            item = random.choice(pool or PET_GOODS)
        else:
            item = random.choice(ONLINE_GOODS)
        shipping = random.randint(5, 15) if not is_furn else random.randint(20, 60)
        price = int(item["price"]) + shipping
        b = float(st.get("budget", 0))
        if price > b:
            price = 0
        orders = st.setdefault("orders", [])
        orders.append({
            "name": item["name"],
            "price": price,
            "city": st.get("city") or "",
            "type": "furniture" if is_furn else "item",
            "to_food": item.get("for") == "food",
            "mood": item.get("mood", 0),
            "eta_day": int(st.get("day_no", 0)) + random.choice([2, 3, 4] if is_furn else [1, 2, 3]),
        })
        text = f"{slot}在住处刷手机，下单了{item['name']}" + (
            f"，¥{price}（含运费）" if price else "，钱不够，先放进了购物车")
        return {"slot": slot, "kind": "online", "name": item["name"], "text": text, "money": -price}, -price

    # ---------------- 玩 ----------------
    def _fun(self, city: dict, slot: str, weather_kind: str = ""):
        """找点乐子：按天气、季节、城市调类别，再抽具体项。"""
        st = self._state
        b = float(st.get("budget", 0))
        pf = self._economy(city)
        rainy = weather_kind in ("rain", "drizzle", "shower", "thunder", "snow", "fog", "storm")
        season = self._season()
        if rainy:
            cats = ["indoor", "art", "leisure"]
        else:
            cats = ["outdoor", "indoor", "leisure", "night"]
            if season == "冬":
                cats += ["sport"]
            elif season == "夏":
                cats += ["outdoor"]
            if pf >= 1.15:
                cats.append("art")
        prov_fun = PROVINCE_FUN.get(city.get("province") or "", [])
        if prov_fun and not rainy and random.random() < 0.3:
            name = random.choice(prov_fun)
            price = int(random.randint(20, 80) * pf)
            item = {"name": name, "cost": (price, price), "text": f"去{name}，玩得挺开心"}
        else:
            item = random.choice(ENTERTAIN[random.choice(cats)])
        cost = int(random.randint(*item["cost"]) * pf)
        paid = cost if b >= cost else 0
        st["mood"] = min(100, int(st.get("mood", 60)) + (12 if paid else 4))
        text = f"{slot}{item['text']}" + (f"，花了 ¥{paid}" if paid else "，没花钱")
        return {"slot": slot, "kind": "fun", "name": item["name"], "text": text, "money": -paid}, -paid

    # ---------------- 宠物 ----------------
    def _adopt_pet(self, city: dict):
        st = self._state
        b = random.choice(PET_BREEDS)
        st["pet"] = {"breed": b["breed"], "kind": b["kind"], "food": b["food"],
                     "hunger": 80, "closeness": 10, "since": int(st.get("day_no", 0))}
        return {"slot": "下午", "kind": "pet", "name": b["breed"],
                "text": f"在{city['name']}遇到一只{b['breed']}，一路跟着走，就决定带上它了", "money": 0}

    def _pet_day(self, city: dict):
        if not self._c("pet_enabled", True):
            return []
        st = self._state
        pet = st.get("pet")
        if not pet:
            return []
        acts = []
        pet["hunger"] = max(0, int(pet.get("hunger", 80)) - 20)
        # 饿了就喂
        if pet["hunger"] < 50:
            food = st.setdefault("food", [])
            if food:
                item = food.pop(0)
                cost = 0
                what = f"背包里的{item.get('name')}"
            else:
                cost = random.randint(10, 30)
                what = f"一包{pet.get('food')}"
            pet["hunger"] = min(100, int(pet["hunger"]) + 35)
            acts.append({"slot": "早上", "kind": "pet", "name": pet["food"],
                         "text": f"给{pet['breed']}喂了{what}，它吃得很急" + (f"，花了 ¥{cost}" if cost else ""),
                         "money": -cost})
        # 撸一撸
        if random.random() < 0.65:
            pet["closeness"] = min(100, int(pet.get("closeness", 10)) + 4)
            st["mood"] = min(100, int(st.get("mood", 60)) + 3)
            pool = next((b["lines"] for b in PET_BREEDS if b["breed"] == pet.get("breed")), ["很享受"])
            acts.append({"slot": "晚上", "kind": "pet", "name": pet["breed"],
                         "text": f"撸了会儿{pet['breed']}，它{random.choice(pool)}",
                         "money": 0})
        return acts

    # ---------------- 网络图片 ----------------
    async def _download(self, url: str, referer: str = ""):
        headers = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"}
        if referer:
            headers["Referer"] = referer

        def _urllib():
            import urllib.request

            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as r:
                return r.read(6 * 1024 * 1024)

        try:
            data = await asyncio.to_thread(_urllib)
            if 2048 < len(data) < 6 * 1024 * 1024:
                return data
        except Exception:  # noqa: BLE001
            pass
        try:
            if _HAS_AIOHTTP:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as s:
                    async with s.get(url, headers=headers) as r:
                        if r.status == 200:
                            data = await r.read()
                            if 2048 < len(data) < 6 * 1024 * 1024:
                                return data
        except Exception:  # noqa: BLE001
            pass
        return None

    @staticmethod
    def _img_dims(blob: bytes):
        try:
            if blob[:8] == b"\x89PNG\r\n\x1a\n" and len(blob) > 24:
                return int.from_bytes(blob[16:20], "big"), int.from_bytes(blob[20:24], "big")
            if blob[:2] == b"\xff\xd8":
                i = 2
                while i + 9 < len(blob):
                    if blob[i] != 0xFF:
                        i += 1
                        continue
                    marker = blob[i + 1]
                    if marker in (0xC0, 0xC1, 0xC2, 0xC3):
                        return int.from_bytes(blob[i + 7:i + 9], "big"), int.from_bytes(blob[i + 5:i + 7], "big")
                    if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
                        i += 2
                        continue
                    seg = int.from_bytes(blob[i + 2:i + 4], "big")
                    if seg < 2:
                        break
                    i += 2 + seg
        except Exception:  # noqa: BLE001
            return None
        return None

    async def _image_candidates(self, keyword: str) -> list:
        """从 360 / 必应 / Wikimedia 三个来源收图片候选。"""
        import html as _html

        cands = []
        seen = set()

        def add(url, title="", site="", referer=""):
            url = str(url or "").strip().replace("&amp;", "&")
            if not url.startswith("http") or url in seen:
                return
            seen.add(url)
            cands.append({"url": url, "title": str(title or "")[:60],
                          "site": str(site or ""), "referer": str(referer or "")})

        q = urllib.parse.quote(keyword)
        # 1) 360 图片
        try:
            data = await self._get_json(f"https://image.so.com/j?q={q}&src=srp&sn=0&pn=10")
            for it in (data or {}).get("list") or []:
                add(it.get("img") or it.get("https") or it.get("http"),
                    it.get("title"), it.get("site"), it.get("link"))
        except Exception:  # noqa: BLE001
            pass
        # 2) 必应图片
        try:
            html = await self._get_text(
                f"https://cn.bing.com/images/async?q={q}&first=0&count=12&mmasync=1",
                referer="https://cn.bing.com/")
            if html:
                for u in re.findall(r"&quot;murl&quot;:&quot;(.*?)&quot;", html)[:8]:
                    add(_html.unescape(u), "", "bing", "https://cn.bing.com/")
        except Exception:  # noqa: BLE001
            pass
        # 3) Wikimedia Commons
        try:
            api = ("https://commons.wikimedia.org/w/api.php?action=query&generator=search"
                   "&gsrsearch=" + q + "&gsrnamespace=6&gsrlimit=6&prop=imageinfo"
                   "&iiprop=url|mime&iiurlwidth=1200&format=json")
            data = await self._get_json(api, headers={"User-Agent": "JourneyBot/1.0 (AstrBot plugin)"})
            pages = ((data or {}).get("query") or {}).get("pages") or {}
            for p in pages.values():
                title = str(p.get("title") or "").replace("File:", "")
                for ii in p.get("imageinfo") or []:
                    add(ii.get("thumburl") or ii.get("url"), title, "wikimedia")
        except Exception:  # noqa: BLE001
            pass
        return cands

    async def _fetch_image(self, keyword: str):
        """多源扒图：360 → 必应 → Wikimedia，下载到本地缓存。
        返回 (path, title, site) 或 (None, "", "")。"""
        import hashlib

        cache_dir = os.path.join(DATA_DIR, "img_cache")
        try:
            os.makedirs(cache_dir, exist_ok=True)
        except Exception:  # noqa: BLE001
            return None, "", ""
        kws = [keyword]
        if "风景" in keyword:
            kws.append(keyword.replace("风景", "风光"))
        elif "美食" in keyword:
            kws.append(keyword.replace("美食", "小吃"))
        for kw in kws:
            for it in (await self._image_candidates(kw))[:10]:
                img = it["url"]
                path = os.path.join(cache_dir, hashlib.md5(img.encode("utf-8")).hexdigest()[:16] + ".jpg")
                if os.path.exists(path):
                    return path, it.get("title") or "", it.get("site") or ""
                blob = await self._download(img, referer=it.get("referer") or "")
                if not blob:
                    continue
                if blob[:5] == b"<html" or blob[:9] == b"<!DOCTYPE":
                    continue
                dims = self._img_dims(blob)
                if dims:
                    w, h = dims
                    if w < 240 or h < 240:
                        continue
                    if w / max(1, h) > 5 or h / max(1, w) > 5:
                        continue
                try:
                    with open(path, "wb") as f:
                        f.write(blob)
                except Exception:  # noqa: BLE001
                    continue
                return path, it.get("title") or "", it.get("site") or ""
        return None, "", ""

    def _bili_recent_title(self) -> str:
        """读「我会自己刷B站」最近的观看标题；没有就返回空。"""
        try:
            here = os.path.dirname(os.path.abspath(__file__))
            data_root = os.path.dirname(os.path.dirname(here))
            if os.path.basename(data_root) != "data":
                data_root = os.path.dirname(here)
            pd = os.path.join(data_root, "plugin_data")
            best = None
            for name in os.listdir(pd):
                d = os.path.join(pd, name)
                if not os.path.isdir(d):
                    continue
                for fn in ("watch_log.json", "video_memory.json"):
                    fp = os.path.join(d, fn)
                    if not os.path.exists(fp):
                        continue
                    try:
                        with open(fp, encoding="utf-8") as f:
                            data = json.load(f)
                    except Exception:  # noqa: BLE001
                        continue

                    def walk(o):
                        nonlocal best
                        if isinstance(o, list):
                            for x in o:
                                walk(x)
                        elif isinstance(o, dict):
                            t = o.get("title")
                            if isinstance(t, str) and t.strip():
                                ts = 0
                                for k in ("captured_at", "watched_at", "updated_at", "created_at", "ts", "time", "t"):
                                    v = o.get(k)
                                    if isinstance(v, (int, float)) and v > 0:
                                        ts = float(v)
                                        break
                                if best is None or ts > best[0]:
                                    best = (ts, t.strip())
                            else:
                                for v in o.values():
                                    walk(v)

                    walk(data)
            return best[1] if best else ""
        except Exception:  # noqa: BLE001
            return ""

    # ---------------- 照片库（长期/短期） ----------------
    PHOTO_LEVELS = {"long": {"days": 30, "max": 80}, "short": {"days": 7, "max": 40}}

    def _lib_dir(self):
        d = os.path.join(DATA_DIR, "photo_library")
        os.makedirs(d, exist_ok=True)
        return d

    def _lib_path(self):
        return os.path.join(self._lib_dir(), "index.json")

    def _lib_load(self):
        try:
            with open(self._lib_path(), encoding="utf-8") as f:
                d = json.load(f)
                if isinstance(d, dict):
                    d.setdefault("items", [])
                    d.setdefault("attempts", {})
                    return d
        except Exception:  # noqa: BLE001
            pass
        return {"v": 1, "items": [], "attempts": {}}

    def _lib_save(self, d):
        try:
            tmp = self._lib_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(tmp, self._lib_path())
        except Exception:  # noqa: BLE001
            pass

    def _lib_prune(self, d):
        now = time.time()
        keep = []
        for it in d.get("items") or []:
            lv = self.PHOTO_LEVELS.get(it.get("level") or "short", self.PHOTO_LEVELS["short"])
            p = it.get("path") or ""
            if not p or not os.path.exists(p) or now - float(it.get("ts") or 0) > lv["days"] * 86400:
                try:
                    if p and os.path.exists(p):
                        os.remove(p)
                except Exception:  # noqa: BLE001
                    pass
                continue
            keep.append(it)
        for level, cfg in self.PHOTO_LEVELS.items():
            group = [it for it in keep if (it.get("level") or "short") == level]
            if len(group) > cfg["max"]:
                group.sort(key=lambda x: float(x.get("ts") or 0))
                for it in group[: len(group) - cfg["max"]]:
                    try:
                        os.remove(it.get("path") or "")
                    except Exception:  # noqa: BLE001
                        pass
                    keep.remove(it)
        d["items"] = keep
        return d

    def _lib_store(self, path, title, site, city, name, level="short", keyword=""):
        if not path or not os.path.exists(path):
            return None
        import hashlib
        import shutil

        d = self._lib_load()
        try:
            ext = os.path.splitext(path)[1] or ".jpg"
            fid = hashlib.md5((level + "|" + path).encode("utf-8")).hexdigest()[:16]
            dst = os.path.join(self._lib_dir(), fid + ext)
            if os.path.abspath(path) != os.path.abspath(dst) and not os.path.exists(dst):
                shutil.copyfile(path, dst)
            entry = {"id": fid, "path": dst, "title": title or "", "site": site or "",
                     "city": city or "", "name": name or "", "keyword": keyword or "",
                     "level": level, "ts": int(time.time()), "used": int(time.time())}
            d["items"] = [it for it in (d.get("items") or []) if it.get("path") != dst]
            d["items"].append(entry)
            self._lib_prune(d)
            self._lib_save(d)
            return dst
        except Exception:  # noqa: BLE001
            return None

    def _lib_find(self, hint="", city="", level=None):
        d = self._lib_load()
        now = time.time()
        cand = []
        for it in d.get("items") or []:
            if not os.path.exists(it.get("path") or ""):
                continue
            if level and (it.get("level") or "short") != level:
                continue
            lv = self.PHOTO_LEVELS.get(it.get("level") or "short", self.PHOTO_LEVELS["short"])
            if now - float(it.get("ts") or 0) > lv["days"] * 86400:
                continue
            name = it.get("name") or ""
            kw = it.get("keyword") or ""
            score = 0
            if hint and (hint in name or (name and name in hint) or (kw and (hint in kw or kw in hint))):
                score += 3
            if city and it.get("city") == city:
                score += 2
            if not hint and not city:
                score = 1
            if score:
                cand.append((score, 1 if it.get("level") == "long" else 0, float(it.get("ts") or 0), it))
        if not cand:
            return None
        cand.sort(key=lambda x: (-x[0], -x[1], -x[2]))
        pick = cand[0][3]
        pick["used"] = int(now)
        self._lib_save(d)
        return pick

    def _lib_has(self, city, name):
        d = self._lib_load()
        return any(it.get("city") == city and it.get("name") == name and os.path.exists(it.get("path") or "")
                   for it in d.get("items") or [])

    def _lib_mark_attempt(self, key):
        d = self._lib_load()
        d.setdefault("attempts", {})[key] = int(time.time())
        self._lib_save(d)

    def _lib_attempt_recent(self, key, hours=6):
        d = self._lib_load()
        return time.time() - float((d.get("attempts") or {}).get(key) or 0) < hours * 3600

    # ---------------- 手机 ----------------
    def _phone_day(self, city: dict, acts: list):
        if not self._c("phone_enabled", True):
            return []
        st = self._state
        ph = st.setdefault("phone", {"battery": 85, "signal": 4, "photos": [], "posts": []})
        extra = []
        battery = int(ph.get("battery", 85))
        spots = [a for a in acts if a.get("kind") in ("sight", "nature", "culture")]
        # 拍照：有景点/自然/古迹优先，没有也能随手拍
        if battery > 12 and spots and random.random() < 0.6:
            s0 = random.choice(spots)
            ph["photos"] = (ph.get("photos") or [])[-20:] + [
                {"city": st.get("city", ""), "name": s0.get("name", ""), "day": int(st.get("day_no", 0)),
                 "source": "self"}]
            ph["battery"] = max(0, battery - 5)
            extra.append({"slot": "下午", "kind": "photo", "name": "拍照",
                          "text": f"在{s0.get('name')}拍了张照，手机电量又少了点", "money": 0})
        elif battery > 12 and not spots and random.random() < 0.25:
            ph["photos"] = (ph.get("photos") or [])[-20:] + [
                {"city": st.get("city", ""), "name": st.get("city", ""), "day": int(st.get("day_no", 0)),
                 "source": "self"}]
            ph["battery"] = max(0, battery - 4)
            extra.append({"slot": "下午", "kind": "photo", "name": "随手拍",
                          "text": f"在{st.get('city', '')}随手拍了张街景，觉得挺有意思", "money": 0})
        # 刷手机
        if int(ph.get("battery", 0)) > 15 and random.random() < 0.45:
            ph["battery"] = max(0, int(ph["battery"]) - 6)
            st["mood"] = min(100, int(st.get("mood", 60)) + 2)
            phone_txt = random.choice(["刷了会儿短视频，看到个挺逗的",
                                       "躺着刷手机，不知不觉半小时过去了",
                                       "刷了会消息，回了几条，电量掉了点"])
            bili_title = self._bili_recent_title()
            if bili_title and random.random() < 0.5:
                phone_txt = f"在B站刷到《{bili_title[:16]}》，看了会儿"
            extra.append({"slot": "晚上", "kind": "phone", "name": "刷手机",
                          "text": phone_txt, "money": 0})
        # 发动态
        if ph.get("photos") and int(ph.get("battery", 0)) > 15 and random.random() < 0.45:
            ph["battery"] = max(0, int(ph["battery"]) - 8)
            likes = random.randint(3, 200)
            st["mood"] = min(100, int(st.get("mood", 60)) + 4)
            ph["posts"] = (ph.get("posts") or [])[-20:] + [
                {"city": st.get("city", ""), "day": int(st.get("day_no", 0)), "likes": likes}]
            extra.append({"slot": "晚上", "kind": "post", "name": "发动态",
                          "text": f"发了条动态，{likes} 个赞，有人问是哪", "money": 0})
        # 日常耗电 + 信号
        ph["battery"] = max(0, int(ph.get("battery", 85)) - random.randint(20, 35))
        ph["signal"] = random.randint(0, 4)
        # 住店充电（帐篷没得充）
        stay = st.get("stay") or {}
        if stay.get("kind") in ("hostel", "guesthouse", "hotel", "nice"):
            ph["battery"] = min(100, int(ph.get("battery", 0)) + 35)
        return extra

    # ---------------- 吃饭 ----------------
    def _eat(self, city: dict, slot: str):
        """一顿饭：先吃背包里的，没有才买；恢复饱食度。"""
        st = self._state
        food = st.setdefault("food", [])
        b = float(st.get("budget", 0))
        if food:
            item = food.pop(0)
            st["hunger"] = min(100, int(st.get("hunger", 50)) + 25)
            text = f"{slot}吃了背包里的{item.get('name')}，垫了垫肚子"
            return {"slot": slot, "kind": "food", "name": item.get("name"), "text": text, "money": 0}, 0
        if random.random() < 0.45:
            item = random.choice(MODERN_FOODS)
            name = item["name"]
            cost = int(random.randint(*item["cost"]) * self._economy(city))
            paid = cost if b >= cost else 0
            st["hunger"] = min(100, int(st.get("hunger", 50)) + (25 if paid else 15))
            if paid:
                text = f"{slot}{item['text']}，花了 ¥{paid}"
            else:
                text = f"{slot}身上没钱，在便利店门口站了会儿"
            return {"slot": slot, "kind": "food", "name": name, "text": text, "money": -paid}, -paid
        name = random.choice(city["foods"])
        cost = int(random.randint(15, 60) * self._economy(city))
        paid = cost if b >= cost else 0
        st["hunger"] = min(100, int(st.get("hunger", 50)) + (25 if paid else 15))
        if paid:
            text = f"{slot}吃了{name}，花了 ¥{paid}"
        else:
            text = f"{slot}身上没钱，路边摊老板给了碗面，热乎的"
        return {"slot": slot, "kind": "food", "name": name, "text": text, "money": -paid}, -paid

    # ---------------- 晚上住哪 -----------------
    def _lodging(self, city: dict):
        st = self._state
        b = float(st.get("budget", 0))
        prev = st.get("stay") or {}
        county = st.get("city") or ""

        if prev.get("city") == county and prev.get("kind"):
            kind = prev["kind"]
            spec = LODGING[kind]
            cost = int((max(0, spec["cost"][0]) * 0.8 + random.randint(0, 10)) * self._economy(city))
            name = prev.get("name") or spec["names"][0]
            nights = int(prev.get("nights", 1)) + 1
            note = "老板娘说连住给打个折，就又住了一晚"
        else:
            mood_now = int(st.get("mood", 60))
            if b < 500:
                pool = ["camp", "hostel"]
            elif b < 1500:
                pool = ["hostel", "guesthouse", "camp"]
            elif mood_now < 40 and b > 1200:
                pool = ["nice", "guesthouse", "hotel"]
            elif b > 3000:
                pool = ["nice", "guesthouse", "hotel", "hostel"]
            else:
                pool = ["guesthouse", "hotel", "hostel", "camp"]
            kind = random.choice(pool)
            spec = LODGING[kind]
            cost = int(random.randint(*spec["cost"]) * self._economy(city))
            if cost > b:
                kind, spec, cost = "camp", LODGING["camp"], 0
            name = random.choice(spec["names"])
            nights = 1
            note = random.choice(spec["notes"])

        if cost > b:
            cost = 0
        pet = st.get("pet")
        if pet:
            if kind in ("hotel", "nice") and random.random() < 0.5:
                # 前台不让带宠物，换一家
                kind, spec = "guesthouse", LODGING["guesthouse"]
                cost = int(random.randint(*spec["cost"]) * self._economy(city))
                name = random.choice(spec["names"])
                nights = 1
                note = f"前台说不能带{pet['breed']}，换了一家民宿，老板说没事"
            else:
                note += f"，带着{pet['breed']}一起"
        if kind == "camp":
            st["mood"] = max(0, int(st.get("mood", 60)) - 3)
        st["stay"] = {"city": county, "kind": kind, "name": name, "price": cost, "nights": nights}
        text = f"晚上住进{county}的{name}" + (f"，¥{cost}" if cost else "，没花钱") + f"，{note}"
        return {"slot": "晚上", "kind": "lodging", "name": name, "text": text, "money": -cost}, cost

    # ---------------- 某一天 -----------------
    def _plan_day(self, city: dict, weather_kind: str = "clear", hotspot_kind: str = ""):
        acts = []
        delta = 0
        budget = float(self._state.get("budget", 0))
        poor = budget < 600
        hungry = int(self._state.get("hunger", 80)) < 30
        bh0 = self._emotion_behaviour()
        tw0 = (bh0.get("travel") or {})
        try:
            stay_in = float(tw0.get("stay_in", 0) or 0)
        except Exception:  # noqa: BLE001
            stay_in = 0.0
        slots = list(SLOTS)
        n = random.randint(2, 4)
        if stay_in >= 1.0 and random.random() < 0.5:
            n = 2
        picks = sorted(random.sample(slots, n), key=slots.index)

        for slot in picks:
            fr = int(self._c("fun_rate", 60))
            kinds = ["sight", "food"] + ["fun"] * (2 if fr >= 50 else (1 if fr > 0 else 0))
            prov_nature = NATURE.get(city.get("province") or "") or []
            if prov_nature:
                kinds.append("nature")
            prov_culture = CULTURE.get(city.get("province") or "") or []
            if prov_culture:
                kinds.append("culture")
            kinds.append("daily")
            if not poor and budget > 800:
                kinds.append("shop")
            if (poor or random.random() < 0.25) and not hungry:
                kinds.append("work")
            if (not self._c("phone_enabled", True) or int((self._state.get("phone") or {}).get("battery", 100)) >= 10) and random.random() * 100 < fr:
                kinds.append("online_fun")
            if random.random() * 100 < fr * 0.6:
                kinds.append("game")
            if random.random() * 100 < fr * 0.5:
                kinds.append("social")
            if hotspot_kind == "warning":
                kinds = [k for k in kinds if k != "sight"] or ["fun"]
            if weather_kind in ("rain", "fog", "snow") and "sight" in kinds:
                kinds.remove("sight")
                kinds.append("fun" if random.random() < 0.6 else "work")
            bh = self._emotion_behaviour()
            tw = (bh.get("travel") or {})
            kind = random.choices(kinds, weights=[self._weight_for(k, tw, weather_kind) for k in kinds])[0]
            battery = 100 if not self._c("phone_enabled", True) else int((self._state.get("phone") or {}).get("battery", 100))
            if slot == "晚上" and battery >= 10 and random.random() * 100 < int(self._c("online_rate", 60)):
                kind = "online"
            money = 0
            if kind == "online":
                act, money = self._online(city, slot)
                delta += money
                budget = max(0, budget + money)
                acts.append(act)
                continue
            if kind == "online_fun":
                act, money = self._pick_act(city, ONLINE_FUN, slot, mood_gain=8, poor_gain=3)
                delta += money
                budget = max(0, budget + money)
                acts.append(act)
                continue
            if kind == "game":
                act, money = self._pick_act(city, GAME_POOL, slot, mood_gain=10, poor_gain=2)
                delta += money
                budget = max(0, budget + money)
                acts.append(act)
                continue
            if kind == "social":
                act, money = self._social(city, slot)
                delta += money
                budget = max(0, budget + money)
                acts.append(act)
                continue
            if kind == "food":
                act, money = self._eat(city, slot)
                delta += money
                budget = max(0, budget + money)
                acts.append(act)
                continue
            elif kind == "fun":
                act, money = self._fun(city, slot, weather_kind)
                delta += money
                budget = max(0, budget + money)
                acts.append(act)
                continue
            elif kind == "culture":
                name, era = random.choice(prov_culture or [("老城", "有些年头了")])
                cost = int(random.choice([0, 20, 40, 60]) * self._economy(city))
                money = -cost if budget - cost > 0 else 0
                delta += money
                mood_gain = 5
                text = f"{slot}去了{name}，{era}，{random.choice(CULTURE_NOTES)}" + (f"，门票 ¥{cost}" if money else "")
                acts.append({"slot": slot, "kind": "culture", "name": name, "text": text,
                             "money": money, "mood": mood_gain})
                budget = max(0, budget + money)
                self._state["mood"] = min(100, int(self._state.get("mood", 60)) + mood_gain)
                continue
            elif kind == "daily":
                item = random.choice(DAILY_ACTS)
                cost = int(random.randint(*item["cost"]) * self._economy(city))
                paid = cost if budget >= cost else 0
                text = f"{slot}{item['text']}" + (f"，花了 ¥{paid}" if paid else "，没花钱")
                acts.append({"slot": slot, "kind": "daily", "name": item["name"], "text": text,
                             "money": -paid})
                budget = max(0, budget - paid)
                delta -= paid
                continue
            elif kind == "nature":
                name = random.choice(prov_nature or city.get("sights") or ["郊外"])
                cost = int(random.choice([0, 30, 60, 90]) * self._economy(city))
                money = -cost if budget - cost > 0 else 0
                delta += money
                mood_gain = 6
                text = f"{slot}去了{name}，{random.choice(NATURE_NOTES)}" + (f"，门票 ¥{cost}" if money else "")
                acts.append({"slot": slot, "kind": "nature", "name": name, "text": text,
                             "money": money, "mood": mood_gain})
                budget = max(0, budget + money)
                self._state["mood"] = min(100, int(self._state.get("mood", 60)) + mood_gain)
                continue
            elif kind == "sight":
                pool = self._nearby(city) if random.random() < 0.6 else city["sights"]
                name = random.choice(pool)
                cost = int(random.choice([0, 0, 30, 60, 80]) * self._economy(city))
                money = -cost if budget - cost > 0 else 0
                delta += money
                text = f"{slot}去了{name}" + (f"，门票 ¥{cost}" if cost and money else "")
            elif kind == "shop":
                name = random.choice(city["goods"])
                cost = int(random.randint(30, 150) * self._economy(city))
                store = random.choice(["特产店", "集市", "老街小店", "百货"])
                money = -cost if budget - cost > 0 else 0
                delta += money
                text = f"{slot}逛了{store}，在{name}上花了 ¥{cost}"
                if money and random.random() < 0.45:
                    food_name = random.choice(city["foods"])
                    food_price = min(cost, 60)
                    money = -food_price
                    delta += (food_price - cost)
                    food = self._state.setdefault("food", [])
                    food.append({"name": food_name, "from": self._state.get("city", "")})
                    if len(food) > 6:
                        food.pop(0)
                    text = f"{slot}打包了一份{food_name}带着，花了 ¥{food_price}"
                elif money:
                    pack = self._state.setdefault("pack", [])
                    if not any(x.get("name") == name for x in pack):
                        pack.append({"name": name, "from": self._state.get("city", ""), "price": cost})
                    if len(pack) > int(self._c("max_pack")):
                        pack.pop(0)
            else:
                name = random.choice(city["jobs"])
                pf = self._economy(city)
                gain = int(random.randint(80, 200) * (0.75 + 0.25 * pf))
                money = gain
                delta += gain
                text = f"{slot}去{name}打了工，挣了 ¥{gain}"

            acts.append({"slot": slot, "kind": kind, "name": name, "text": text, "money": money})
            budget = max(0, budget + money)
        # 至少吃一顿，别真把人饿着
        if not any(a.get("kind") == "food" for a in acts):
            act, money = self._eat(city, "晚上")
            delta += money
            acts.append(act)

        return acts, delta, weather_kind

    def _summarize(self, city: dict, acts: list) -> str:
        if not acts:
            return f"{city['name']}下了一整天雨，哪儿也没去。"
        body = "；".join(a["text"] for a in acts)
        return f"在{city['name']}：{body}"

    # ---------------- 推进 ----------------
    async def _loop(self):
        while True:
            try:
                step = self._step_seconds()
                wait = max(30, min(int(self._c("check_interval_sec")), int(step / 2)))
                await asyncio.sleep(wait)
                for _ in range(self._due()):
                    await self.advance()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.warning("[journey] 刷新失败", exc_info=True)

    async def advance(self, force: bool = False) -> str:
        st = self._state
        st["last_advance"] = self._today()
        st["day_no"] = int(st.get("day_no", 0)) + 1

        arrived_new = False
        prev_city = self._city() if st.get("city") else None
        if st.get("day_index", 1) >= st.get("stay_days", 1):
            visited = set(st.get("visited") or [])
            pool = [c for c in (_COUNTIES or []) if c[2] not in visited]
            if not pool:
                st["visited"] = [st.get("city")]
                pool = list(_COUNTIES or [])
            hint = st.get("next_hint") or ""
            picked = None
            if hint:
                for c in (_COUNTIES or []):
                    if c[2] == hint and hint not in visited:
                        picked = c
                        break
            st["next_hint"] = ""
            nxt = picked or self._pick_city(pool) or ("", "", st.get("city"))
            st["city"], st["province"], st["city_name"] = nxt[2], nxt[0], nxt[1]
            st["day_index"] = 1
            st["stay_days"] = random.randint(int(self._c("min_stay_days")), int(self._c("max_stay_days")))
            st["arrived_at"] = int(time.time())
            st.setdefault("visited", []).append(nxt[2])
            arrived_new = True
            prov = st.get("province") or ""
            ps = st.setdefault("provinces_seen", [])
            if prov and prov not in ps:
                ps.append(prov)
        else:
            st["day_index"] = int(st.get("day_index", 1)) + 1

        st["budget"] = round(max(0.0, float(st.get("budget", 0)) - float(self._c("daily_cost"))), 1)
        # 一天下来会饿
        if self._c("hunger_enabled", True):
            st["hunger"] = max(0, int(st.get("hunger", 80)) - 28)
        # 一天下来心情也会淡一点
        st["mood"] = max(0, int(st.get("mood", 60)) - 4)

        city = self._city()
        wf = await self._weather(city)
        if not wf:
            wf = {"text": random.choice(WEATHER), "kind": "clear", "temp": None}
        st["weather"] = wf
        hs = self._hotspot(city) if self._c("hotspot_enabled", True) else {}
        st["hotspot"] = hs
        acts, delta, _ = self._plan_day(city, wf.get("kind") or "clear", hs.get("kind") or "")
        if hs:
            if hs["kind"] in ("festival", "hype"):
                acts.insert(min(1, len(acts)), {
                    "slot": "下午", "kind": "hotspot", "name": hs["text"],
                    "text": f"下午去凑了热闹：{hs['text']}，{hs['opinion']}", "money": 0,
                })
                st["mood"] = min(100, int(st.get("mood", 60)) + 8)
            elif hs["kind"] == "news":
                st["mood"] = min(100, max(0, int(st.get("mood", 60)) + (2 if random.random() < 0.6 else -2)))
            st["opinions"] = (st.get("opinions") or [])[-4:] + [
                {"text": f"对「{hs['text']}」的看法：{hs['opinion']}", "day": int(st.get("day_no", 0))}
            ]
        if arrived_new and prev_city:
            travel_acts, fare = self._travel(prev_city, city)
            acts = travel_acts + acts
            delta -= fare
        # 住久了，可能决定在这座城安家
        if (not arrived_new and int(st.get("day_index", 1)) >= 2
                and int(st.get("mood", 60)) > 70 and random.random() < 0.03
                and st.get("city") != st.get("home")):
            st["home"] = st.get("city")
            acts.append({"slot": "晚上", "kind": "settle",
                         "text": f"在{st['city']}住了几天，忽然觉得可以留下来，就把家安在这儿了", "money": 0})

        # 宠物：路上可能遇到一只
        if (self._c("pet_enabled", True) and not st.get("pet")
                and random.random() * 100 < int(self._c("pet_adopt_rate", 5))):
            acts.append(self._adopt_pet(city))
        acts += self._pet_day(city)

        # 快递：到货或转寄
        shipped = []
        orders = st.setdefault("orders", [])
        day_no = int(st.get("day_no", 0))
        for o in list(orders):
            if int(o.get("eta_day") or 0) > day_no:
                continue
            if o.get("city") == st.get("city") or int(o.get("forwarded") or 0) >= 2:
                orders.remove(o)
                if o.get("type") == "furniture":
                    furn = st.setdefault("furniture", [])
                    furn.append({"name": o["name"], "price": o.get("price", 0), "mood": o.get("mood", 2)})
                    shipped.append({"slot": "路上", "kind": "delivery", "name": o["name"],
                                    "text": f"收到快递：{o['name']}，寄回家了，等她回去摆上", "money": 0})
                else:
                    if o.get("to_food"):
                        food = st.setdefault("food", [])
                        food.append({"name": o["name"], "from": o.get("city", "")})
                        if len(food) > 6:
                            food.pop(0)
                        shipped.append({"slot": "路上", "kind": "delivery", "name": o["name"],
                                        "text": f"收到快递：{o['name']}，给宠物囤的，收进包里了", "money": 0})
                    else:
                        pack = st.setdefault("pack", [])
                        if not any(x.get("name") == o["name"] for x in pack):
                            pack.append({"name": o["name"], "from": o.get("city", ""), "price": o.get("price", 0)})
                            if len(pack) > int(self._c("max_pack")):
                                pack.pop(0)
                        shipped.append({"slot": "路上", "kind": "delivery", "name": o["name"],
                                        "text": f"收到快递：{o['name']}，拆开看了看，挺好的", "money": 0})
            else:
                o["forwarded"] = int(o.get("forwarded") or 0) + 1
                o["eta_day"] = day_no + 1
                shipped.append({"slot": "路上", "kind": "delivery", "name": o["name"],
                                "text": f"快递到了{o.get('city')}，人已经走了，托旅店老板转寄，明天到", "money": 0})
        acts = shipped + acts

        # 晚上住哪（换城就重新找住处）
        if arrived_new:
            self._state["stay"] = {}
        lodging_act, lodge_cost = self._lodging(city)
        acts.append(lodging_act)
        delta -= lodge_cost
        # 手机：拍照、发动态、耗电与充电
        acts += self._phone_day(city, acts)
        # 行动时就提前扒图入库（长期），拍照时直接用库里的，省掉现场联网
        prefetch_targets = []
        if self._c("photo_prefetch", True):
            for a in acts:
                nm = a.get("name") or ""
                if a.get("kind") in ("sight", "nature", "culture") and nm:
                    prefetch_targets.append((nm, "long"))
                elif a.get("kind") == "food" and nm in (city.get("foods") or []):
                    prefetch_targets.append((nm, "long"))
        prefetch_targets = list(dict.fromkeys(prefetch_targets))[:2]
        prefetched = []
        for pname, lv in prefetch_targets:
            try:
                if self._lib_has(city["name"], pname):
                    continue
                akey = f"{city['name']}|{pname}"
                if self._lib_attempt_recent(akey, 6):
                    continue
                is_food = any(a.get("kind") == "food" and a.get("name") == pname for a in acts)
                kw = f"{pname} 美食" if is_food else f"{pname} 风景"
                path, title, site = await self._fetch_image(kw)
                self._lib_mark_attempt(akey)
                if path:
                    stored = self._lib_store(path, title, site, city["name"], pname, "long", kw)
                    if stored:
                        prefetched.append({"path": stored, "title": title or pname, "name": pname})
            except Exception:  # noqa: BLE001
                pass
        # 拍照活动：优先用刚预取的图 / 库里的图（秒回），实在没有才现扒
        photo_acts = [a for a in acts if a.get("kind") == "photo" and not a.get("photo_path")]
        if photo_acts and self._c("auto_photo", True):
            try:
                chosen = prefetched[0] if prefetched else None
                if not chosen:
                    hit = self._lib_find(city=city["name"], level="long")
                    if hit:
                        chosen = {"path": hit["path"], "title": hit.get("title") or hit.get("name") or "",
                                  "name": hit.get("name") or ""}
                if not chosen:
                    path, title, site = await self._fetch_image(f"{city['name']} 风景")
                    if path:
                        stored = self._lib_store(path, title, site, city["name"], city["name"],
                                                 "short", f"{city['name']} 风景")
                        chosen = {"path": stored or path, "title": title or "", "name": city["name"]}
                if chosen:
                    for a in photo_acts:
                        a["photo_path"] = chosen["path"]
                        a["photo_title"] = chosen["title"] or ""
                    await self._send_today_photo(acts)
            except Exception:  # noqa: BLE001
                pass
        # 偶尔丢东西
        if st.get("pack") and random.random() < 0.05:
            item = random.choice(st["pack"])
            st["pack"].remove(item)
            acts.append({"slot": "下午", "kind": "lost", "name": item.get("name", ""),
                         "text": f"在车站发现背包拉链开了，{item.get('name')}不见了", "money": 0})
        elif random.random() < 0.03:
            loss = min(int(float(st.get("budget", 0))), random.randint(20, 120))
            if loss > 0:
                st["budget"] = round(float(st.get("budget", 0)) - loss, 1)
                delta -= loss
                acts.append({"slot": "下午", "kind": "lost", "name": "现金",
                             "text": f"掏口袋发现少了点钱，大概 ¥{loss}，想不起来在哪儿丢的", "money": -loss})
        st["budget"] = round(max(0.0, float(st.get("budget", 0)) + delta), 1)
        st["today"] = acts
        # 回到出发城市时，家里的家具让心情好一点
        if st.get("city") == str(st.get("home") or self._c("home_city") or "无锡"):
            bonus = 2 + sum(int(f.get("mood", 0)) for f in (st.get("furniture") or [])) // 10
            st["mood"] = min(100, int(st.get("mood", 60)) + bonus)
        note = self._summarize(city, acts)
        st["last_note"] = note
        st["diary"].append({"t": int(time.time()), "city": st["city"], "text": note})
        st["diary"] = st["diary"][-120:]

        new_goals = self._check_goals(acts)
        if new_goals and self._c("write_hub"):
            try:
                await self._hub_write(self._goals_summary() or "她的目标更新了", tags=["journey", "goals"])
            except Exception:  # noqa: BLE001
                pass
        if new_goals:
            for g in new_goals:
                acts.append({"slot": "晚上", "kind": "goal", "name": g.get("text"),
                             "text": f"目标达成：{g.get('text')}", "money": 0,
                             "mood": GOAL_REWARD.get(g["level"], 10)})

        if st.get("budget", 0) < float(self._c("daily_cost")):
            st["budget"] = float(self._c("budget"))
            home = str(st.get("home") or self._c("home_city") or "无锡")
            prov = city2 = ""
            for p, c, n in (_COUNTIES or []):
                if n == home:
                    prov, city2 = p, c
                    break
            st.update({"city": home, "province": prov, "city_name": city2})
            st["stay"] = {"city": home, "kind": "home", "name": "家里", "price": 0,
                          "nights": 1, "no_pet": False, "note": "回到自己的地方"}
            st["diary"].append({"t": int(time.time()), "city": home,
                                "text": "钱花完了，先回家歇一阵，攒够路费再出门。"})
            st["diary"] = st["diary"][-120:]
        # 走真实时间：每推进一步，把游标往前挪一个步长
        step = self._step_seconds()
        now = time.time()
        if force:
            st["game_at"] = now
        else:
            base = float(st.get("game_at") or now)
            base += step
            if now - base > step * 8:
                base = now - step
            st["game_at"] = base
        self._save()

        if arrived_new and self._c("write_hub"):
            await self._hub_write(f"她到了{city['name']}旅行（{self._today()}）")
        return note

    async def _hub_write(self, text: str, tags=None):
        try:
            payload = json.dumps({
                "text": text[:200],
                "tags": tags or ["journey", "旅行"],
                "source": "astrbot",
                "source_ref": "journey",
            }).encode("utf-8")
            url = str(self._c("hub_url")).rstrip("/") + "/v1/memories"
            if _HAS_AIOHTTP:
                timeout = aiohttp.ClientTimeout(total=4)
                async with aiohttp.ClientSession(timeout=timeout) as s:
                    await s.post(url, data=payload, headers={"content-type": "application/json"})
            else:
                import urllib.request

                req = urllib.request.Request(url, data=payload, headers={"content-type": "application/json"})
                urllib.request.urlopen(req, timeout=4)
        except Exception:  # noqa: BLE001
            pass

    # ---------------- 注入 ----------------
    @filter.on_llm_request()
    async def inject(self, event: AstrMessageEvent, req):
        if not self._c("inject_enabled"):
            return
        try:
            for _ in range(self._due()):
                await self.advance()
            st = self._state
            city = self._city()
            days = max(1, (int(time.time()) - int(st.get("started_at") or time.time())) // 86400 + 1)
            pack = st.get("pack") or []
            pack_txt = "、".join(p["name"] for p in pack[-5:]) if pack else "还没买什么"
            today = "；".join(a["text"] for a in (st.get("today") or [])) or "今天还没出门"
            sub = ""
            if city["city"]:
                sub = city["province"] if city["city"] == city["province"] else (city["province"] + city["city"])
            where = city["name"] + (f"（{sub}）" if sub else "")
            wf = st.get("weather") or {}
            wtext = ""
            if wf.get("text"):
                wtext = f"现在{where}是{wf.get('text')}" + (f"，{wf.get('temp')}℃" if wf.get("temp") is not None else "") + "。\n"
            season = self._season()
            pf = self._economy(city)
            today_txt = time.strftime("%m月%d日")
            line = (
                f"\n\n[旅行近况]\n"
                f"今天是{today_txt}，{SEASON_NAMES[season]}。" + random.choice(SEASON_LINES[season]) + "\n"
                f"你现在在{where}（第 {st.get('day_index', 1)} 天），这地方物价{self._economy_label(pf)}，已经出门 {days} 天，"
                f"走过 {len(st.get('visited') or [])} 个地方，身上还有 ¥{int(st.get('budget', 0))}。\n"
                f"{wtext}"
                f"今天：{today}\n"
                f"背包里：{pack_txt}\n"
                f"现在饱食度 {int(st.get('hunger', 80))}/100，心情 {int(st.get('mood', 60))}/100，背包里的吃的：{'、'.join(x.get('name','') for x in (st.get('food') or [])[:3]) or '没有了'}\n"
                + (f"网购还有 {len(st.get('orders') or [])} 件在路上。\n" if (st.get("orders") or []) else "")
                + (f"家里已经添了 {len(st.get('furniture') or [])} 件家具。\n" if (st.get("furniture") or []) else "")
                + (f"你现在把家安在{st.get('home')}。\n" if st.get("home") else "")
                + (f"你有一辆{st['vehicle'].get('label','车')}，跑了 {int(st['vehicle'].get('odo',0))} 公里，油/电 {int(st['vehicle'].get('fuel',0))}/100。\n" if st.get("vehicle") else "")
                + (f"你带着一只{st['pet']['breed']}（亲密度 {st['pet'].get('closeness',0)}，饿 {int(st['pet'].get('hunger',0))}）。\n" if st.get("pet") else "")
                + (f"手机电量 {int((st.get('phone') or {}).get('battery', 0))}/100，拍了 {len((st.get('phone') or {}).get('photos') or [])} 张照片。\n" if (st.get("phone") or {}).get("battery") is not None else "")
                + (f"今天的本地热点：{st['hotspot']['text']}（你的看法：{st['hotspot']['opinion']}）。\n" if (st.get("hotspot") or {}).get("text") else "")
                + f"这些都是你自己经历的事，聊到时自然带出来，不用每句都提。"
            )
            sp = getattr(req, "system_prompt", "") or ""
            req.system_prompt = sp + line
        except Exception:  # noqa: BLE001
            logger.warning("[journey] 注入失败", exc_info=True)

    # ---------------- 命令 ----------------
    @filter.command("journey")
    async def cmd(self, event: AstrMessageEvent):
        arg = (getattr(event, "message_str", "") or "").strip()
        for p in ("/journey", "journey"):
            if arg.lower().startswith(p):
                arg = arg[len(p):].strip()
                break
        if arg in ("照片", "photo", "今天拍的照片"):
            city = self._city()
            today = self._state.get("today") or []
            for a in today:
                p = a.get("photo_path")
                if p and os.path.exists(p):
                    yield event.image_result(p)
                    yield event.plain_result(f"「{a.get('photo_title') or '今天的照片'}」")
                    return
            hit = self._lib_find(city=city["name"], level="long") or self._lib_find(hint=city["name"], city=city["name"])
            if hit and os.path.exists(hit.get("path") or ""):
                path, title, site = hit["path"], hit.get("title") or "", hit.get("site") or ""
            else:
                path, title, site = await self._fetch_image(f"{city['name']} 风景")
                if path:
                    self._lib_store(path, title or "", site or "", city["name"], city["name"],
                                    "short", f"{city['name']} 风景")
            if not path:
                yield event.plain_result("这次没拍到合适的图，换个时候再试。")
                return
            yield event.image_result(path)
            if title:
                yield event.plain_result(f"「{title[:40]}」" + (f" · 图源 {site}" if site else ""))
            return

        if arg.startswith("图") or arg.lower().startswith("pic"):
            if arg.startswith("图"):
                kw = arg[1:].strip()
            else:
                kw = arg[3:].strip()
            city = self._city()
            if not kw:
                kw = f"{city['name']} 风景"
            elif kw in ("美食", "吃的", "食物"):
                kw = f"{city['name']} 美食"
            elif kw in ("宠物", "猫", "狗"):
                pet = self._state.get("pet") or {}
                kw = f"{pet.get('breed') or '小猫'} 可爱"
            hit = self._lib_find(hint=kw, city=city["name"]) or self._lib_find(hint=kw)
            path = title = site = ""
            if hit and os.path.exists(hit.get("path") or ""):
                path, title, site = hit["path"], hit.get("title") or "", hit.get("site") or ""
            else:
                yield event.plain_result(f"📷 在{city['name']}拍了张「{kw}」，等下…")
                path, title, site = await self._fetch_image(kw)
                if path:
                    self._lib_store(path, title or "", site or "", city["name"], kw, "short", kw)
            if not path:
                yield event.plain_result("这次没找到合适的图，换个关键词试试：/journey 图 美食")
                return
            ph = self._state.setdefault("phone", {})
            ph.setdefault("photos", []).append({"city": city["name"], "name": kw,
                                                "day": int(self._state.get("day_no", 0)), "source": "ask"})
            c = self._state.setdefault("counters", {})
            c["photo"] = c.get("photo", 0) + 1
            self._save()
            yield event.image_result(path)
            if title:
                yield event.plain_result(f"「{title[:40]}」" + (f" · 图源 {site}" if site else ""))
            return
        if arg.startswith("买车"):
            kind = arg[2:].strip()
            mapping = {"油车": "oil", "汽车": "oil", "电车": "ev", "电动车": "ev",
                       "电驴": "ebike", "电动自行车": "ebike", "摩托": "moto", "摩托车": "moto"}
            key = mapping.get(kind)
            if not key:
                yield event.plain_result("想买哪种？油车 / 电动车 / 电动自行车 / 摩托\n例：/journey 买车 油车")
                return
            if self._state.get("vehicle"):
                yield event.plain_result("她已经有一辆车了，先卖了再买：/journey 卖车")
                return
            spec = VEHICLES[key]
            brands = spec.get("brands") or []
            if brands:
                brand, models, factor = random.choice(brands)
                model = random.choice(models)
                label = f"{brand}{model}"
            else:
                brand = model = ""
                factor = 1.0
                label = spec["label"]
            price = int(random.randint(*spec["price"]) * factor)
            color = random.choice(VEHICLE_COLORS)
            plate = _make_plate()
            budget = float(self._state.get("budget", 0))
            if budget < price:
                yield event.plain_result(f"钱不够买{spec['label']}（¥{price}），还差 ¥{int(price - budget)}。")
                return
            self._state["budget"] = round(budget - price, 1)
            self._state["vehicle"] = {"key": key, "label": label, "brand": brand, "model": model,
                                      "color": color, "plate": plate, "price": price,
                                      "fuel": 100, "odo": 0}
            self._save()
            yield event.plain_result(
                f"🚗 买了辆{color}的{label}，花了 ¥{price}，上了个临牌 {plate}。以后可以自己开：/journey 车")
            return

        if arg in ("车", "vehicle"):
            v = self._state.get("vehicle")
            if not v:
                yield event.plain_result("还没买车。可买：油车 / 电动车 / 电动自行车 / 摩托\n例：/journey 买车 摩托车")
                return
            yield event.plain_result(
                f"🚗 {v.get('label')} · 里程 {int(v.get('odo', 0))} km · 油/电 {int(v.get('fuel', 0))}/100")
            return

        if arg in ("卖车", "sell"):
            v = self._state.get("vehicle")
            if not v:
                yield event.plain_result("没有车可卖。")
                return
            price = int(int(v.get("price", 0)) * 0.55)
            self._state["budget"] = round(float(self._state.get("budget", 0)) + price, 1)
            self._state["vehicle"] = None
            self._save()
            yield event.plain_result(f"把{v.get('label')}卖了 ¥{price}，折了不少价。")
            return

        if arg.startswith(("出发地", "老家", "初始城")):
            name = arg
            for kw in ("出发地", "老家", "初始城"):
                if arg.startswith(kw):
                    name = arg[len(kw):].strip()
                    break
            if not name:
                yield event.plain_result("用法：/journey 出发地 大理（写市名或县名都行）")
                return
            found = None
            for p, c, n in (_COUNTIES or []):
                if name in (n, c, c.replace("市", ""), n.replace("市", "")):
                    found = (p, c, n)
                    break
            if not found:
                yield event.plain_result(f"没找到「{name}」，写市名或县名都行。")
                return
            prov, cityn, county = found
            st = self._state
            st["home"] = county
            if not st.get("visited") or int(st.get("day_no", 0)) == 0:
                st.update({"city": county, "province": prov, "city_name": cityn,
                           "day_index": 1, "stay_days": 1,
                           "stay": {"city": county, "kind": "home", "name": "家里", "price": 0,
                                    "nights": 1, "no_pet": False, "note": "出发前在家"}})
            self._save()
            yield event.plain_result(f"🏠 初始家设在{county}。以后钱花完回这儿，重置也从这里出发。")
            return

        if arg in ("定居", "搬家", "home"):
            st = self._state
            city = st.get("city") or ""
            if not city:
                yield event.plain_result("还没出发。")
                return
            if city == st.get("home"):
                yield event.plain_result(f"家已经安在{city}了。")
                return
            st["home"] = city
            self._save()
            yield event.plain_result(f"🏠 把家安在了{city}。以后钱花完就回这儿，家具也跟着。")
            return

        if arg in ("目标", "goals"):
            st = self._state
            goals = st.get("goals") or []
            done = (st.get("goals_done") or [])[-5:]
            lines = [f"🎯 当前目标（{len(goals)} 个）"]
            for g in goals:
                lv = GOAL_LEVEL_CN.get(g.get("level"), "")
                prog = int(g.get("progress") or 0)
                need = int(g.get("need") or 1)
                bar = "▰" * min(10, int(prog / max(1, need) * 10)) + "▱" * (10 - min(10, int(prog / max(1, need) * 10)))
                lines.append(f"{lv}｜{g.get('text')}  {bar} {prog}/{need}")
            if done:
                lines.append("\n最近完成：")
                for g in done:
                    lines.append(f"✓ {g.get('text')}")
            yield event.plain_result("\n".join(lines))
            return

        if arg in ("宠物", "pet"):
            pet = self._state.get("pet")
            if not pet:
                yield event.plain_result("她还没养宠物。多走走，说不定哪天就捡到一只。")
                return
            days = max(1, int(self._state.get("day_no", 0)) - int(pet.get("since", 0)) + 1)
            yield event.plain_result(
                f"🐾 {pet.get('breed')}（{'猫' if pet.get('kind')=='cat' else '狗' if pet.get('kind')=='dog' else '鸟'}）\n"
                f"陪了 {days} 天 · 亲密度 {pet.get('closeness', 0)}/100 · 饿 {int(pet.get('hunger', 0))}/100\n"
                f"爱吃：{pet.get('food')}"
            )
            return
        if arg in ("手机", "phone"):
            ph = self._state.get("phone") or {}
            sig = "▮" * int(ph.get("signal", 0)) + "▯" * (4 - int(ph.get("signal", 0)))
            yield event.plain_result(
                f"📱 电量 {int(ph.get('battery', 0))}/100 · 信号 {sig}\n"
                f"照片 {len(ph.get('photos') or [])} 张（自己拍 {sum(1 for x in (ph.get('photos') or []) if (x.get('source') or 'self') == 'self')} · 应你要求 {sum(1 for x in (ph.get('photos') or []) if x.get('source') == 'ask')}）· 发过 {len(ph.get('posts') or [])} 条动态"
            )
            return
        if arg in ("日记", "diary"):
            diary = (self._state.get("diary") or [])[-8:]
            if not diary:
                yield event.plain_result("旅行日记还是空的。")
                return
            lines = []
            for d in diary:
                t = time.strftime("%m-%d", time.localtime(d.get("t", 0)))
                lines.append(f"{t} {d.get('city', '')}：{d.get('text', '')}")
            yield event.plain_result("旅行日记：\n" + "\n".join(lines))
            return
        if arg in ("前进", "next"):
            yield event.plain_result(await self.advance(force=True))
            return
        if arg in ("重置", "reset"):
            self._state = self._fresh(home=str(self._state.get("home") or ""))
            self._save()
            yield event.plain_result(f"她回到{self._state['city']}，旅行重新开始。")
            return
        st = self._state
        city = self._city()
        days = max(1, (int(time.time()) - int(st.get("started_at") or time.time())) // 86400 + 1)
        pack = st.get("pack") or []
        _sub = city["province"] if city["city"] == city["province"] else (city["province"] + city["city"])
        yield event.plain_result(
            f"📍 {city['name']}（{_sub}）第 {st.get('day_index', 1)} 天\n"
            f"出门 {days} 天，走过 {len(st.get('visited') or [])} 个地方，钱包 ¥{int(st.get('budget', 0))}\n"
            f"今天：{st.get('last_note') or '还没出门'}\n"
            f"背包：{'、'.join(p['name'] for p in pack[-5:]) or '空'}\n"
            f"命令：/journey 日记 · /journey 前进 · /journey 重置"
        )

    # ---------------- 可视化接口 ----------------
    def _view_state(self) -> dict:
        st = self._state
        city = self._city()
        days = max(1, (int(time.time()) - int(st.get("started_at") or time.time())) // 86400 + 1)
        return {
            "city": city["name"],
            "province": city["province"],
            "cityName": city["city"],
            "dayIndex": st.get("day_index", 1),
            "stayDays": st.get("stay_days", 1),
            "budget": round(float(st.get("budget", 0))),
            "daysOut": days,
            "visited": st.get("visited") or [],
            "pack": st.get("pack") or [],
            "food": st.get("food") or [],
            "hunger": st.get("hunger", 80),
            "mood": st.get("mood", 60),
            "orders": st.get("orders") or [],
            "furniture": st.get("furniture") or [],
            "hotspot": st.get("hotspot") or {},
            "goals": st.get("goals") or [],
            "goalsDone": (st.get("goals_done") or [])[-5:],
            "season": self._season(),
            "economy": self._economy(self._city()),
            "economyLabel": self._economy_label(self._economy(self._city())),
            "dateText": time.strftime("%m月%d日"),
            "opinions": st.get("opinions") or [],
            "pet": st.get("pet"),
            "vehicle": st.get("vehicle"),
            "home": st.get("home") or "",
            "phone": {k: v for k, v in (st.get("phone") or {}).items() if k not in ("posts", "photos")},
            "photos": len((st.get("phone") or {}).get("photos") or []),
            "photosSelf": sum(1 for x in ((st.get("phone") or {}).get("photos") or [])
                              if (x.get("source") or "self") == "self"),
            "photosAsk": sum(1 for x in ((st.get("phone") or {}).get("photos") or [])
                             if x.get("source") == "ask"),
            "postCount": len((st.get("phone") or {}).get("posts") or []),
            "today": st.get("today") or [],
            "stay": st.get("stay") or {},
            "weather": st.get("weather") or {},
            "nextInSec": max(0, int(float(st.get("game_at") or time.time()) + self._step_seconds() - time.time())),
            "timeScale": self._c("time_scale"),
            "lastNote": st.get("last_note") or "",
            "diary": (st.get("diary") or [])[-12:],
        }

    async def page_status(self):
        return json_response({"ok": True, "state": self._view_state()})

    async def page_advance(self):
        msg = await self.advance(force=True)
        return json_response({"ok": True, "message": msg, "state": self._view_state()})

    async def page_reset(self):
        self._state = self._fresh()
        self._save()
        return json_response({"ok": True, "state": self._view_state()})
