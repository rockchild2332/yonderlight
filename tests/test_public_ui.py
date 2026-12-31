# -*- coding: utf-8 -*-
"""Public edition: isolated real Tk integration for both UI schemes and languages."""
import json
import os
import sys
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory(prefix="yonder_public_ui_") as td:
    base = Path(td)
    data, wall, appdata = (base / suffix for suffix in ("data", "wall", "appdata"))
    for d in (data, wall, appdata):
        d.mkdir()
    os.environ.update(WP_DATA_DIR=str(data), WP_TRIAL_WALL_DIR=str(wall), APPDATA=str(appdata), WP_UI_LANG="zh")
    (data / "settings.json").write_text(json.dumps({"wall_dir": str(wall), "theme_mode": "light", "ui_lang": "zh",
                                                   "auto_rotate": False, "favorites": []}), encoding="utf-8")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import tkinter as tk
    import wallpaper_picker_gui as gui
    import wp_const, wp_desktop, wp_net, wp_sources, wp_wall, wp_tray, wp_theme
    import wp_grid_helpers, wp_discovery
    from types import SimpleNamespace
    from wp_search_view import q_placeholder, is_placeholder_text, _OLD_PLACEHOLDERS
    from wp_util import dyn_font, set_window_scale
    def blocked(*_a, **_k): raise AssertionError("unexpected network")
    def noop(*_a, **_k): pass
    wp_net.http_get = gui.http_get = wp_sources.http_get = blocked
    wp_wall.set_wallpaper_win = wp_wall.set_wallpaper_smart = blocked
    for name in ("_load_first", "_start_background_services", "_setup_tray", "_repair_autostart",
                 "_cleanup_legacy_task", "_load_page", "_load_source", "_wake_watch", "rotator"):
        setattr(gui.App, name, noop)
    gui._set_taskbar = gui._set_window_icon = noop
    root = tk.Tk()
    root.withdraw()
    root.attributes("-alpha", 0.0)
    errors = []
    root.report_callback_exception = lambda typ, val, tb: errors.append(repr(val))
    def widgets(widget):
        for child in widget.winfo_children():
            yield child
            yield from widgets(child)
    def texts(widget):
        values = []
        for child in widgets(widget):
            try: values.append(str(child.cget("text")))
            except tk.TclError: pass
        return values
    forbidden = ("Bing", "Picsum", "SkyPixel", "Unsplash", "Pexels", "Configure…", "打开配置…")
    def clean(widget):
        assert not any(old in s for s in texts(widget) for old in forbidden), texts(widget)
    try:
        app = gui.App(root)
        assert wp_const.APP_DISPLAY == "Yonderlight · 彼方"
        assert wp_const.APP_NAME == "YonderlightPublic" and wp_const.APP_USER_MODEL_ID == "Echo.Yonderlight.Public"
        assert wp_desktop._LOCK_PORT_BASE != 48766 and wp_desktop._LEGACY_TASK_NAME != "EchoWallpaperStartup"
        assert wp_const.DATA_DIR == str(data) and app.wall_dir == str(wall)
        assert set(wp_sources.SOURCES) == {"w", "l"}, wp_sources.SOURCES
        root.deiconify()
        item = {"sid":"w123","label":"Synthetic image","author":"Sample photographer","commons_verified":True,
                "license_name":"CC0 1.0","license_url":"https://creativecommons.org/publicdomain/zero/1.0/",
                "source_page":"https://commons.wikimedia.org/wiki/File:Sample.jpg",
                "full":"https://upload.wikimedia.org/wikipedia/commons/a/ab/Sample.jpg",
                "w":1920,"h":1080,"source_credit":"malicious overwritten credit"}
        expected_credit = "Sample photographer · Wikimedia Commons · CC0 1.0 · " + item["source_page"] + " · " + item["license_url"]
        old_popup = tk.Menu.tk_popup
        tk.Menu.tk_popup = noop
        captured = []
        root.clipboard_clear = noop
        root.clipboard_append = captured.append
        try:
            wp_grid_helpers.show_card_context_menu(app, SimpleNamespace(x_root=0, y_root=0), item, blocked)
            menu=app._card_ctx_menu
            entries = {menu.entrycget(i, "label"): i for i in range(menu.index("end")+1)}
            assert "复制作者署名与许可" in entries and "打开来源页 ↗" in entries, entries
            menu.invoke(entries["复制作者署名与许可"])
            assert captured == [expected_credit]
        finally:
            tk.Menu.tk_popup = old_popup
        for lang in ("zh", "en"):
            app.set_ui_lang(lang)
            for mode in ("light", "dark"):
                app.set_theme_mode(mode)
                app.switch_tab("mix")
                root.geometry(f"{int(1280 * wp_const.CS)}x{int(840 * wp_const.CS)}+0+0")
                set_window_scale(max(1.0, 1.75 / wp_const.CS), root, force=True)
                root.update_idletasks()
                assert set(app._search_ctrl._chip_widgets) == {"all", "山岳", "海洋", "雾林", "夜空", "w", "l"}
                assert any(("公开版" if lang == "zh" else "PUBLIC") in s for s in texts(app.titlebar))
                clean(app.titlebar)
                ctrl = app._search_ctrl
                assert q_placeholder() == "What light through yonder window breaks?"
                assert app.q_var.get() == "" and app._ph_active
                if mode == "dark":
                    app._toggle_vinyl_search(True)
                    root.update_idletasks()
                    assert app._vinyl_search_open
                else:
                    ctrl.focus_search()
                assert app.q_var.get() == ""
                qe, author, hint = app.q_entry, app._search_author_lbl, app._search_hint_lbl
                assert hint.cget("text") == q_placeholder()
                assert author.cget("text") == ("— 莎士比亚" if lang == "zh" else "— William Shakespeare")
                qe.winfo_width = lambda: int(1200*wp_const.CS)
                app._paint_search_author()
                assert hint.winfo_manager() == "place" and author.winfo_manager() == "place"
                qe.winfo_width = lambda: int(100*wp_const.CS)
                app._paint_search_author()
                assert hint.winfo_manager() == "place" and author.winfo_manager() == ""
                qe.winfo_width = lambda: int(1200*wp_const.CS)
                for scale in (1.0, 1.5, 1.75):
                    set_window_scale(max(1.0, scale / wp_const.CS), root, force=True)
                    app._paint_search_author()
                    assert author.winfo_manager() == "place"
                    assert int(author.place_info()["x"]) > dyn_font(16 if mode=="light" else 15).measure(q_placeholder())
                old_history = list(app.st.get("search_history") or [])
                old_query = app.st.get("last_query")
                ctrl.do_search()
                assert list(app.st.get("search_history") or []) == old_history and app.st.get("last_query") == old_query
                for ph in (q_placeholder(), *_OLD_PLACEHOLDERS):
                    assert is_placeholder_text(ph)
                    ctrl._ph_active = app._ph_active = False
                    app.q_var.set(ph)
                    ctrl.do_search()
                    ctrl.record_search_history(ph)
                    assert list(app.st.get("search_history") or []) == old_history and app.st.get("last_query") == old_query
                ctrl.ph_on(); ctrl.q_focus_in()
                app._paint_search_author()
                assert not app.q_var.get() and hint.winfo_manager() == "place" and author.winfo_manager() == "place"
                qe.insert(0, "mountain")
                assert app.q_var.get() == "mountain" and app._search_clear_btn.winfo_manager() == "pack"
                assert hint.winfo_manager() == author.winfo_manager() == ""
                ctrl.q_focus_in()  # refocusing nonempty input must never erase it
                assert app.q_var.get() == "mountain"
                qe.delete(0, "end")
                assert app.q_var.get() == "" and hint.winfo_manager() == author.winfo_manager() == "place"
                ctrl.q_focus_out()
                assert app.q_var.get() == "" and hint.winfo_manager() == author.winfo_manager() == "place"
                clean(app.chips_row)
                old_random = wp_sources.source_random
                wp_sources.source_random = lambda *_a, **_k: []
                try:
                    empty = wp_discovery.fetch_single_source("w")
                finally:
                    wp_sources.source_random = old_random
                assert empty["items"] == []
                warning = empty["status"]
                assert ("授权" if lang=="zh" else "eligible") in warning, warning
                if mode == "dark":
                    captured_warning = []
                    app._toast.show = lambda msg, *_a, **_k: captured_warning.append(msg)
                    app.status_var.set(warning)
                    assert captured_warning[-1] == warning
                if mode == "light":
                    app._search_row.winfo_width = lambda: int(1100*wp_const.CS)
                    app._src_filter = "w"
                    app._searching = False
                    app._last_items = [item, item, item]
                    ctrl.paint_chips()
                    messages=[]
                    app._toast.show = lambda msg, *_a, **_k: messages.append(msg)
                    msg = "Wikimedia Commons · 3 张" if lang == "zh" else "Wikimedia Commons · 3 images"
                    app.status_var.set(msg)
                    assert app._parchment_search_status.winfo_manager() == "pack" and not messages
                    app.status_var.set(warning)
                    assert messages[-1] == warning and not app._parchment_search_status.winfo_manager()
                    app._src_filter = "all"
                    app._last_items = []
                if mode == "dark":
                    brand = next(c for c in widgets(app.titlebar) if isinstance(c, tk.Label) and c.cget("text") == wp_const.APP_WORDMARK).master
                    nav = app.nav_items["mix"].master
                    assert brand.winfo_x() + brand.winfo_width() < nav.winfo_x()
                    root.geometry(f"{int(1000 * wp_const.CS)}x{int(660 * wp_const.CS)}+0+0")
                    root.update_idletasks()
                    assert brand.winfo_x() + brand.winfo_width() < nav.winfo_x(), (brand.winfo_x(), brand.winfo_width(), nav.winfo_x())
                app.switch_tab("settings")
                root.update_idletasks()
                clean(app.page_settings)
                assert set(app._src_switches) == {"w", "l"}
                assert app._open_key_dialog("w") is False and app._commit_key("w", "dummy") is False
                app.switch_tab("about")
                root.update_idletasks()
                clean(app.page_about)
                assert any("DESIGNED BY ECHO" in s for s in texts(app.page_about))
                assert any(("公开版" if lang == "zh" else "PUBLIC EDITION") in s for s in texts(app.page_about))
                assert ("公开版" if lang == "zh" else "Public") in wp_tray.tray_tooltip_text({"auto_rotate": False})
        assert not errors, errors
        print("PASS public UI: Commons/local only; 2 themes x 2 languages, Shakespeare prompt/author/focus/history, status & warnings, public labels, key access denied, isolated identity.")
    finally:
        app._quitting = True
        app._pump_pause()
        root.destroy()
