# -*- coding: utf-8 -*-
"""Offline synthetic checks for public-edition metadata and image identity."""
import io
import os
from pathlib import Path
import random
import sys
import tempfile
import unittest
from unittest.mock import patch

# Isolated entirely from installed software and the user's gallery.
_temp = tempfile.TemporaryDirectory(prefix="yonder_provenance_test_")
_root = Path(_temp.name)
for _name in ("data", "wall", "appdata"):
    (_root / _name).mkdir()
os.environ["WP_DATA_DIR"] = str(_root / "data")
os.environ["WP_TRIAL_WALL_DIR"] = str(_root / "wall")
os.environ["APPDATA"] = str(_root / "appdata")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import wp_apply
import wp_history
import wp_library
import wp_gallery
import wp_preview_cache
import wp_settings
from wp_provenance import verified_provenance, verified_asset
from PIL import Image


def artwork():
    return {
        "sid": "w1234", "label": "Synthetic landscape", "author": "Example Creator",
        "commons_verified": True,
        "source_page": "https://commons.wikimedia.org/wiki/File:Landscape.jpg",
        "license_name": "CC0 1.0",
        "license_url": "https://creativecommons.org/publicdomain/zero/1.0/",
        "full": "https://upload.wikimedia.org/wikipedia/commons/a/ab/Landscape.jpg",
        "thumb": "https://upload.wikimedia.org/wikipedia/commons/thumb/a/ab/Landscape.jpg/640px-Landscape.jpg",
        "w": 1920, "h": 1080,
    }


def fake_image():
    buf = io.BytesIO()
    pixels = random.Random(19).randbytes(256 * 256 * 3)
    Image.frombytes("RGB", (256, 256), pixels).save(buf, format="PNG")
    return buf.getvalue()


