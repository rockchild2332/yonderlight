# -*- coding: utf-8 -*-
"""Public registry and rotation: offline, mocked, no access to personal files."""
import os
import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PROFILE = tempfile.TemporaryDirectory(prefix="yonder_registry_")
profile = Path(PROFILE.name)
for folder in ("data", "wall", "appdata"):
    (profile / folder).mkdir()
os.environ["WP_DATA_DIR"] = str(profile / "data")
os.environ["WP_TRIAL_WALL_DIR"] = str(profile / "wall")
os.environ["APPDATA"] = str(profile / "appdata")
sys.path.insert(0, str(ROOT / "src"))
import wp_settings as settings
import wp_sources as S
import wp_discovery as D
import wp_rotation as R
import wp_scheduler as scheduler


def item(pid=7, title="Test.jpg"):
    root = "https://upload.wikimedia.org/wikipedia/commons/"
    return {"sid": f"w{pid}", "label": "Test", "author": "Example Author", "w": 3840, "h": 2160,
            "full": root + "a/a1/" + title,
            "thumb": root + "thumb/a/a1/" + title + "/640px-" + title,
            "source_page": "https://commons.wikimedia.org/wiki/File:" + title,
            "commons_verified": True, "license_name": "CC0 1.0",
            "license_url": "https://creativecommons.org/publicdomain/zero/1.0/"}


