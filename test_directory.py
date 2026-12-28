import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import directory
import monitor

SITE = directory.read_sources()[0]


class DirectoryTest(unittest.TestCase):
    def setUp(self):
        output = patch("directory.print")
        output.start()
        self.addCleanup(output.stop)

    def test_oidc_and_minimal_payload(self):
        endpoint = "https://example.org/api/v1/monitor/sources"
        env = {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://example.org/id?x=1",
               "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request"}
        with patch.dict("os.environ", env), patch("directory.authenticated_json",
                side_effect=[{"value": "identity"}, {"sources": [SITE]}]) as get:
            self.assertEqual(directory.fetch_directory(endpoint), [SITE])
            self.assertIn("audience=urn%3Avod-monitor%3Amonitor%3Asources%3Aread", get.call_args_list[0].args[0])
            get.assert_called_with(endpoint, "identity")

    def test_fail_closed_and_cache(self):
        with tempfile.TemporaryDirectory() as folder, patch("directory.CACHE", Path(folder, "cache")), \
                patch("directory.fetch_directory", side_effect=TimeoutError):
            with self.assertRaises(SystemExit):
                directory.select_sources("live", None)
            directory.CACHE.write_text(json.dumps([SITE]))
            self.assertEqual(directory.select_sources("live", None), [SITE])

    def test_preview_is_exact(self):
        original = directory.read_sources()
        self.assertEqual(len(original), 89)
        approved = [dict(s, intro="", sort_order=i*10) for i, s in enumerate(original, 1)]
        with patch("directory.fetch_directory", return_value=approved):
            self.assertEqual(directory.select_sources(None, "test"), approved)
        with patch("directory.fetch_directory", return_value=[dict(SITE, name="private")]), \
                patch("directory.CACHE", Path("absent.json")):
            self.assertEqual(directory.select_sources(None, "test"), original)

    def test_legacy_directory_and_explicit_category(self):
        legacy = dict(SITE)
        legacy.pop("video_category")
        self.assertEqual(directory.validate([legacy])[0]["video_category"], "dark")
        self.assertEqual(directory.validate([dict(SITE, video_category="normal")])[0]["video_category"], "normal")
        with self.assertRaises(ValueError):
            directory.validate([dict(SITE, video_category="other")])

    def test_reject_entire_invalid_directory(self):
        for rows in [[], [SITE, SITE], [dict(SITE, slug="../path")], [dict(SITE, extra="x")],
                     [dict(SITE, tags="bad")], [dict(SITE, api="http://127.0.0.1/api.php")],
                     [dict(SITE, api=SITE["api"] + "?secret")], [dict(SITE, api="https://a@host.net/api.php")]]:
            with self.assertRaises(ValueError):
                directory.validate(rows)

    def test_alternate_endpoints_are_exact(self):
        for api in ("https://api.xinlangapi.com/xinlangapi.php/provide/vod",
                    "https://api.juliang.live/api/provide/vod/",
                    "https://api.1080zyku.com/inc/api_mac10.php"):
            self.assertTrue(directory.API.fullmatch(api))
            self.assertFalse(directory.API.fullmatch(api + "?x=1"))
            self.assertFalse(directory.API.fullmatch(api.replace("https:", "http:")))
            self.assertFalse(directory.API.fullmatch(api.replace("api.", "other.", 1)))

    def test_no_private_dns_or_redirects(self):
        with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("127.0.0.1", 80))]), \
                patch("socket.create_connection") as connect:
            with self.assertRaises(ValueError):
                directory.public_connection("example.org", False)
            connect.assert_not_called()
        redirect = Mock(status=302)
        redirect.getheader.return_value = "http://169.254.169.254/api.php"
        with patch("monitor.public_connection") as connect:
            connect.return_value.getresponse.return_value = redirect
            with self.assertRaises(ValueError):
                monitor.fetch(SITE["api"])
            self.assertEqual(connect.call_count, 1)
        with patch("directory.public_connection") as connect:
            connect.return_value.getresponse.return_value = redirect
            with self.assertRaises(directory.HTTPException):
                directory.authenticated_json("https://example.org/service", "test")
            self.assertEqual(connect.call_count, 1)

    def test_pinned_destination(self):
        with patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", ("8.8.8.8", 443))]), \
                patch("socket.create_connection") as connect, patch("ssl.create_default_context") as tls:
            conn = directory.public_connection("example.org", True)
            connect.assert_called_once_with(("8.8.8.8", 443), timeout=10)
            tls.return_value.wrap_socket.assert_called_once_with(connect.return_value, server_hostname="example.org")
            conn.close()
