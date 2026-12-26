"""离线单测：不联网、不读真实账号。"""

from __future__ import annotations

import random
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import planner, prompts
from core.parse import parse_thread_list, parse_thread_page
from core.quota import Quota, trip_for
from core.report import push_summary, render_report
from core.store import Store

LIST_HTML = """
<ul>
<li class="j_thread_list clearfix" data-field='{"id":111,"author_name":"alice","reply_num":12}'>
  <a class="j_th_tit " href="/p/111" title="x">第一个帖子标题</a>
</li>
<li class="j_thread_list clearfix" data-field='{"id":222,"author_name":"bob","reply_num":3}'>
  <a class="j_th_tit " href="/p/222">第二个 &amp; 帖子</a>
</li>
</ul>
"""

THREAD_HTML = """
<h1 class="core_title_txt" title="t">主楼标题</h1>
<div class="l_post j_l_post" data-field='{"author":{"user_name":"楼主"}}'>
  <div class="d_post_content j_d_post_content ">第一段<br>第二段 &lt;tag&gt;</div>
  <span class="tail-info">1楼</span>
</div>
<div class="l_post j_l_post" data-field='{"author":{"user_name":"二楼"}}'>
  <div class="d_post_content j_d_post_content ">回复内容</div>
  <span class="tail-info">2楼</span>
</div>
<img class="BDE_Image" src="https://example.com/a.jpg">
"""


class TestPlanner(unittest.TestCase):
    def test_parse_windows(self):
        self.assertEqual(planner.parse_windows("20:00-24:00"), [(1200, 1440)])
        self.assertEqual(planner.parse_windows("12:00-14:00,20:00-22:00"), [(720, 840), (1200, 1320)])
        self.assertEqual(planner.parse_windows("22:00-02:00"), [(1320, 1560)])
        self.assertEqual(planner.parse_windows("garbage"), [])

    def test_plan_respects_gap_and_count(self):
        rng = random.Random(42)
        plan = planner.plan_day(date(2026, 12, 13), [(1200, 1440)], 2, 10, 0.0, rng)
        self.assertEqual(len(plan["wakes"]), 2)
        a, b = [datetime.fromisoformat(x) for x in plan["wakes"]]
        self.assertGreaterEqual(abs((b - a).total_seconds()) / 60, 10)

    def test_plan_skip(self):
        plan = planner.plan_day(date(2026, 12, 13), [(1200, 1440)], 2, 10, 1.0, random.Random(1))
        self.assertTrue(plan["skipped"])
        self.assertEqual(plan["wakes"], [])

    def test_zero_wakes(self):
        plan = planner.plan_day(date(2026, 12, 13), [(1200, 1440)], 0, 10, 0.0, random.Random(1))
        self.assertEqual(plan["wakes"], [])
        self.assertFalse(plan["skipped"])

    def test_due_and_mark(self):
        now = datetime(2026, 12, 13, 21, 0)
        plan = {"date": "2026-12-13", "wakes": ["2026-12-13T20:59"], "index": 0, "skipped": False}
        self.assertEqual(planner.due_wake(plan, now), "2026-12-13T20:59")
        planner.mark_done(plan, "2026-12-13T20:59")
        self.assertIsNone(planner.due_wake(plan, now))

    def test_late_wake_skipped(self):
        now = datetime(2026, 12, 13, 21, 0)
        plan = {"date": "2026-12-13", "wakes": ["2026-12-13T20:00"], "index": 0, "skipped": False}
        self.assertIsNone(planner.due_wake(plan, now))
        self.assertEqual(plan["index"], 1)


class TestQuota(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 13, 10, 0)
        self.q = Quota({}, read_per_hour=2, read_per_day=3)

    def test_read_limits(self):
        self.assertTrue(self.q.can_read(self.now))
        self.q.note_read(self.now)
        self.q.note_read(self.now)
        self.assertFalse(self.q.can_read(self.now))

    def test_breaker(self):
        self.q.trip(self.now, 5)
        self.assertFalse(self.q.can_read(self.now))
        self.assertGreater(self.q.breaker_left(self.now), 0)
        self.assertTrue(self.q.can_read(self.now + timedelta(minutes=6)))

    def test_trip_for(self):
        self.assertEqual(trip_for(1), 5)
        self.assertEqual(trip_for(4), 30)
        self.assertEqual(trip_for(99), 30)


class TestParse(unittest.TestCase):
    def test_thread_list(self):
        items = parse_thread_list(LIST_HTML)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["tid"], "111")
        self.assertEqual(items[0]["title"], "第一个帖子标题")
        self.assertIn("第二个", items[1]["title"])

    def test_thread_page(self):
        data = parse_thread_page(THREAD_HTML)
        self.assertEqual(data["title"], "主楼标题")
        self.assertTrue(data["floors"][0]["content"].startswith("第一段\n第二段"))
        self.assertIn("tag", data["floors"][0]["content"])
        self.assertEqual(data["images"], ["https://example.com/a.jpg"])


class TestPrompts(unittest.TestCase):
    def test_extract_json(self):
        self.assertEqual(prompts.extract_json('```json\n{"a":1}\n```'), {"a": 1})
        self.assertEqual(prompts.extract_json('前言 {"a":{"b":2}} 后记'), {"a": {"b": 2}})
        self.assertEqual(prompts.extract_json("没有 JSON"), {})

    def test_tier_fallback(self):
        self.assertEqual(prompts.normalize_tier(5, "值得看"), "可以看")
        self.assertEqual(prompts.normalize_tier(16, ""), "值得看")
        self.assertEqual(prompts.normalize_tier(2, ""), "不值")


class TestReportStore(unittest.TestCase):
    def test_report_format(self):
        items = [
            {"tid": "9", "forum": "原神", "title": "标题", "score": 15,
             "tier": "值得看", "summary": "概括", "reason": "理由", "url": "u", "topics": ["a"]}
        ]
        text = render_report("2026-12-13", items)
        self.assertIn("### 9", text)
        self.assertIn("值得看", text)
        self.assertTrue(push_summary("2026-12-13", items).startswith("今天在贴吧"))

    def test_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            st = Store(Path(tmp))
            st.write_report("2026-12-13", "# hi")
            self.assertEqual(st.read_report("2026-12-13"), "# hi")
            st.write_diary("owner", "2026-12-13", "信")
            self.assertEqual(st.read_diary("owner", "2026-12-13"), "信")
            st.mark_seen(["1", "2"], "2026-12-13")
            st.save()
            st2 = Store(Path(tmp))
            self.assertTrue(st2.seen_today("1"))
            st2.mark_seen(["3"], "2026-12-13", keep_days=30)
            self.assertIn("3", st2.state["seen"])


if __name__ == "__main__":
    unittest.main()
