"""Rotation page 2.20.3: shared segmented state and bounded oriented previews."""
import os, sys, tempfile, tkinter as tk
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from PIL import Image

with tempfile.TemporaryDirectory(prefix="wp_2203_rotation_") as td:
    os.environ["WP_DATA_DIR"] = os.environ["APPDATA"] = td
    os.environ["WP_TRIAL_WALL_DIR"] = td
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import wp_rotation_view as RV
    from wp_controls import RoundedButton, SegmentedControl
    from wp_theme import current_palette

    # A real EXIF-rotated, large JPEG must be reduced on both axes and turned upright.
    a, b = Path(td) / "rotated.jpg", Path(td) / "green.jpg"
    exif = Image.Exif(); exif[274] = 6
    Image.new("RGB", (1440, 720), "red").save(a, exif=exif)
    Image.new("RGB", (100, 60), "green").save(b)
    decoded = RV._decode_monitor(a)
    assert decoded.size == (480, 960), decoded.size
    with Image.new("RGB", (960, 1), "purple") as pano:
        assert RV._crop_cover(pano, 180, 110).size == (180, 110)

    class HugeHeader:
        size = (12000, 12000)
        def __enter__(self): return self
        def __exit__(self, *_): pass
        def thumbnail(self, *_): raise AssertionError("pixel guard ran after decode")
    with patch.object(RV.Image, "open", return_value=HugeHeader()):
        try: RV._decode_monitor(b)
        except ValueError: pass
        else: raise AssertionError("oversized monitor header accepted")
    print("PASS monitor EXIF orientation, two-axis cap, panorama crop, pre-decode pixel guard")

    # Simulate source changes while the one-worker preview is pending.
    callbacks, refresh = [], []
    class InlineWorker:
        def __init__(self, target, daemon=True): self.target = target
        def start(self): self.target()
    app = NS(st={}, _ui=callbacks.append)
    ctrl = RV.RotationController(app)
    current = [("file-a", str(a), "same-sid", "A")]
    ctrl._resolve_monitor_source = lambda: current[0]
    ctrl.refresh_monitor_preview = lambda: refresh.append(current[0][0])
    with patch.object(RV.threading, "Thread", InlineWorker), patch.object(
            RV._wp_sources, "load_cached_thumb", side_effect=AssertionError("local SID fallback")):
        ctrl._load_monitor_async(*current[0][:3])
        current[0] = ("file-b", str(b), "same-sid", "B")
        ctrl._load_monitor_async(*current[0][:3])
        assert len(callbacks) == 1
        callbacks.pop()()
        assert ctrl._monitor_cache == (None, None) and refresh == ["file-b"]
        ctrl._load_monitor_async(*current[0][:3]); callbacks.pop()()
        assert ctrl._monitor_cache[0] == "file-b" and ctrl._monitor_cache[1].getpixel((40, 25))[1] > 100
        current[0] = ("bad", str(Path(td) / "missing.jpg"), "same-sid", "Bad")
        ctrl._load_monitor_async(*current[0][:3]); callbacks.pop()()
        assert ctrl._monitor_cache[0] == "file-b" and ctrl._mon_loading_key is None
    print("PASS single local preview worker, stale-result rejection and no remote cache borrowing")

    # Real hidden Tk page, no persisted settings or external wallpaper operations.
    root = tk.Tk(); root.withdraw()
    try:
        saved = [True]
        app = NS(root=root, st={"rotation_mode":"online", "theme_sched_on":False},
                 mode_status_var=tk.StringVar(), status_var=tk.StringVar(),
                 save=lambda: saved[0], _set_status=lambda _text:None,
                 _refresh_tray_status=lambda:None)
        ctrl = RV.RotationController(app)
        page = ctrl.build_page(root)
        choices = list(app._mode_buttons.values())
        assert len(choices) == 5 and all(c is choices[0] for c in choices)
        choice = choices[0]; assert isinstance(choice, SegmentedControl)
        assert choice.get_value() == "online"
        choice.set_value("mixed", notify=True)
        assert choice.get_value() == app.st["rotation_mode"] == "mixed"
        saved[0] = False
        choice.set_value("favorites", notify=True)
        assert choice.get_value() == app.st["rotation_mode"] == "mixed"
        def descendants(w):
            for c in w.winfo_children():
                yield c
                yield from descendants(c)
        secondary = [w for w in descendants(page) if isinstance(w, RoundedButton) and w._variant == "secondary"]
        assert len(secondary) == 4 and all(w._border == current_palette().border_hl for w in secondary)
        print("PASS real five-mode segment, setting rollback on save failure, all four secondary action borders")
    finally:
        root.destroy()
print("RESULT ALL PASS")
