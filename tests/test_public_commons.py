# -*- coding: utf-8 -*-
"""Offline Wikimedia adapter tests; never read real user configuration or network."""
import copy
import json
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

with tempfile.TemporaryDirectory(prefix="yonder_commons_test_") as temp:
    root = Path(temp)
    for n in ("data", "wall", "appdata"):
        (root / n).mkdir()
    os.environ["WP_DATA_DIR"] = str(root / "data")
    os.environ["WP_TRIAL_WALL_DIR"] = str(root / "wall")
    os.environ["APPDATA"] = str(root / "appdata")
    os.environ.pop("YONDERLIGHT_COMMONS_CONTACT", None)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import wp_source_commons as C

    def metadata(**changes):
        fields = {"License": "cc-zero", "LicenseShortName": "CC0",
                  "LicenseUrl": "https://creativecommons.org/publicdomain/zero/1.0/",
                  "Copyrighted": "False", "AttributionRequired": "False",
                  "Artist": '<a href="https://commons.wikimedia.org/wiki/User:Example">Jane Example</a>',
                  "Restrictions": ""}
        fields.update(changes)
        return {k: {"value": v} for k, v in fields.items() if v is not None}

    def page(pid=12345, filename="Mountain Lake.jpg", **changes):
        encoded = filename.replace(" ", "_")
        full = "https://upload.wikimedia.org/wikipedia/commons/a/a1/" + encoded
        thumb = "https://upload.wikimedia.org/wikipedia/commons/thumb/a/a1/" + encoded + "/640px-" + encoded
        info = {"width": 5120, "height": 2880, "size": 4 * 1024 * 1024,
                "mime": "image/jpeg", "thumbmime": "image/jpeg", "thumbwidth": 640,
                "thumbheight": 360, "url": full, "thumburl": thumb,
                "descriptionurl": "https://commons.wikimedia.org/wiki/File:" + encoded,
                "extmetadata": metadata()}
        info.update(changes)
        return {"pageid": pid, "ns": 6, "title": "File:" + filename, "imageinfo": [info]}

    def encoded_pages(pages):
        return json.dumps({"query": {"pages": pages}}, ensure_ascii=False).encode("utf-8")

    class CommonsTests(unittest.TestCase):
        def setUp(self):
            self.old_http, self.old_time = C.http_get, C.time.monotonic
            self.old_sleep, self.old_log = C.time.sleep, C.log
            self.now = 10.0
            C.time.monotonic = lambda: self.now
            def sleep(dt):
                self.now += dt
            C.time.sleep = sleep
            C.log = lambda *_a, **_k: None
            self.calls = []
            def no_network(*_a, **_k):
                raise AssertionError("network must be mocked")
            C.http_get = no_network
            with C._STATE_LOCK:
                C._CACHE.clear()
                C._LAST_REQUEST = -1e9
                C._COOLDOWN_UNTIL = 0.0

        def tearDown(self):
            C.http_get, C.time.monotonic = self.old_http, self.old_time
            C.time.sleep, C.log = self.old_sleep, self.old_log

        def mock(self, payload):
            def f(url, **kw):
                self.calls.append((url, kw, self.now))
                return payload
            C.http_get = f

        def test_verified_cc0_and_provenance(self):
            item = C._to_item(page())
            self.assertEqual(item["sid"], "w12345")
            self.assertIs(item["commons_verified"], True)
            self.assertEqual(item["author"], "Jane Example")
            self.assertEqual(item["license_name"], "CC0 1.0")
            self.assertEqual(item["license_url"], C.CC0_URL)
            self.assertIn("Wikimedia Commons", item["source_credit"])
            self.assertIn(item["source_page"], item["source_credit"])
            self.assertNotIn("<", item["source_credit"])
            self.assertEqual(item["wall"], item["full"])
            self.assertEqual(item["desc"], "")
            self.assertNotEqual(item["thumb"], item["full"])

        def test_pd_and_cc0_legacy_metadata_urls(self):
            for url in ("https://creativecommons.org/publicdomain/mark/1.0/",
                        "https://commons.wikimedia.org/wiki/Help:Public_domain"):
                item = C._to_item(page(extmetadata=metadata(License="pd", LicenseShortName="Public domain", LicenseUrl=url)))
                self.assertEqual(item["license_name"], "Public domain")
            item = C._to_item(page(extmetadata=metadata(LicenseUrl="http://creativecommons.org/publicdomain/zero/1.0/deed.en")))
            self.assertEqual(item["license_url"], C.CC0_URL)

        def test_real_2026_cc0_metadata_and_thumbnail_migration(self):
            p = page()
            i = p["imageinfo"][0]
            base_track = "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content="
            i["url"] += base_track + "original"
            i["thumburl"] = i["thumburl"].replace("upload.wikimedia.org", "thumb.wikimedia.org")
            i["thumburl"] = i["thumburl"].replace("640px-", "960px-") + base_track + "thumbnail"
            i["extmetadata"] = metadata(License="cc0", Copyrighted="True",
                                         LicenseUrl="http://creativecommons.org/publicdomain/zero/1.0/deed.en")
            item = C._to_item(p)
            self.assertTrue(item["commons_verified"])
            self.assertEqual(item["license_url"], C.CC0_URL)
            self.assertNotIn("?", item["full"])
            self.assertNotIn("?", item["thumb"])
            self.assertEqual(urlsplit(item["thumb"]).hostname, "thumb.wikimedia.org")
            for bad in (
                i["url"] + "&redirect=evil.invalid",
                i["url"].replace("utm_content=original", "utm_content=thumbnail"),
                i["url"].replace("upload.wikimedia.org", "thumb.wikimedia.org"),
                i["url"].replace("utm_source=commons.wikimedia.org", "utm_source=evil.invalid"),
            ):
                q = copy.deepcopy(p)
                q["imageinfo"][0]["url"] = bad
                self.assertIsNone(C._to_item(q))
            q = copy.deepcopy(p)
            q["imageinfo"][0]["thumburl"] += "&other=bad"
            self.assertIsNone(C._to_item(q))

        def test_reject_unknown_mislabeled_and_attribution_terms(self):
            for m in (
                metadata(LicenseShortName="CC BY 4.0", LicenseUrl="https://creativecommons.org/licenses/by/4.0/"),
                metadata(LicenseShortName="Public domain", LicenseUrl=None),
                metadata(LicenseShortName="CC0", LicenseUrl="https://creativecommons.org/licenses/by/4.0/"),
                metadata(LicenseShortName="CC0", LicenseUrl="https://creativecommons.org.evil.invalid/publicdomain/zero/1.0/"),
                metadata(License="pd", LicenseShortName="Public domain", LicenseUrl=C.PD_URL, Copyrighted="True"),
                metadata(License="cc-by-4.0", Copyrighted="True"), metadata(AttributionRequired="True"),
                metadata(Copyrighted=None), metadata(AttributionRequired=None),
                metadata(Restrictions="Personality rights"), metadata(DeletionReason="Copyright violation"),
                metadata(Artist=None), metadata(Artist="<script>alert(1)</script>"),
                metadata(Artist="Unknown author"), metadata(LicenseUrl="javascript:alert(1)"),
            ):
                self.assertIsNone(C._to_item(page(extmetadata=m)))

        def test_metadata_and_urls_identity_guards(self):
            p = page()
            full = p["imageinfo"][0]["url"]
            thumb = p["imageinfo"][0]["thumburl"]
            source = p["imageinfo"][0]["descriptionurl"]
            for changes in (
                dict(url=full.replace("https://", "http://")),
                dict(url=full.replace("upload.wikimedia.org", "upload.wikimedia.org.evil.invalid")),
                dict(url=full.replace("upload.wikimedia.org", "evil@upload.wikimedia.org")),
                dict(url=full.replace("upload.wikimedia.org", "upload.wikimedia.org:444")),
                dict(url=full.replace("/a1/", "/a1/%2e%2e/")),
                dict(url=full.replace("/a1/", "/a1/%2f")),
                dict(url=full+"?redirect=evil.invalid"),
                dict(url=full+"#fragment"),
                dict(url=full.replace("Mountain_Lake.jpg", "Another.jpg")),
                dict(thumburl=thumb.replace("/a1/", "/a2/")),
                dict(thumburl=thumb.replace("640px-", "9999px-")),
                dict(thumburl=thumb.replace("640px-Mountain_Lake.jpg", "640px-another.jpg")),
                dict(descriptionurl=source.replace("commons.wikimedia.org", "evil.invalid")),
                dict(descriptionurl=source.replace("Mountain_Lake.jpg", "Other.jpg")),
                dict(descriptionurl=None), dict(thumburl=None),
                dict(mime="image/svg+xml"), dict(thumbmime="image/svg+xml"),
                dict(mime=[]), dict(thumbmime={}),
                dict(size=51*1024*1024), dict(width=20000, height=20000),
                dict(width=1280), dict(width=1920, height=2200), dict(thumbwidth=2000),
                dict(width=True), dict(height=0), dict(size=-1),
            ):
                self.assertIsNone(C._to_item(page(**changes)), changes)
            # No cross-provider collision, pageid cannot become a malformed SID.
            self.assertIsNone(C._to_item(page(pid="x123")))
            self.assertIsNone(C._to_item(page(pid=True)))
            self.assertEqual(C._to_item(page(pid=987654321))["sid"], "w987654321")

        def test_bounded_query_cache_and_source_identity(self):
            self.mock(encoded_pages([page(), page(), page(98765, "Mountain Cedar.jpg"),
                                     page(10, "Restricted.jpg", extmetadata=metadata(Restrictions="warning"))]))
            items = C.commons_search("mountain", 30, 1)
            self.assertEqual([x["sid"] for x in items], ["w12345", "w98765"])
            self.assertEqual(len(self.calls), 1)
            url, opts, _ = self.calls[0]
            u = urlsplit(url)
            self.assertEqual((u.scheme, u.hostname, u.path), ("https", "commons.wikimedia.org", "/w/api.php"))
            params = parse_qs(u.query)
            self.assertEqual(params["maxlag"], ["5"])
            self.assertIn('incategory:"CC-Zero"', params["gsrsearch"][0])
            self.assertIn("mountain", params["gsrsearch"][0])
            self.assertEqual(opts["retries"], 0)
            self.assertEqual(opts["_dns_retry"], 0)
            self.assertTrue(opts["headers"]["User-Agent"].startswith("Yonderlight/"))
            self.assertEqual(C.commons_search("mountain", 1, 1)[0]["sid"], "w12345")
            items[0]["license_url"] = "bad"
            self.assertEqual(C.commons_search("mountain", 1, 1)[0]["license_url"], C.CC0_URL)
            self.assertEqual(len(self.calls), 1)
            C.commons_search("forest", 30, 90000)
            self.assertEqual(len(self.calls), 2)
            self.assertGreaterEqual(self.calls[1][2] - self.calls[0][2], C._MIN_INTERVAL)
            self.assertEqual(parse_qs(urlsplit(self.calls[1][0]).query)["gsroffset"], [str((C._MAX_PAGE-1)*C._FETCH_LIMIT)])
            for query in ("file:///Users/private/picture.jpg", "Z:\\picture.jpg", "user@example.invalid", "https://example.invalid/path"):
                self.assertEqual(C.commons_search(query), [])
            self.assertEqual(len(self.calls), 2)

        def test_api_error_and_rate_limit_no_repeated_requests(self):
            def fail(url, **kw):
                self.calls.append((url, kw, self.now))
                raise HTTPError(url, 429, "Too Many Requests", {"Retry-After": "120"}, io.BytesIO(b""))
            C.http_get = fail
            self.assertEqual(C.commons_search("mountain"), [])
            self.assertEqual(C.commons_status(), "冷却中")
            self.assertEqual(C.commons_search("forest"), [])
            self.assertEqual(len(self.calls), 1)
            self.assertEqual(len(C._CACHE), 0)
            self.now += 121
            self.mock(encoded_pages([page()]))
            self.assertEqual(C.commons_search("mountain")[0]["sid"], "w12345")
            self.assertEqual(C.commons_status(), "就绪")

        def test_malformed_and_oversized_json_fails_closed(self):
            for bad in (b"{" , b'{"error":{"code":"maxlag"}}', b'{"query":{"pages":{}}}', b"x"*(C._MAX_JSON+1)):
                self.mock(bad)
                self.assertEqual(C.commons_search("mountain"), [])
                self.assertEqual(C.commons_status(), "冷却中")
                self.assertEqual(len(C._CACHE), 0)
                self.now += 301

        def test_curated_direct_metadata_only_and_keyword_error(self):
            first, second, third = [title[5:] for title in C._CURATED_TITLES[:3]]
            self.mock(encoded_pages([page(2, second), page(99, "Unexpected.jpg"),
                                     page(1, first), page(3, third, extmetadata=metadata(AttributionRequired="true"))]))
            result = C.commons_search("", n=1)
            self.assertEqual([item["sid"] for item in result], ["w1"])
            self.assertEqual([item["sid"] for item in C.commons_search("", n=1, page=2)], ["w2"])
            self.assertEqual(C.commons_random(1, exclude={"w1"})[0]["sid"], "w2")
            self.assertEqual(len(self.calls), 1)
            params = parse_qs(urlsplit(self.calls[0][0]).query)
            self.assertEqual(params["titles"][0].split("|"), list(C._CURATED_TITLES))
            self.assertNotIn("generator", params)
            self.assertNotIn("gsrsearch", params)
            self.mock(b'{"error":{"code":"cirrussearch-too-busy-error"}}')
            self.assertEqual(C.commons_search("mountain"), [])
            self.assertEqual(C.commons_search("mountain"), [])
            self.assertEqual(len(self.calls), 2)
            # Cached validated items may still be shown for explicit browse,
            # but no request is sent during cooldown and no search is substituted.
            self.assertEqual(C.commons_random(1)[0]["commons_verified"], True)
            self.assertEqual(len(self.calls), 2)

        def test_random_prefers_unseen_and_returns_new_dicts(self):
            old = C._request_catalog
            try:
                C._request_catalog = lambda *_a, **_kw: [C._to_item(page(1)), C._to_item(page(2))]
                self.assertEqual(C.commons_random(1, exclude={"w1"})[0]["sid"], "w2")
            finally:
                C._request_catalog = old

    if __name__ == "__main__":
        unittest.main(verbosity=2)