class PublicRegistryTests(unittest.TestCase):
    def setUp(self):
        self.st = settings._default_settings()
        self.calls = []
        self.img = item()
        self.locals = {"sid": "ltest", "full": str(profile / "wall" / "local.jpg"), "w": 1920, "h": 1080}
        Path(self.locals["full"]).touch()
        def search(q, n=12, page=1):
            self.calls.append(("search", q, n, page)); return [self.img]
        def random(n=12, exclude=None):
            self.calls.append(("random", n, set(exclude or []))); return [self.img]
        self.patchers = [patch.object(settings, "read_settings_snapshot", lambda: self.st),
                        patch.dict(S.SOURCES["w"], {"search_fn": search, "random_fn": random, "status_fn": lambda: "就绪"})]
        for p in self.patchers:
            p.start(); self.addCleanup(p.stop)

    def test_registry_only_public_sources(self):
        for name in ("wp_source_bing", "wp_source_picsum", "wp_source_pexels", "wp_source_unsplash", "wp_source_skypixel"):
            self.assertNotIn(name, sys.modules)
        for attr in ("bing_search_items", "picsum_discover", "skypixel_search", "skypixel_random_items", "_theme_en_query"):
            self.assertFalse(hasattr(S, attr))
        self.assertEqual(set(S.SOURCES), {"w", "l"})
        self.assertEqual(set(S.SRC_NAMES), {"w", "l"})
        for legacy in "pbkxnco":
            self.assertFalse(S.source_on(legacy)); self.assertEqual(S.source_weight(legacy, 20), 0)
            self.assertEqual(S.source_search(legacy, "test"), [])
            self.assertEqual(S.source_random(legacy), [])
            self.assertEqual(D.fetch_single_source(legacy)["items"], [])
        self.assertEqual(self.calls, [])

    def test_discovery_all_search_theme_and_explicit_commons(self):
        self.assertEqual(D.fetch_mix_browse()["items"], [self.img])
        self.assertEqual(D.fetch_single_source("w")["items"], [self.img])
        self.assertEqual(D.fetch_ordinary_search("山川", page=2)["items"], [self.img])
        self.assertEqual(D.fetch_theme_fast("星河")["items"], [self.img])
        self.assertEqual(D.fetch_theme_slow("森林")["items"], [])
        self.assertFalse(D.sky_slow_available())
        self.assertEqual(D.fetch_sky_append(), [])
        self.assertEqual([c[0] for c in self.calls], ["random", "random", "search", "search"])
        self.assertEqual(self.calls[2][1:], ("山川", 36, 2))

    def test_rotation_online_theme_mixed_schedule(self):
        for mode in ("online", "mixed", "schedule"):
            self.assertEqual(R.choose_item(self.st, str(profile / "wall"), mode=mode, query="森林"), self.img)
        self.assertEqual(self.calls, [("search", "森林", 36, 1)] * 3)
        self.assertEqual(R.choose_item(self.st, str(profile / "wall"), mode="online"), self.img)
        self.assertEqual(self.calls[-1][0], "random")

    def test_local_and_offline(self):
        self.st["source_on"] = {"w": False, "p": True, "l": True}
        self.st["local_dir"] = str(profile / "wall")
        with patch.object(R.wp_library, "scan_library", return_value=[self.locals]):
            self.assertEqual(D.fetch_single_source("l", local_dir=self.st["local_dir"])["items"], [self.locals])
            self.assertEqual(R.choose_item(self.st, self.st["local_dir"], mode="local")["sid"], "ltest")
            self.assertEqual(R.choose_item(self.st, self.st["local_dir"], mode="mixed")["sid"], "ltest")
        self.assertEqual(D.fetch_ordinary_search("山川")["items"], [])
        self.assertTrue(D.fetch_mix_browse()["no_source"])
        with self.assertRaises(ValueError): R.choose_item(self.st, self.st["local_dir"], mode="online")
        self.assertEqual(self.calls, [])

    def test_license_locator_and_no_picsum_fallback(self):
        self.assertEqual(S.full_url(self.img, 1920, 1080), self.img["full"])
        self.assertEqual(S.thumb_url(self.img), self.img["thumb"])
        self.assertEqual(S.source_page_url(self.img), self.img["source_page"])
        bad = dict(self.img, commons_verified=False)
        self.assertFalse(S.public_item_allowed(bad))
        self.assertEqual(S.full_url(bad, 1920, 1080), "")
        self.assertEqual(S.source_page_url(bad), "")
        mismatched = dict(self.img, full=item(title="Other.jpg")["full"])
        self.assertEqual(S.full_url(mismatched, 1920, 1080), "")
        self.assertEqual(S.thumb_url(mismatched), "")
        for bad in ({"sid": "p123"}, {"sid": "x123", "full": self.img["full"]}, dict(self.img, full="https://picsum.photos/a")):
            self.assertEqual(S.full_url(bad, 1920, 1080), "")
        self.assertEqual(S.thumb_url({"sid": "p123"}), "")
        self.assertEqual(S.full_url(self.locals, 0, 0), self.locals["full"])
        self.assertEqual(S.source_page_url(self.locals), self.locals["full"])

    def test_rejected_legacy_favorites_and_cleared_keys(self):
        raw = dict(self.st, favorites=["p123", "x123", "w7", "ltest", "wbad"],
                   fav_meta={"p123":{"full":"https://example.invalid"}, "w7": self.img},
                   seen=["b1","w7"], sources={"x":{"key":"NOT_A_REAL_KEY"}},
                   source_on={"n":True,"w":True}, source_weights={"b":60,"w":45},
                   wall_history=[{"sid":"p1"},{"sid":"w7"}])
        cfg = settings.normalize_settings(raw, raw=raw)
        self.assertEqual(cfg["favorites"], ["w7", "ltest"])
        self.assertEqual(cfg["seen"], ["w7"])
        self.assertEqual(cfg["sources"], {})
        self.assertEqual(cfg["source_on"], {"w": True})
        self.assertEqual(cfg["source_weights"], {"w": 45})
        self.assertEqual([e["sid"] for e in cfg["wall_history"]], ["w7"])
        self.assertEqual(cfg["fav_meta"]["w7"]["license_name"], "CC0 1.0")

    def test_scheduler_rejects_ineligible_before_apply(self):
        from threading import Lock
        with patch.object(S, "public_item_allowed", wraps=S.public_item_allowed):
            result=scheduler.rotate_job(self.st, str(profile / "wall"), lock=Lock(), choose_item=lambda *a, **kw: {"sid":"p7", "full":"https://picsum.photos/a"}, apply_fn=lambda *a, **kw: self.fail("legacy item applied"))
        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
