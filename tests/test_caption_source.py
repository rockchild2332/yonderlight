"""Offline source/caption integration. No display, credentials or production data."""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_TD = tempfile.TemporaryDirectory(prefix="echo_caption_source_")
os.environ["WP_DATA_DIR"] = os.environ["APPDATA"] = _TD.name
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import wp_caption_source as cs
import wp_caption_view as cv
from wp_sources import source_page_url, _picsum_item_from_api

U = "https://unsplash.com/photos/_py5wlZTI2c"
V = "https://unsplash.com/photos/abcdefgh123"
X = "https://www.pexels.com/photo/123/"
P = {"sid": "p234", "author": "Laura Liberal", "source_page": U, "label": "#234"}
T = "Evening shadows on the water."


class SourceTests(unittest.TestCase):
    def test_source_adapters(self):
        item = _picsum_item_from_api({"id": "234", "width": 3000, "height": 2000, "url": U})
        self.assertEqual((item["source_page"], source_page_url(item)), (U, U))
        self.assertEqual(cs.public_page({"sid": "n_py5wlZTI2c", "source_page": V}), U)
        self.assertEqual(cs.public_page({"sid": "x123", "source_page": U}), X)
        self.assertEqual(cs.photo_token({"sid":"p234"}), "p234")
        self.assertFalse(cs.photo_token(dict(P, source_page="https://evil.test")))

    def test_private_items_are_never_looked_up(self):
        for bad in (dict(sid="l234"), dict(local_path="x"), dict(_src="mine"), dict(_local_sid="1"),
                    dict(full="F:/Private/photo.jpg"), dict(thumb="file:///C:/x.jpg")):
            self.assertFalse(cs.photo_token({**P, **bad}), bad)
        for v in (None, [], {}, {"sid":12}, {"sid":"x../../tmp"}):
            self.assertFalse(cs.photo_token(v))

    def test_path_and_redirects(self):
        self.assertEqual(cs.canonical_photo("https://www.unsplash.com/photos/a-blue-hill-_py5wlZTI2c"), U)
        self.assertEqual(cs.canonical_photo("https://pexels.com/photo/a-quiet-city-123/"), X)
        for bad in (U+"?api_key=x", U+"#me", U+"/more", U+"%0a", U.replace("https:", "http:"),
                    U.replace("unsplash.com", "unsplash.com:443"), U.replace("com", "com.evil.test"),
                    U.replace("//", "//foo@"), U.replace("photos/", "../photos/"), U.replace("photos/", "@id/"),
                    X.replace("123", "10/123"), None):
            self.assertFalse(cs.canonical_photo(bad), bad)
        handler = cs._PhotoRedirect(U)
        for bad in (V, X, "file:///private", U+"?api_key=x"):
            with self.assertRaises(urllib.error.URLError):
                handler.redirect_request(None, None, 302, "", {}, bad)

    def test_photo_metadata_only(self):
        def doc(desc="", title="", url=U):
            return ('<head><meta property="og:url" content="'+url+'">'
                    '<meta property="og:title" content="'+title+'">'
                    '<meta property="og:description" content="'+desc+'"></head>').encode()
        self.assertEqual(cs.extract_phrase(doc(T, "Quiet lake"), U), T)
        self.assertEqual(cs.extract_phrase(doc("Download free images on Unsplash", "Autumn light | Unsplash"), U), "Autumn light")
        self.assertEqual(cs.extract_phrase(doc("", "Still water – Free Nature Photo on Unsplash"), U), "Still water")
        self.assertFalse(cs.extract_phrase(doc(T, url=V), U))
        self.assertFalse(cs.extract_phrase(doc(T, url=""), U))
        self.assertFalse(cs.extract_phrase(b'<head><meta name="description" content="Curated photography from around the world"><meta property="og:title" content="A world of creativity"></head>', U))
        self.assertFalse(cs.extract_phrase(b'<body><meta name="description" content="Comment by a visitor">', U))
        def schema(kind, url):
            obj = {"@type":kind, "url":url, "caption":T}
            return ('<head><script type="application/ld+json">'+json.dumps(obj)+'</script></head>').encode()
        self.assertEqual(cs.extract_phrase(schema("Photograph", U), U), T)
        self.assertFalse(cs.extract_phrase(schema("Photograph", V), U))
        self.assertFalse(cs.extract_phrase(schema("Person", U), U))
        for bad in ("Just a moment...", "Verify you are human", "Download free stock photos", "Photo by Jane on Unsplash", "Explore more photos",
                    "https://example.com", "<a>link</a>", "Unsplash"):
            self.assertFalse(cs.clean_phrase(bad), bad)

    def test_catalogue_is_disk_only_and_ignores_non_photo_urls(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)/"catalog.json"
            p.write_text(json.dumps([{"id":"234","url":U},{"id":"235","url":"https://bogus/"}]))
            cat = cs._Catalog()
            self.assertEqual(cat.get("p234", p), U)
            with patch("wp_sources.CATALOG_FILE", str(p)):
                self.assertEqual(source_page_url({"sid":"p234"}), U)
            self.assertFalse(cat.get("p235", p))
            self.assertFalse(cat.get("p234", p.with_suffix(".missing")))

    def test_cache_hits_failure_and_rate_limits(self):
        now = [100000]; calls = []
        def fetch(k):
            calls.append(k)
            return T if k != V else ""
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "captions.json"
            resolver = cs.Resolver(path, fetch, lambda: now[0])
            self.assertEqual(resolver.lookup(U), T)
            self.assertFalse(resolver.lookup(V))  # successive different item: don't hit provider
            self.assertEqual(calls, [U])
            now[0] += 3; self.assertFalse(resolver.lookup(V))
            now[0] += 3; self.assertFalse(resolver.lookup(V))
            self.assertEqual(calls, [U, V])
            cached = cs.Resolver(path, lambda _: self.fail("cache miss"), lambda: now[0])
            self.assertEqual(cached.lookup(U), T); self.assertFalse(cached.lookup(V))
            now[0] += 3601; resolver.lookup(V)
            self.assertEqual(calls, [U, V, V])
            self.assertEqual(set(json.loads(path.read_text(encoding="utf8"))), {U, V})

    def test_forbidden_and_backoff(self):
        count = []
        def fetch(k):
            count.append(k); h = Message(); h["Retry-After"] = "7200"
            raise urllib.error.HTTPError(k, 429, "Too many requests", h, io.BytesIO())
        with tempfile.TemporaryDirectory() as td:
            now = [10000]
            r = cs.Resolver(Path(td)/"captions.json", fetch, lambda: now[0])
            self.assertFalse(r.lookup(U))
            now[0] += 3601
            self.assertFalse(r.lookup(V)); self.assertEqual(count, [U])

    def test_transport_has_bounded_reads_and_no_credentials(self):
        class R(io.BytesIO):
            def __init__(self):
                super().__init__(b"a" * (cs._HEAD_LIMIT * 2))
                self.total = 0; self.headers = Message()
                self.headers["Content-Type"] = "text/html"
            def geturl(self): return U
            def getcode(self): return 200
            def read1(self, size):
                chunk = self.read(size); self.total += len(chunk); return chunk
        resp = R()
        def op(req, timeout):
            self.assertEqual(req.full_url, U); self.assertLessEqual(timeout, 3)
            self.assertEqual(set(k.lower() for k, v in req.header_items()), {"user-agent","accept","accept-encoding"})
            return resp
        with patch("wp_net.current_proxy", return_value={}), \
             patch("urllib.request.build_opener", return_value=SimpleNamespace(open=op)):
            self.assertFalse(cs.fetch_phrase(U))
            self.assertEqual(resp.total, cs._HEAD_LIMIT)

    def test_only_current_selection_shows_caption(self):
        class Label:
            def winfo_exists(self): return True
            def winfo_viewable(self): return getattr(self, "visible", True)
            def configure(self, **kw): self.text = kw["text"]
            def after(self, delay, cb): self.cb = cb; return 1
            def after_cancel(self, token): self.cb = None
        l = Label(); cap = cv.CaptionLine.__new__(cv.CaptionLine)
        cap.app = SimpleNamespace(_ui=lambda call: call()); cap.label = l
        cap._gen = 0; cap._disposed = False; cap._key = cap._source_key = cap._mood_key = cap._page_timer = None
        cap.max_chars = 100; cap._artwork_mood = True
        callbacks = []
        with patch.object(cv, "current_lang", return_value="en"), patch.object(cv, "resolve_item_caption_async"), \
             patch.object(cv, "artwork_mood_caption", return_value="Local mood"), \
             patch.object(cv, "request_photo_phrase", side_effect=lambda token, owner, cb: callbacks.append(cb)):
            l.visible = False; cap.set_item(P); l.cb()
            self.assertFalse(callbacks)
            l.visible = True; cap._resume_visible(); l.cb(); cap.set_artwork(P, object())
            self.assertEqual(l.text, "Local mood")
            cap.set_item({**P, "sid":"p123","source_page":V}); callbacks[0](T)
            self.assertNotEqual(l.text, T)
            l.cb(); callbacks[1](T); cap.set_artwork({**P,"sid":"p123","source_page":V}, object())
            self.assertEqual(l.text, T)
            defined = dict(P, label="Near the river", desc="Near the river")
            cap.set_item(defined); cap.set_artwork(defined, object())
            self.assertEqual(l.text, "Near the river")
            self.assertIsNone(cap._page_timer)
            self.assertEqual(len(callbacks), 2)

    def test_dispose_cancels_timer_and_pending_and_ignores_late_callbacks(self):
        class Label:
            def __init__(self): self.cancelled = []; self.cb = None
            def winfo_exists(self): return True
            def winfo_viewable(self): return True
            def configure(self, **kw): self.text = kw["text"]
            def after(self, delay, cb): self.cb = cb; return 42
            def after_cancel(self, token): self.cancelled.append(token); self.cb = None

        label = Label(); cap = cv.CaptionLine.__new__(cv.CaptionLine)
        cap.label = label; cap.app = SimpleNamespace(_ui=lambda fn: fn())
        cap._gen = 0; cap._disposed = False
        cap._key = cap._source_key = cap._mood_key = cap._page_timer = cap._waiting_for_map = None
        cap.max_chars = 100; cap._artwork_mood = True
        requests, translations = [], []
        with patch.object(cv, "current_lang", return_value="en"), patch.object(cv, "cancel_pending") as cancel, \
             patch.object(cv, "request_photo_phrase", side_effect=lambda token, owner, cb: requests.append(cb)), \
             patch.object(cv, "resolve_item_caption_async", side_effect=lambda i, cb, **k: translations.append(cb)):
            cap.set_item(P)
            first_timer = label.cb; first_timer()
            requests[0](T)
            self.assertEqual(len(translations), 1)
            cap.set_item(dict(P, sid="p345", source_page=V))
            late_timer = label.cb
            cap._on_destroy(SimpleNamespace(widget=object()))
            self.assertFalse(cap._disposed)
            before = cap._gen
            cap._on_destroy(SimpleNamespace(widget=label))
            cancel.assert_called_with(cap)
            cancelled_count = cancel.call_count
            self.assertTrue(cap._disposed); self.assertEqual(cap._gen, before+1)
            self.assertEqual(label.cancelled, [42])
            self.assertIsNone(cap._waiting_for_map); self.assertIsNone(cap._page_timer)
            text = label.text
            late_timer(); requests[0](T); translations[0]("late translation")
            cap.set_item(P); cap._resume_visible(); cap.dispose()
            self.assertEqual(len(requests), 1)
            self.assertEqual(label.text, text)
            self.assertEqual(cancel.call_count, cancelled_count)


if __name__ == "__main__":
    unittest.main()
