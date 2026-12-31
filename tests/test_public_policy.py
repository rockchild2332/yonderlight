"""Public network/privacy boundary. Standalone; no live requests or personal data."""
import io
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.request import Request
from urllib.parse import urlencode

_DATA = tempfile.TemporaryDirectory(prefix="yonder_policy_")
os.environ["WP_DATA_DIR"] = _DATA.name
os.environ["WP_IMPORT_LEGACY"] = "1"  # must be ignored by public edition
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import wp_const
import wp_net
import wp_caption_source
import wp_translate
from wp_public_policy import (API_LIMIT, MEDIA_LIMIT, PublicTransportBlocked,
                              public_headers, require_public_url, public_redirect,
                              public_response_limit, is_local_path)

API = "https://commons.wikimedia.org/w/api.php?action=query&format=json"
MEDIA = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Forest.jpg"
THUMB = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Forest.png/640px-Forest.png"
THUMB_CDN = THUMB.replace("upload.wikimedia.org", "thumb.wikimedia.org")
BAD_URLS = (
    "http://commons.wikimedia.org/w/api.php?action=query",
    "HTTPS://commons.wikimedia.org/w/api.php?action=query",
    " https://commons.wikimedia.org/w/api.php?action=query",
    "https://commons.wikimedia.org.evil.example/w/api.php?action=query",
    "https://commons.wikimedia.org@evil.example/w/api.php?action=query",
    "https://evil.example@commons.wikimedia.org/w/api.php?action=query",
    "https://commons.wikimedia.org:444/w/api.php?action=query",
    "https://commons.wikimedia.org:0443/w/api.php?action=query",
    "https://commons.wikimedia.org./w/api.php?action=query",
    "https://commons.wikimedia.org/w/index.php?action=query",
    "https://commons.wikimedia.org/w/api.php?action=edit",
    "https://commons.wikimedia.org/w/api.php?action=query&action=edit",
    "https://commons.wikimedia.org/w/api.php?action=query&meta=userinfo",
    "https://commons.wikimedia.org/w/api.php?action=query#fragment",
    "https://commons.wikimedia.org/w/api.php?action=query\n",
    "https://upload.wikimedia.org/wikipedia/other/a/ab/image.jpg",
    "https://upload.wikimedia.org/wikipedia/commons/a/ab/%2e%2e",
    "https://upload.wikimedia.org/wikipedia/commons/a/ab/Forest.jpg?other=x",
    "https://upload.wikimedia.org/wikipedia/commons/a/ab/image.svg",
    "https://upload.wikimedia.org/wikipedia/commons/a/ab/a%2fb.jpg",
    "https://thumb.wikimedia.org/wikipedia/commons/a/ab/Forest.png",
    "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Forest.png/foo.png",
    "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Forest.png/640px-Other.png",
    "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Icon.svg/640px-Icon.svg.png",
    "https://thumb.wikimedia.org/w/api.php?action=query",
    "http://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Forest.png/640px-Forest.png",
    THUMB_CDN + "?utm_source=commons.wikimedia.org",
    THUMB_CDN.replace("thumb.wikimedia.org", "thumb.wikimedia.org.evil.example"),
    "https://api.unsplash.com/photos",
    "https://www.bing.com/HPImageArchive.aspx",
    "https://picsum.photos/1920/1080",
    "https://api.pexels.com/v1/search",
    "https://www.skypixel.com/",
    "https://dict.youdao.com/jsonapi?q=hello",
    "https://api.mymemory.translated.net/get?q=hello",
    "https://evil.example/image.jpg",
    "file://server/share/image.jpg",
    "//server/share/image.jpg",
    r"\\server\share\image.jpg",
    r"\/server/share/image.jpg",
)

