"""2.20.3 caption terminal states, stable footer, and anonymous transport recovery."""
import io
import json
import os
import sys
import tempfile
import urllib.error
import unittest
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_TD = tempfile.TemporaryDirectory(prefix="echo_2203_caption_")
os.environ["WP_DATA_DIR"] = os.environ["APPDATA"] = _TD.name
os.environ["WP_UI_LANG"] = "en"
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import tkinter as tk
from tkinter import font
from PIL import Image
import wp_caption_view as cv
import wp_caption_source as cs
import wp_theme
import wp_i18n
from wp_hero_compat import HeroController
from wp_hero_view import VinylShowcaseController
from wp_preview import _update_quality_label

U = "https://unsplash.com/photos/_py5wlZTI2c"
V = "https://unsplash.com/photos/abcdefgh123"
T = "Evening shadows on the water."
P = {"sid": "n_py5wlZTI2c", "full": "https://fixture.invalid/art.jpg"}


class Caption230(unittest.TestCase):
    def test_transport_failure_is_short_and_not_saved(self):
        now, calls = [10000], []
        path = Path(_TD.name) / "retry-test.json"
        # Old empty record may mean disconnected transport, not no photographer text.
        path.write_text(json.dumps({U: [now[0] + 3600, ""]}), encoding="utf8")
        before = path.read_bytes()
        def fetch(page):
            calls.append(page)
            if len(calls) == 1:
                raise urllib.error.URLError("simulated offline")
            return T
        resolver = cs.Resolver(path, fetch, lambda: now[0])
        self.assertEqual(resolver.lookup(U), "")
        self.assertEqual(calls, [U])
        self.assertEqual(path.read_bytes(), before)
        now[0] += 30
        self.assertEqual(resolver.lookup(U), "")
        self.assertEqual(calls, [U])
        now[0] += 31
        self.assertEqual(resolver.lookup(U), T)
        self.assertEqual(calls, [U, U])
        self.assertEqual(json.loads(path.read_text(encoding="utf8"))[U][1], T)

    def test_authoritative_empty_and_429_backoff(self):
        now, calls = [10000], []
        path = Path(_TD.name) / "authoritative.json"
        def fetch(page):
            calls.append(page)
            if page == U:
                raise urllib.error.HTTPError(page, 404, "absent", Message(), io.BytesIO())
            h = Message()
            h["Retry-After"] = "7200"
            raise urllib.error.HTTPError(page, 429, "busy", h, io.BytesIO())
        resolver = cs.Resolver(path, fetch, lambda: now[0])
        self.assertEqual(resolver.lookup(U), "")
        self.assertEqual(json.loads(path.read_text(encoding="utf8"))[U][2], "empty")
        cached = cs.Resolver(path, lambda k:self.fail("authoritative cache miss"), lambda: now[0])
        self.assertEqual(cached.lookup(U), "")
        before = path.read_bytes()
        now[0] += 3
        self.assertEqual(resolver.lookup(V), "")
        self.assertEqual(path.read_bytes(), before)
        now[0] += 3601
        self.assertEqual(resolver.lookup(U), "")
        self.assertEqual(calls, [U, V])

    def test_compat_does_not_schedule_dormant_tick(self):
        cancelled = []
        root = SimpleNamespace(after_cancel=cancelled.append,
                               after=lambda *a:self.fail("unexpected timer"))
        app = SimpleNamespace(root=root, _tab="mix", _searching=False)
        ctrl = HeroController(app)
        ctrl.sync_hero([{"sid":"a"},{"sid":"b"}])
        ctrl._hero_job = "legacy"
        ctrl.timer_reset()
        self.assertEqual(cancelled, ["legacy"])
        self.assertIsNone(ctrl._hero_job)
        self.assertIsNone(app._hero_job)

    def test_real_tk_long_footer_and_stale_terminal_state(self):
        root = tk.Tk()
        root.attributes("-alpha", 0.0)
        root.title("Isolated 2.20.3 caption geometry")
        root.geometry("900x650")
        wp_theme.apply_palette("dark")
        wp_i18n.set_lang("en")
        app = SimpleNamespace(root=root, st={"interval_min":60}, anim=None, _ui=lambda fn:fn())
        try:
            with patch.object(cv,"resolve_item_caption_async",return_value=False), \
                 patch.object(cv,"request_photo_phrase",return_value=False):
                stage = VinylShowcaseController(app)
                stage.build_stage(root).pack(fill="both", expand=True)
                stage._load_main_artwork = lambda it:None
                missing = {"sid":"l-a","local_path":str(Path(_TD.name)/"absent.jpg")}
                stage._items = [missing]
                stage._update_meta(missing)
                cap = stage._caption
                self.assertIn("unfold", cap.label.cget("text"))
                cap.mark_unavailable(missing)
                self.assertEqual(cap.label.cget("text"), "")
                described = {"sid":"fixture-long", "label":"Scene", "desc":
                    "The calm evening light settles over a still lake with distant hills and soft clouds along the horizon."}
                stage._items = [described]
                stage._update_meta(described)
                cap.mark_unavailable(missing)  # old failure cannot clear next item
                self.assertEqual(cap.label.cget("text"), described["desc"])
                big = font.Font(root=root, size=25)
                cap.label.configure(font=big)
                for width in (900, 820, 1200):
                    root.geometry(f"{width}x650")
                    root.update()
                    stage._position_art_caption()
                    root.update()
                    image = Image.new("RGB",stage._target_main_size(),"#786d60")
                    stage._present_main(image,stage._main_gen,dissolve=False)
                    for _ in range(5):
                        root.update()
                    label = cap.label
                    self.assertEqual(label.winfo_height(),label.winfo_reqheight())
                    self.assertEqual(str(label.cget("height")), "0")
                    if width == 820:
                        self.assertGreater(label.winfo_reqheight(), big.metrics("linespace") * 2)
                    h0=stage._caption_spacer.cget("height")
                    for _ in range(5):
                        stage._position_art_caption()
                        root.update()
                    self.assertEqual(stage._caption_spacer.cget("height"),h0)
                # A local image mood can be reused in other views with no source fetch.
                stage._update_meta(missing)
                cap.set_artwork(missing, Image.new("RGB",(100,60),"#a38060"))
                self.assertTrue(cv.shared_caption(app,missing))
                self.assertNotEqual(cv.shared_caption(app,missing),"")
                self.assertEqual(cv.shared_caption(app,dict(missing,local_path="different.jpg")),"")
                key=cv._caption_key(P,"en")
                cv._remember_caption(app,key,T,is_source=True)
                cv._remember_caption(app,key,"local mood")
                self.assertEqual(cv.shared_caption(app,P),T)
                self.assertEqual(cv.shared_caption(SimpleNamespace(),P),"")
                stage.reset_state()
        finally:
            root.destroy()

    def test_quality_hint_geometry(self):
        root=tk.Tk()
        root.attributes("-alpha",0.0)
        try:
            meta=tk.Frame(root)
            meta.pack()
            title=tk.Label(meta,text="Title")
            title.pack()
            quality=tk.Label(meta,text="")
            cap=tk.Label(meta,text="Caption")
            cap.pack()
            _update_quality_label(quality,cap,"",1.75)
            root.update_idletasks()
            normal_h=meta.winfo_reqheight()
            self.assertFalse(quality.winfo_manager())
            _update_quality_label(quality,cap,"Cached preview",1.75)
            root.update_idletasks()
            self.assertEqual(meta.pack_slaves(),[title,quality,cap])
            self.assertGreater(meta.winfo_reqheight(),normal_h)
            _update_quality_label(quality,cap,"",1.75)
            root.update_idletasks()
            self.assertFalse(quality.winfo_manager())
            self.assertEqual(meta.winfo_reqheight(),normal_h)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
