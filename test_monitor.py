import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import monitor

API = "https://example.org/api"
SOURCE = {"name": "示例", "api": API, "tags": ["JSON"]}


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
            row = {**SOURCE, "name": "</script><script>bad", "status": "ok", "ms": 80}
            monitor.build([row], monitor.update_history({}, [row], 100), 100)
            page = Path(tmp, "index.html").read_text()
            self.assertNotIn(row["name"], page)
            self.assertNotIn("{{", page)
            self.assertNotIn("/* DATA */", page)
            self.assertEqual(json.loads(Path(tmp, "latest.json").read_text())["sites"], [row])
