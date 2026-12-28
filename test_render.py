import json
import re
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urljoin
from xml.etree import ElementTree as ET

import monitor
from render import BASE, CATEGORIES, RANKINGS, chart, outages, ranked, render_site


class StaticPagesTest(unittest.TestCase):
    def test_incidents_cover_legacy_rows_and_recovery(self):
        samples = [[1, "error", 5], [2, "limited", 35, "HTTP 403"],
                   [3, "ok", 12], [4, "offline", 800, "请求超时"]]
        self.assertEqual(outages(samples), [
            {"start": 4, "end": None, "reasons": ["请求超时"], "count": 1},
            {"start": 1, "end": 3, "reasons": ["异常", "HTTP 403"], "count": 2},
        ])
        self.assertEqual(outages([[1, "ok", 100]]), [])

    def test_missing_days_are_not_zeroes(self):
        graph = chart([(0, 2, "a"), (1, 0, "b"), (4, 9, "c")], 0, 29, 1)
        self.assertEqual(graph["peak"], 9)
        self.assertEqual([len(part) for part in graph["lines"]], [2, 1])

    def test_rankings(self):
        slow = dict(status="ok", total=90, today=4, more=False, ms=200,
                    rates=[dict(rate=1, n=5)])
        fast = dict(slow, total=50, today=40, more=True, ms=95, rates=[dict(rate=1, n=3)])
        down = dict(status="error", ms=2, rates=[dict(rate=0.2, n=5)])
        sites = [down, fast, slow]
        self.assertEqual(ranked(sites, "uptime"), [slow, fast, down])
        self.assertEqual(ranked(sites, "speed"), [fast, slow])
        self.assertEqual(ranked(sites, "updates"), [slow])
        self.assertEqual(ranked(sites, "total"), [slow, fast])

    def test_static_directory(self):
        now = 1798298730
        normal, down = monitor.read_sources()[:2]
        normal.update(status="ok", ms=15, total=220, today=12, more=False,
                      partial=False, categoryTime=now,
                      categories=[dict(id="6", name="国产动漫", parent="0")],
                      daily={"2026-12-26": dict(items=12, time=now, more=False, episodes=3)})
        down.update(status="offline", ms=800, reason="请求超时", categories=[], daily={}, partial=False)
        samples = monitor.update_history({}, [normal, down], now)
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory)
            render_site(output, [normal, down], samples, now)
            home = (output/"index.html").read_text()
            self.assertLess(home.index('id="category"'), home.index('id="search"'))
            for name, values in (("category", ["", "normal", "dark"]),
                                 ("filter", ["", "ok", "limited", "error", "offline"]),
                                 ("sort", ["rate", "order", "ms", "total"])):
                options = re.findall(rf'<input type="radio" name="{name}" value="([^"]*)"( checked)?>', home)
                self.assertEqual(options, [(value, "" if i else " checked") for i, value in enumerate(values)])
            self.assertIn("正常<span>1</span>", home)
            self.assertIn("离线<span>1</span>", home)
            for value in ("normal", "dark"):
                self.assertEqual(home.count(f'data-category="{value}"'), 1)
            icons = {"favicon.ico", "favicon.svg", "apple-touch-icon.png"}
            for asset in icons | {"googlec89f5ce283d7e6b2.html"}:
                self.assertEqual((output/asset).read_bytes(), (Path("web")/asset).read_bytes())
            urls = {e.text for e in ET.parse(output/"sitemap.xml").findall(".//{*}loc")}
            self.assertEqual(len(urls), 3+len(RANKINGS)+len(CATEGORIES))
            self.assertEqual(urls, {urljoin(BASE, str(p.parent.relative_to(output)) + "/")
                                    for p in output.rglob("index.html")})
            for url in urls:
                html = (output/url.removeprefix(BASE)/"index.html").read_text()
                self.assertEqual(html.count("https://www.googletagmanager.com/gtm.js?id=GTM-KBQ2F7HJ"), 1)
                self.assertEqual(html.count("gtag('js', new Date());"), 1)
                self.assertIn(f'rel="canonical" href="{url}"', html)
                self.assertIn(f'property="og:url" content="{url}"', html)
                links = re.findall(r'rel="(?:apple-touch-)?icon" href="([^"]+)"', html)
                self.assertEqual({urljoin(url, link) for link in links}, {BASE + icon for icon in icons})
                if url != BASE:
                    crumbs = json.loads(html.split('type="application/ld+json">')[1].split("</script>")[0])
                    self.assertEqual(crumbs["itemListElement"][-1]["item"], url)
            missing = (output/"404.html").read_text()
            self.assertIn('content="noindex"', missing)
            self.assertIn(f'rel="icon" href="{BASE}favicon.svg"', missing)
            self.assertIn(normal["name"], (output/"category/anime/index.html").read_text())
            self.assertNotIn(down["name"], (output/"category/anime/index.html").read_text())
            detail = (output/"source"/normal["slug"]/"index.html").read_text()
            self.assertIn("3 集", detail)
            self.assertIn("国产动漫", detail)
            self.assertIn("请求超时", (output/"source"/down["slug"]/"index.html").read_text())