class PolicyTest(unittest.TestCase):

    def test_url_boundary(self):
        for url in (API, MEDIA, THUMB, THUMB_CDN, API.replace(".org/", ".org:443/")):
            with self.subTest(url=url):
                self.assertTrue(require_public_url(url))
        for url in BAD_URLS:
            with self.subTest(url=url):
                with self.assertRaises(PublicTransportBlocked):
                    require_public_url(url)

    def test_bounded_direct_file_titles(self):
        endpoint = "https://commons.wikimedia.org/w/api.php?"
        def direct(titles, **extra):
            return endpoint + urlencode({"action": "query", "format": "json",
                                         "prop": "imageinfo", "titles": titles, **extra})
        valid = direct("File:Forest.jpg|File:Lake (dawn).png", formatversion=2,
                       iiprop="url|size|mime|thumbmime|extmetadata", iiurlwidth=640)
        boundary = direct("|".join("File:Image_%d.jpg" % i for i in range(20)))
        self.assertEqual(public_response_limit(valid), API_LIMIT)
        self.assertTrue(require_public_url(boundary))
        invalid = (
            direct("File:Forest.jpg", generator="search"),
            direct("File:Forest.jpg", gsrsearch="forest"),
            direct("File:Forest.jpg", gsrnamespace=6),
            direct("File:Forest.jpg", action="edit"),
            direct("File:Forest.jpg", prop="revisions"),
            direct("File:Forest.jpg", format="xml"),
            endpoint + urlencode({"action":"query","format":"json","titles":"File:Forest.jpg"}),
            direct("File:Forest.jpg|File:Forest.jpg"),
            direct("File:Forest.jpg|Category:Forests"),
            direct("File:Forest.jpg|"),
            direct("File:Forest.svg"),
            direct("File:../Forest.jpg"),
            direct("File:Forest\n.jpg"),
            direct("File:Forest%2f.jpg"),
            direct("File:https://other.example/Forest.jpg"),
            direct("File:Forest.jpg|File:" + "a" * 251 + ".jpg"),
            direct("|".join("File:Image_%d.jpg" % i for i in range(21))),
            valid + "&titles=File%3AOther.jpg",
        )
        with patch.object(wp_net, "_fetch_channels") as fetch, \
             patch.object(wp_net, "refresh_proxy") as proxy:
            for url in invalid:
                with self.subTest(url=url):
                    with self.assertRaises(PublicTransportBlocked):
                        wp_net.http_get(url)
            fetch.assert_not_called()
            proxy.assert_not_called()

    def test_blocked_urls_before_any_io_or_learning(self):
        with patch.object(wp_net, "_fetch_channels") as fetch, \
             patch.object(wp_net, "refresh_proxy") as proxy, \
             patch.object(wp_net.os.path, "isfile") as filesystem, \
             patch.object(wp_net._POLICY, "needs_learn") as learn:
            for url in BAD_URLS:
                with self.subTest(url=url):
                    with self.assertRaises(PublicTransportBlocked):
                        wp_net.http_get(url)
            fetch.assert_not_called()
            proxy.assert_not_called()
            filesystem.assert_not_called()
            learn.assert_not_called()

    def test_local_and_commons_paths(self):
        local = Path(_DATA.name) / "wallpaper.jpg"
        local.write_bytes(b"local image data")
        with patch.object(wp_net, "refresh_proxy") as proxy:
            self.assertEqual(wp_net.http_get(str(local)), b"local image data")
        proxy.assert_not_called()
        self.assertTrue(is_local_path(r"C:\Pictures\wall.jpg"))
        with patch.object(wp_net, "_PROXY_OVERRIDE", "DIRECT"), \
             patch.object(wp_net, "_fetch_channels", return_value=b"approved") as fetch:
            self.assertEqual(wp_net.http_get(API), b"approved")
            self.assertEqual(fetch.call_args.args[0], API)

    def test_redirect_guard_both_http_paths(self):
        self.assertEqual(public_redirect(API, "/w/api.php?format=json&action=query"),
                         "https://commons.wikimedia.org/w/api.php?format=json&action=query")
        media_percent = MEDIA.replace("Forest", "%46orest")
        self.assertEqual(public_redirect(MEDIA, media_percent), media_percent)
        self.assertEqual(public_redirect(THUMB, THUMB), THUMB)
        self.assertEqual(public_redirect(THUMB_CDN, THUMB_CDN), THUMB_CDN)
        cases = (
            (API, MEDIA),
            (MEDIA, API),
            (MEDIA, MEDIA.replace("Forest", "Different")),
            (MEDIA, THUMB),
            (THUMB, THUMB_CDN),
            (THUMB_CDN, THUMB),
            (THUMB_CDN, THUMB_CDN.replace("640px", "1280px")),
            (THUMB, THUMB.replace("640px", "1280px")),
            (MEDIA, "https://upload.wikimedia.org/wikipedia%2fcommons/a/ab/Forest.jpg"),
            (API, "/w/api.php?action=query"),
            (API, API + "&gsrsearch=another"),
            (API, "https://evil.example/escape.jpg"),
        )
        handler = wp_net._StripAuthOnCrossHost()
        for initial, dest in cases:
            with self.subTest(initial=initial, dest=dest):
                with self.assertRaises(PublicTransportBlocked):
                    public_redirect(initial, dest)
                response = Mock()
                response.status, response.will_close = 302, True
                response.getheader.return_value = dest
                conn = Mock()
                conn.getresponse.return_value = response
                with patch.object(wp_net, "_pool_acquire", return_value=(conn, False)) as acquire, \
                     patch.object(wp_net, "_read_bounded", return_value=b""):
                    with self.assertRaises(PublicTransportBlocked):
                        wp_net._pool_get(initial, {}, None, 1)
                self.assertEqual(acquire.call_count, 1)
                conn.request.assert_called_once()
                with self.assertRaises(PublicTransportBlocked):
                    handler.http_error_302(Request(initial), Mock(), 302, "Found",
                                           {"location": dest})
                with self.assertRaises(PublicTransportBlocked):
                    handler.redirect_request(Request(initial), None, 302, "Found", {}, dest)

        for raw in ("https://evil.example/x", "//upload.wikimedia.org/wikipedia/commons/a/ab/x.jpg",
                    " https://commons.wikimedia.org/w/api.php?action=query",
                    "HTTPS://commons.wikimedia.org/w/api.php?action=query",
                    "https:///w/api.php?action=query", "https://"):
            with self.subTest(raw=raw):
                with self.assertRaises(PublicTransportBlocked):
                    handler.http_error_302(Request(API), Mock(), 302, "Found", {"location": raw})
        request = handler.redirect_request(Request(MEDIA), None, 302, "Found", {}, media_percent)
        self.assertEqual(request.full_url, media_percent)

    def test_urllib_direct_opener_never_touches_transport_for_disallowed(self):
        opener = wp_net._opener_for(None)
        with patch("http.client.HTTPSConnection", side_effect=AssertionError("unexpected I/O")), \
             patch("http.client.HTTPConnection", side_effect=AssertionError("unexpected I/O")):
            for url in ("https://evil.example/x", "file:///C:/Windows/win.ini"):
                with self.assertRaises(PublicTransportBlocked):
                    opener.open(url)
        with self.assertRaises(PublicTransportBlocked):
            wp_net._new_conn((None, "https", "evil.example", 443), 1)

    def test_limit_and_safe_headers(self):
        self.assertEqual(public_response_limit(API), API_LIMIT)
        self.assertEqual(public_response_limit(MEDIA), MEDIA_LIMIT)
        self.assertEqual(public_response_limit(THUMB_CDN), MEDIA_LIMIT)
        self.assertIn("https://github.com/rockchild2332/yonderlight", wp_const.UA)
        resp = Mock()
        resp.headers = {"Content-Length": str(API_LIMIT + 1)}
        with self.assertRaises(wp_net._ResponseLimitError):
            wp_net._read_bounded(resp, float("inf"), max_bytes=API_LIMIT)
        resp.read.assert_not_called()
        self.assertEqual(public_headers("UA", {"Authorization": "secret", "X-Private": "secret",
            "Cookie": "secret", "Host": "evil.example", "Referer": "secret",
            "Accept": "application/json", "User-Agent": "Yonderlight"}), 
            {"User-Agent": "Yonderlight", "Accept": "application/json"})

    def test_proxy_detection_does_not_probe_and_legacy_online_disabled(self):
        with patch.dict(os.environ, {"HTTP_PROXY": "127.0.0.1:8080"}, clear=True), \
             patch.object(socket, "create_connection", side_effect=AssertionError("port probe")):
            self.assertEqual(wp_net._detect_proxy(), {"https": "http://127.0.0.1:8080",
                                                       "http": "http://127.0.0.1:8080"})
        with patch.object(wp_net, "http_get", side_effect=AssertionError("external request")), \
             patch("urllib.request.build_opener", side_effect=AssertionError("external request")):
            self.assertEqual(wp_caption_source.fetch_phrase("https://unsplash.com/photos/ABCDEFGHIJK"), "")
            self.assertEqual(wp_caption_source.Resolver().lookup("https://unsplash.com/photos/ABCDEFGHIJK"), "")
            self.assertFalse(wp_caption_source.request_photo_phrase("https://unsplash.com/photos/ABCDEFGHIJK", None, Mock()))
            self.assertEqual(wp_translate.en_via_translate_api("未知"), "")
            self.assertEqual(wp_translate.translate_caption("a landscape", "zh"), "")
            self.assertEqual(wp_translate._theme_en_query("雪山"), "snow mountain")
            self.assertEqual(wp_translate._theme_en_query("未知词"), "未知词")

    def test_public_data_isolation(self):
        self.assertTrue(wp_const.PUBLIC_EDITION)
        self.assertEqual(wp_const.APP_NAME, "YonderlightPublic")
        self.assertEqual(wp_const.APP_USER_MODEL_ID, "Echo.Yonderlight.Public")
        self.assertEqual(wp_const.DATA_DIR, _DATA.name)
        self.assertEqual(wp_const.LEGACY_DATA_DIR, "")
        with patch("os.path.isdir", side_effect=AssertionError("legacy migration attempted")):
            self.assertIsNone(wp_const._migrate_legacy_data())
        self.assertEqual(Path(wp_const.default_wall_dir()).name, wp_const.APP_NAME)
        self.assertEqual(Path(wp_const._DATA_DIR_FALLBACK).name,
                         wp_const.APP_NAME if wp_const.IS_MAC else "public_data")

if __name__ == "__main__":
    unittest.main(verbosity=2)
