# -*- coding: utf-8 -*-
"""Offline exact-preview cache regressions; never open the real library/configuration."""
import builtins
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
_TMP = tempfile.TemporaryDirectory(prefix="wp_v222_cache_")
os.environ["WP_DATA_DIR"] = str(Path(_TMP.name) / "data")
os.environ["APPDATA"] = str(Path(_TMP.name) / "appdata")
os.environ.pop("WP_IMPORT_LEGACY", None)
import wp_sources as sources
import wp_preview_cache as cache
from wp_net import RequestCancelled


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=_TMP.name)
        self.root = Path(self.tmp.name)
        self.preview = self.root / "preview"
        self.preview.mkdir()
        self.patch = patch.object(sources, "PREVIEW_CACHE", str(self.preview))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        self.addCleanup(self.tmp.cleanup)
        with cache._FAILURE_LOCK:
            cache._FAILURES.clear()

    def remote(self, sid="nTestImage123"):
        return {"sid": sid}

    def test_local_precedes_remote_identity(self):
        local = str(self.root / "local.jpg")
        remote = "https://picsum.photos/id/1/3840/2160"
        fixtures = [
            ({"sid": "p1", "_src": "fav", "_offline": True}, local, "local", local),
            ({"sid": "p1", "_local_sid": "l123", "_src": "mine"}, local, "local", local),
            ({"sid": "p1", "local_path": local}, remote, "local", local),
            ({"sid": "p1", "_src": "mine"}, remote, "missing_local", ""),
            ({"sid": "p1", "_offline": True}, remote, "missing_local", ""),
            ({"sid": "l123"}, remote, "missing_local", ""),
        ]
        for item, url, kind, chosen in fixtures:
            self.assertEqual(cache.classify_image_request(item, url), kind)
            self.assertEqual(cache.local_image_path(item, url), chosen)
            self.assertEqual(cache.lightbox_cache_path(item, url), "")
            self.assertEqual(cache.legacy_preview_path(item, url), "")
        self.assertEqual(cache.classify_image_request({"sid": "p1"}, remote), "remote")
        self.assertFalse(list(self.preview.iterdir()))

    def test_exact_url_not_dimensions_or_sid_alias_alone(self):
        p = self.remote("p1")
        a = "https://picsum.photos/id/1/1920/1200"
        b = "https://picsum.photos/id/1/3840/2160"
        c = "https://picsum.photos/id/1/2560/1600"
        paths = [cache.lightbox_cache_path(p, u) for u in (a, b, c)]
        self.assertEqual(len(set(paths)), 3)
        self.assertRegex(Path(paths[0]).name, r"^p1@lb-[a-f0-9]{16}\.jpg$")
        self.assertEqual(cache.legacy_preview_path(p, a), sources.preview_cache_path("p1"))
        self.assertNotEqual(cache.hero_cache_path(p, a, (1920, 1200)), cache.hero_cache_path(p, a, (2560, 1600)))
        self.assertNotEqual(cache.hero_cache_path(p, a), cache.lightbox_cache_path(p, a))
        # Fixed and width-only providers naturally share a key when the true URL matches.
        x = self.remote("x123")
        width = "https://images.pexels.com/photos/123/pexels-photo-123.jpeg?w=3840"
        self.assertEqual(cache.lightbox_cache_path(x, width), cache.lightbox_cache_path(x, width))
        self.assertNotEqual(cache.lightbox_cache_path(x, width),
                            cache.lightbox_cache_path(x, width.replace("3840", "1920")))
        self.assertNotEqual(cache.lightbox_cache_path(x, width),
                            cache.lightbox_cache_path(x, width.replace("photo-123", "photo-456")))
        fixed = "https://www.bing.com/th?id=OHR.Example_UHD.jpg"
        self.assertEqual(cache.lightbox_cache_path(self.remote("bExample"), fixed),
                         cache.lightbox_cache_path(self.remote("bExample"), fixed + "#display"))
        n = self.remote()
        base = "https://images.unsplash.com/photo-123?w=3840&h=2160&fit=crop"
        self.assertEqual(cache.lightbox_cache_path(n, base + "&ixid=abc&ixlib=1"),
                         cache.lightbox_cache_path(n, base + "&ixid=def&ixlib=2"))
        for suffix in ("&q=80", "&crop=faces", "&ixid=1&fm=png"):
            self.assertNotEqual(cache.lightbox_cache_path(n, base),
                                cache.lightbox_cache_path(n, base + suffix))
        self.assertNotEqual(cache.lightbox_cache_path(n, base),
                            cache.lightbox_cache_path(n, base.replace("2160", "2400")))
        other = "https://example.invalid/photo?ixid=a"
        self.assertNotEqual(cache.lightbox_cache_path(n, other),
                            cache.lightbox_cache_path(n, other.replace("=a", "=b")))

    def test_unsafe_sid_and_links_never_create_cache(self):
        remote = "https://example.invalid/image"
        for sid in ("../bad", "p../../bad", "p:stream", "pfoo.", "p..foo", "pfoo/bar", "p" * 65):
            with self.assertRaises(ValueError):
                cache.lightbox_cache_path({"sid": sid}, remote)
            with self.assertRaises(ValueError):
                cache.legacy_preview_path({"sid": sid}, remote)
        # Reparse checks use a mock to remain portable on unprivileged Windows.
        dest = cache.lightbox_cache_path(self.remote(), remote)
        with patch.object(cache, "_linked", side_effect=lambda p: os.path.normcase(str(p)) == os.path.normcase(dest)):
            with self.assertRaises(ValueError):
                cache.lightbox_cache_path(self.remote(), remote)
        with patch.object(cache, "_linked", side_effect=lambda p: Path(p) == self.preview):
            with self.assertRaises(ValueError):
                cache.lightbox_cache_path(self.remote(), remote)
        self.assertFalse(list(self.preview.iterdir()))

    def test_bounded_read_and_cancellation(self):
        data = b"a" * 23
        file = self.root / "payload.bin"
        file.write_bytes(data)
        event = threading.Event()
        self.assertEqual(cache.read_active(file, event, limit=23), data)
        with self.assertRaises(OSError):
            cache.read_active(file, event, limit=22)
        event.set()
        with self.assertRaises(RequestCancelled):
            cache.read_active(file, event)
        event.clear()
        real_open = builtins.open
        num_reads = []
        class StopAfterRead:
            def __enter__(self):
                self.f = real_open(file, "rb")
                return self
            def __exit__(self, *args):
                self.f.close()
            def fileno(self):
                return self.f.fileno()
            def read(self, n):
                num_reads.append(n)
                chunk = self.f.read(n)
                event.set()
                return chunk
        with patch.object(cache, "open", lambda *a, **k: StopAfterRead(), create=True):
            with self.assertRaises(RequestCancelled):
                cache.read_active(file, event, limit=100)
        self.assertEqual(len(num_reads), 1)

    def test_failure_cooldown_independent_bounded(self):
        a = self.preview / "p1@1920.jpg"
        b = self.preview / "p2@1920.jpg"
        with patch.object(cache.time, "monotonic", return_value=100):
            cache.mark_preview_failure(a)
            self.assertTrue(cache.failure_cooling(a))
            self.assertFalse(cache.failure_cooling(b))
            for i in range(cache._FAILURE_MAX + 5):
                cache.mark_preview_failure(self.preview / str(i))
            self.assertLessEqual(len(cache._FAILURES), cache._FAILURE_MAX)
            self.assertFalse(cache.failure_cooling(a))
            cache.mark_preview_failure(b)
        with patch.object(cache.time, "monotonic", return_value=100 + cache._FAILURE_TTL + 1):
            self.assertFalse(cache.failure_cooling(b))
        cache.mark_preview_failure(a)
        cache.clear_preview_failure(a)
        self.assertFalse(cache.failure_cooling(a))
        cache.mark_preview_failure("")
        self.assertFalse(cache.failure_cooling(""))

    def test_gc_both_budgets_only_recognized_regular_files(self):
        def payload(name, size, age):
            path = self.preview / name
            path.write_bytes(b"X" * size)
            stamp = time.time() - age
            os.utime(path, (stamp, stamp))
            return path
        old = payload("p1@1920.jpg", 11, 100)
        exact = payload("p1@lb-0123456789abcdef.jpg", 13, 50)
        fresh = payload("nImage@lb-aaaaaaaaaaaaaaaa.jpg", 9, 10)
        foreign = payload("user-portrait.jpg", 20, 200)
        invalid = payload("p..bad@1920.jpg", 20, 200)
        linked = payload("p2@1920.jpg", 40, 200)
        (self.preview / "nFake@1920.jpg").mkdir()
        own_temp = payload(f"p3@1920.jpg.tmp.{os.getpid()}.1", 3, 7200)
        foreign_temp = payload("user.jpg.tmp.7.1", 5, 7200)
        with patch.object(cache, "_linked", side_effect=lambda x: Path(x) == linked), \
                patch.object(sources, "PREVIEW_CACHE_MAX", 2), \
                patch.object(sources, "PREVIEW_CACHE_BYTES", 15):
            sources._gc_preview_cache()
        self.assertFalse(old.exists())
        self.assertFalse(exact.exists())
        self.assertTrue(fresh.exists())
        for path in (foreign, invalid, linked, own_temp, foreign_temp, self.preview / "nFake@1920.jpg"):
            self.assertTrue(path.exists(), str(path))
        # Count cap alone still applies when byte budget is high.
        a = payload("p4@1920.jpg", 1, 100)
        b = payload("p5@1920.jpg", 1, 90)
        with patch.object(cache, "_linked", side_effect=lambda x: Path(x) == linked), \
                patch.object(sources, "PREVIEW_CACHE_MAX", 2), \
                patch.object(sources, "PREVIEW_CACHE_BYTES", 1024):
            sources._gc_preview_cache()
        self.assertFalse(a.exists())
        self.assertTrue(b.exists() and fresh.exists())


if __name__ == "__main__":
    try:
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(CacheTests)
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful():
            raise SystemExit(1)
        print("RESULT ALL PASS")
    finally:
        _TMP.cleanup()
