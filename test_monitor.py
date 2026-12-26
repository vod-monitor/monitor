import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import monitor

API = "https://example.org/api"
SOURCE = {"slug": "sample", "name": "示例", "api": API, "tags": ["JSON"]}


def entry(day):
    return {"vod_id": 1, "vod_name": "example", "vod_time": day + " 00:01:00"}


class MonitorTest(unittest.TestCase):
    def test_directory(self):
        for source in monitor.read_sources():
            self.assertIsInstance(source["tags"], list)

    def test_bad_response(self):
        for data in [None, [], {"code": 0}, {"list": []}, {"list": [{}]}]:
            self.assertEqual(monitor.parse_list(data, "2026-01-01")["status"], "error")

    def test_date_window(self):
        now = datetime(2026, 1, 2, 14, 17, tzinfo=monitor.CST)
        today = entry("2026-01-02")
        yesterday = entry("2026-01-01")
        result = monitor.parse_list({"list": [today, today], "total": "180"}, "2026-01-02")
        self.assertTrue(result["more"])
        pages = [{"pagecount": 2, "total": 4, "list": [today, today]},
                 {"page": 2, "total": 4, "list": [today, yesterday]}]
        with patch("monitor.fetch", side_effect=pages) as fetch:
            monitor.count_today(API, now, result)
            fetch.assert_called_with(API, 2, 15)
        self.assertEqual(result, {"status": "ok", "total": 180, "today": 3, "more": False})

    def test_optional_request_failure(self):
        today = datetime.now(monitor.CST).date().isoformat()
        with patch("monitor.fetch", side_effect=[{"list": [entry(today)], "total": 9}, TimeoutError()]):
            result = monitor.probe(SOURCE)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["more"])
        self.assertNotIn("vod_name", json.dumps(result))

    def test_failures(self):
        for exc, status in [(HTTPError(API, 403, "denied", {}, None), "limited"),
                            (HTTPError(API, 502, "bad gateway", {}, None), "error"),
                            (ValueError(), "error"), (TimeoutError(), "offline")]:
            with patch("monitor.fetch", side_effect=exc):
                self.assertEqual(monitor.probe(SOURCE)["status"], status)

    def test_history(self):
        now = 10_000_000
        previous = {API: [[now - 30*86400, "ok", 4], [now-3600, "offline", 10]], "removed": []}
        new = monitor.update_history(previous, [{**SOURCE, "status": "ok", "ms": 2}], now)
        self.assertEqual(new, {API: [[now-3600, "offline", 10], [now, "ok", 2]]})

    def test_static_output(self):
        with tempfile.TemporaryDirectory() as tmp, patch("monitor.OUTPUT", Path(tmp)):
            row = {**SOURCE, "name": "</script><script>bad", "status": "ok", "ms": 80,
                   "daily": {}, "partial": False, "categories": []}
            monitor.build([row], monitor.update_history({}, [row], 100), 100)
            page = Path(tmp, "index.html").read_text()
            self.assertNotIn(row["name"], page)
            self.assertNotIn("{{", page)
            self.assertIn('href="./source/sample/"', page)
            detail = Path(tmp, "source/sample/index.html").read_text()
            self.assertNotIn(row["name"], detail)
            self.assertNotIn("<built-in", detail)
            self.assertIn("icon-tabler-copy", detail)
            self.assertEqual(json.loads(Path(tmp, "latest.json").read_text())["sites"], [dict(row, uptime30=100)])


class DailyUpdatesTest(unittest.TestCase):
    def setUp(self):
        self.state = {}

    def sample(self, day, *remarks, classes=None):
        now = datetime.fromisoformat(day + "T12:00:00+08:00")
        items = [{**entry(day), "vod_id": i + 1, "vod_remarks": note, "type_id": 5}
                 for i, note in enumerate(remarks)]
        data = {"list": items, "class": classes, "total": len(items)}
        monitor.collect_updates(API, data, monitor.parse_list(data, day), self.state, now)
        return self.state["daily"][day]

    def test_episode_baseline_and_daily_delta(self):
        first = self.sample("2026-01-01", "更新至第08集", "第1集", "更新至第20260101期")
        self.assertNotIn("episodes", first)
        self.sample("2026-01-01", "第10集", "更新至2集", "已完结")
        self.sample("2026-01-01", "第10集", "更新至2集", "全12集")
        self.assertEqual((first["items"], first["episodes"]), (3, 3))
        self.sample("2026-01-01", "第9集", "第2集", "第3期")
        second = self.sample("2026-01-02", "第11集完结", "已完结", "第4期")
        self.assertEqual(second["episodes"], 1)
        self.assertEqual(first["episodes"], 3)
        self.assertNotIn("vod_name", json.dumps(self.state))

    def test_partial_category_replaced_by_directory(self):
        self.sample("2026-01-01", "已完结")
        self.assertTrue(self.state["partial"])
        self.assertEqual(self.state["categories"][0]["name"], "分类 #5")
        classes = [{"type_id": 2, "type_name": "剧集"},
                   {"type_id": 5, "type_pid": 2, "type_name": "国产剧"}]
        self.sample("2026-01-02", "第2集", classes=classes + [classes[-1]])
        self.assertFalse(self.state["partial"])
        self.assertEqual(len(self.state["categories"]), 2)
        self.assertEqual(self.state["categories"][1]["parent"], "2")
        self.sample("2026-01-03", "第3集")
        self.assertEqual(self.state["categories"][1]["name"], "国产剧")

    def test_midnight_tail(self):
        today = entry("2026-01-02")
        yesterday = entry("2026-01-01")
        result = monitor.parse_list({"total": 20, "list": [today, today]}, "2026-01-02")
        pages = [{"page": 1, "pagecount": 3, "total": 5, "list": [today, today]},
                 {"page": 3, "total": 5, "list": [yesterday]},
                 {"page": 2, "total": 5, "list": [today, yesterday]}]
        with patch("monitor.fetch", side_effect=pages):
            monitor.count_today(API, datetime(2026, 1, 2, 23, 17, tzinfo=monitor.CST), result)
        self.assertEqual((result["today"], result["more"]), (3, False))

    def test_expiry_and_outage(self):
        self.sample("2020-01-01", "第5集", classes=[{"type_id": 1, "type_name": "电影"}])
        with patch("monitor.fetch", side_effect=TimeoutError()):
            site = monitor.probe(SOURCE, self.state)
        self.assertEqual(site["status"], "offline")
        self.assertEqual(site["categories"][0]["name"], "电影")
        self.assertFalse(site["daily"])
        self.assertFalse(self.state["progress"])
        self.assertNotIn("progress", site)

    def test_paginated_updates(self):
        day = "2026-01-01"
        self.sample(day, "第5集", "第10集")
        pages = [{"page": i, "pagecount": 2, "total": 2,
                  "list": [{**entry(day), "vod_id": i, "vod_remarks": note}]}
                 for i, note in enumerate(["第6集", "第12集"], 1)]
        self.state["since"] = day
        with patch("monitor.fetch", return_value=pages[1]):
            monitor.collect_updates(API, pages[0], monitor.parse_list(pages[0], day),
                                    self.state, datetime(2026, 1, 1, 14, tzinfo=monitor.CST))
        self.assertEqual(self.state["daily"][day]["episodes"], 3)