class ProvenanceTest(unittest.TestCase):
    def test_exact_asset_guard(self):
        a = artwork()
        self.assertTrue(verified_asset(a, a["full"]))
        self.assertTrue(verified_asset(a, a["thumb"]))
        new_thumb = dict(a, thumb=a["thumb"].replace("upload.wikimedia.org", "thumb.wikimedia.org"))
        self.assertTrue(verified_asset(new_thumb, new_thumb["thumb"]))
        self.assertFalse(verified_asset(dict(a, full=a["full"].replace("upload.wikimedia.org", "thumb.wikimedia.org")),
                                        a["full"].replace("upload.wikimedia.org", "thumb.wikimedia.org")))
        self.assertEqual(wp_preview_cache.classify_image_request(a, a["thumb"]), "remote")
        self.assertEqual(wp_preview_cache.classify_image_request({"sid": "p123"}, a["full"]), "invalid_remote")
        self.assertEqual(wp_preview_cache.classify_image_request({}, a["full"]), "invalid_remote")
        wrong = dict(a, thumb=a["thumb"].replace("Landscape.jpg", "Other.jpg"))
        self.assertFalse(verified_asset(wrong, wrong["thumb"]))
        blocked = dict(a, full="https://images.pexels.com/photos/1/a.jpg")
        self.assertFalse(verified_asset(blocked, blocked["full"]))
        self.assertEqual(wp_preview_cache.classify_image_request(dict(a, _offline=True), a["full"]), "missing_local")
        self.assertEqual(wp_preview_cache.classify_image_request({"sid": "l123"}, r"\\server\secret.jpg"), "missing_local")

    def test_favorite_save_reload_export_and_untrusted_import(self):
        a = artwork()
        st = wp_settings.load_settings()
        st["favorites"] = [a["sid"]]
        st["fav_meta"] = {a["sid"]: dict(a)}
        with patch("wp_library.http_get", return_value=fake_image()) as fetch:
            saved_file = wp_library.pin_favorite(a)
        fetch.assert_called_once_with(a["full"])
        self.assertTrue(wp_gallery.apply_pin_result(st, a["sid"], saved_file))
        self.assertTrue(wp_settings.save_settings(st))
        loaded = wp_settings.load_settings()
        favorite = wp_library.favorite_items(loaded)[0]
        proof = verified_provenance(favorite)
        self.assertEqual(proof["license_name"], "CC0 1.0")
        self.assertEqual(proof["author"], a["author"])
        self.assertEqual(proof["source_page"], a["source_page"])
        self.assertTrue(Path(favorite["full"]).is_file())
        self.assertEqual(wp_preview_cache.classify_image_request(favorite, favorite["full"]), "local")
        legacy = {"favorites": [a["sid"]], "fav_meta": {a["sid"]: dict(loaded["fav_meta"][a["sid"]])}}
        legacy["fav_meta"][a["sid"]].pop("favorite_fingerprint")
        legacy_item = wp_library.favorite_items(legacy)[0]
        self.assertTrue(legacy_item["_invalid_offline"])
        self.assertFalse(verified_provenance(legacy_item))
        self.assertFalse(legacy_item["full"])
        exported = wp_library.export_metadata(loaded)
        metadata = exported["fav_meta"][a["sid"]]
        self.assertEqual(metadata["license_url"], a["license_url"])
        self.assertEqual(metadata["source_page"], a["source_page"])
        self.assertEqual(metadata["author"], a["author"])
        self.assertNotIn("full", metadata)
        self.assertNotIn("thumb", metadata)
        self.assertNotIn("favorite_fingerprint", metadata)
        # A same-name replacement, even same length and restored timestamp, loses
        # all source credit; no original remote locator is automatically revived.
        replacement_path = Path(favorite["full"])
        valid_bytes = replacement_path.read_bytes()
        stats = replacement_path.stat()
        replaced = bytearray(valid_bytes); replaced[len(replaced) // 2] ^= 1
        replacement_path.write_bytes(replaced)
        os.utime(replacement_path, ns=(stats.st_atime_ns, stats.st_mtime_ns))
        invalid = wp_library.favorite_items(loaded)[0]
        self.assertFalse(verified_provenance(invalid))
        self.assertTrue(invalid["_invalid_offline"])
        self.assertEqual(invalid["full"], "")
        self.assertEqual(invalid["thumb"], "")
        self.assertEqual(invalid["author"], "")
        self.assertFalse(verified_provenance(wp_library.export_metadata(loaded)["fav_meta"][a["sid"]]))
        with patch("wp_library.http_get", side_effect=AssertionError("must not fetch")):
            with self.assertRaises(wp_library.PinFavoriteError):
                wp_library.pin_favorite(invalid)
        # Stale view with old metadata cannot pin/apply different bytes as verified.
        with patch("wp_library.http_get", return_value=bytes(replaced)):
            with self.assertRaises(wp_library.PinFavoriteError):
                wp_library.pin_favorite(favorite)
        blocked = wp_apply.apply_item(favorite, str(_root / "wall"), st={}, screen_size=(1920, 1080),
                                     fetch=lambda *args: bytes(replaced))
        self.assertFalse(blocked["ok"], blocked)
        replacement_path.write_bytes(valid_bytes)
        self.assertTrue(verified_provenance(wp_library.favorite_items(loaded)[0]))
        replacement_path.unlink()
        missing = wp_library.favorite_items(loaded)[0]
        self.assertTrue(missing["_invalid_offline"])
        self.assertFalse(verified_provenance(missing))
        self.assertEqual(missing["full"], "")
        # Imported licenses are unverified assertions and may never authorize network or arbitrary file reads.
        malicious = {"favorites": ["w9999", "p123", "l1234"],
                     "fav_meta": {"w9999": dict(a, sid="w9999", full=a["full"],
                                                  favorite_fingerprint={"size": 1, "sha256": "a" * 64}),
                                  "p123": {"full": "https://picsum.photos/id/123/1920/1080"},
                                  "l1234": {"full": r"C:\private\photo.png"}}}
        merged, added, _, invalid = wp_library.import_metadata({}, malicious)
        self.assertEqual(added, 2)
        self.assertEqual(invalid, 1)
        for sid in ("w9999", "l1234"):
            m = merged["fav_meta"][sid]
            self.assertNotIn("full", m)
            self.assertNotIn("commons_verified", m)
            self.assertNotIn("favorite_fingerprint", m)
        self.assertEqual(merged["fav_meta"]["w9999"]["imported_attribution"]["source_page"], a["source_page"])
        with patch("wp_library.http_get", side_effect=AssertionError("network called")):
            for it in wp_library.favorite_items(merged):
                self.assertFalse(verified_provenance(it))
                with self.assertRaises(wp_library.PinFavoriteError):
                    wp_library.pin_favorite(it)

    def test_apply_and_generated_registry(self):
        a = artwork()
        st = {"wall_history": []}
        png = fake_image()
        wall = str(_root / "wall")
        def prepare(data, width, height, path):
            Path(path).write_bytes(data)
        result = wp_apply.apply_item(a, wall, st=st, screen_size=(1920, 1080),
                    fetch=lambda url, timeout, retries: png, prepare=prepare,
                    apply_fitted=lambda data, path: {"primary": path})
        self.assertTrue(result["ok"], result)
        wp_apply.finalize_success(result, st, wall)
        self.assertEqual(verified_provenance(wp_history.history_for_gui(st)[-1])["author"], a["author"])
        records = wp_history.registered_files()
        self.assertEqual(verified_provenance(next(iter(records.values())))["source_page"], a["source_page"])
        mine = wp_library.scan_library(wall)
        self.assertEqual(verified_provenance(mine[0])["license_name"], "CC0 1.0")
        self.assertEqual(mine[0]["sid"][0], "l")
        self.assertEqual(wp_gallery.bind_mine_identities(mine)[0]["sid"], a["sid"])
        # A local image merely named like a generated remote image remains independent.
        spoof = dict(mine[0], sid="l12345678", commons_verified=False, _stem="pick_w9999_TEST_1920x1080")
        self.assertEqual(wp_gallery.bind_mine_identities([spoof])[0]["sid"], spoof["sid"])
        # Changing the file invalidates its old attribution.
        Path(result["path"]).write_bytes(fake_image() + b"x")
        mine = wp_library.scan_library(wall)
        self.assertFalse(verified_provenance(mine[0]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
