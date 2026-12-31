# -*- coding: utf-8 -*-
"""2.20.5: exercise the new brand in actual isolated Tk and the tray label."""
import json
import os
import sys
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory(prefix="yonder2205_brand_") as td:
    base = Path(td)
    data, wall, appdata = (base / name for name in ("data", "wall", "appdata"))
    for folder in (data, wall, appdata):
        folder.mkdir()
    os.environ["WP_DATA_DIR"] = str(data)
    os.environ["WP_TRIAL_WALL_DIR"] = str(wall)
    os.environ["APPDATA"] = str(appdata)
    os.environ["WP_UI_LANG"] = "zh"
    (data / "settings.json").write_text(json.dumps({"wall_dir": str(wall), "theme_mode": "light",
                                                   "ui_lang": "zh", "auto_rotate": False, "favorites": []}), encoding="utf-8")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import tkinter as tk
    import wallpaper_picker_gui as gui
    import wp_net, wp_sources, wp_wall, wp_const, wp_tray
    from wp_util import set_window_scale

    def blocked(*_a, **_k):
        raise AssertionError("unexpected network")

    def noop(*_a, **_k):
        return None

    gui.http_get = wp_sources.http_get = wp_net.http_get = blocked
    wp_wall.set_wallpaper_win = wp_wall.set_wallpaper_smart = lambda *_a, **_k: True
    for name in ("_load_first", "_bing_archive_job", "_setup_tray", "_repair_autostart",
                 "_cleanup_legacy_task", "_load_page", "_load_source", "_wake_watch", "rotator"):
        setattr(gui.App, name, noop)
    gui._set_taskbar = gui._set_window_icon = noop
    root = tk.Tk()
    root.withdraw()
    root.attributes("-alpha", 0.0)  # Layout is real, but the temporary test is invisible.
    errors = []
    root.report_callback_exception = lambda typ, val, tb: errors.append(repr(val))

    def labels(widget):
        result = []
        for child in widget.winfo_children():
            if isinstance(child, tk.Label):
                result.append(child)
            result.extend(labels(child))
        return result

    def texts(widget):
        return [child.cget("text") for child in labels(widget)]

    try:
        app = gui.App(root)
        assert wp_const.APP_DISPLAY == "Yonderlight · 彼方"
        assert wp_const.APP_WORDMARK == "YONDERLIGHT"
        assert wp_const.APP_CREDIT == "DESIGNED BY ECHO"
        assert wp_const.APP_USER_MODEL_ID == "Echo.Yonderlight"
        assert wp_const.APP_NAME == "WallpaperPicker"  # Legacy compatibility.
        assert wp_const.default_wall_dir() == os.path.join(os.path.expanduser("~"), "Pictures", wp_const.APP_NAME)
        assert wp_const.WALL_DIR_DEFAULT == str(wall)  # Isolated runtime override.
        root.deiconify()
        for lang in ("zh", "en"):
            app.set_ui_lang(lang)
            for mode in ("light", "dark"):
                app.set_theme_mode(mode)
                app.switch_tab("mix")
                root.geometry(f"{int(1280 * wp_const.CS)}x{int(840 * wp_const.CS)}+0+0")
                set_window_scale(max(1.0, 1.75 / wp_const.CS), root, force=True)
                root.update_idletasks()
                assert root.title() == wp_const.APP_DISPLAY
                assert app.wall_dir == str(wall) and app.st.get("wall_dir") == str(wall)
                if mode == "dark":
                    brand_label = next(l for l in labels(app.titlebar) if l.cget("text") == wp_const.APP_WORDMARK)
                    brand, nav = brand_label.master, app.nav_items["mix"].master
                    assert wp_const.APP_NAME_ZH in texts(brand)
                    # At effective 175% DPI the shorter compact mark must not collide with centered nav.
                    assert brand.winfo_width() >= brand.winfo_reqwidth(), (brand.winfo_width(), brand.winfo_reqwidth())
                    assert brand.winfo_x() + brand.winfo_width() < nav.winfo_x(), (brand.winfo_x(), brand.winfo_width(), nav.winfo_x())
                    # Repeat at the declared minimum window width, preserving nav and controls.
                    root.geometry(f"{int(1000 * wp_const.CS)}x{int(660 * wp_const.CS)}+0+0")
                    root.update_idletasks()
                    assert brand.winfo_x() + brand.winfo_width() < nav.winfo_x(), (brand.winfo_x(), brand.winfo_width(), nav.winfo_x())
                    right = [w.winfo_x() for w in app._tb_icon_btns if w.master is app.titlebar]
                    right.append(app._vinyl_search_trigger.winfo_x())
                    assert nav.winfo_x() + nav.winfo_width() < min(right), (nav.winfo_x(), nav.winfo_width(), min(right))
                else:
                    brand_label = next(l for l in labels(app.titlebar) if l.cget("text") == "YONDERLIGHT · 彼方")
                    assert brand_label.winfo_manager() == "pack"
                    assert brand_label.winfo_width() >= brand_label.winfo_reqwidth()
                app.switch_tab("settings")
                root.update_idletasks()
                assert any(wp_const.APP_DISPLAY in t for t in texts(app.page_settings))
                assert wp_const.APP_CREDIT in texts(app.page_settings)
                app.switch_tab("about")
                root.update_idletasks()
                assert wp_const.APP_DISPLAY in texts(app.page_about)
                assert any(wp_const.APP_CREDIT in t for t in texts(app.page_about))
                assert wp_tray.tray_tooltip_text({"auto_rotate": False}).startswith(wp_const.APP_DISPLAY + " · ")
        assert not errors, errors
        print(f"PASS 2205 brand: both languages/themes, title/about/settings/tray, 175% geometry (system CS={wp_const.CS}), portable new default & configured dir intact.")
    finally:
        app._quitting = True
        app._pump_pause()
        root.destroy()
