# -*- coding: utf-8 -*-
"""Search UI patch: actual isolated Tk views, prompt/history and status routing."""
import json
import os
import sys
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory(prefix="echo2204_search_") as td:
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
    import wp_net, wp_sources, wp_wall, wp_i18n, wp_theme
    from wp_const import CS
    from wp_util import dyn_font, set_window_scale
    from wp_search_view import q_placeholder, is_placeholder_text, _OLD_PLACEHOLDERS

    def blocked(*_a, **_k):
        raise AssertionError("unexpected network")
    gui.http_get = wp_sources.http_get = wp_net.http_get = blocked
    wp_wall.set_wallpaper_win = wp_wall.set_wallpaper_smart = lambda *_a, **_k: True
    for name in ("_load_first", "_bing_archive_job", "_setup_tray", "_repair_autostart",
                 "_cleanup_legacy_task", "_load_page", "_load_source", "_wake_watch", "rotator"):
        setattr(gui.App, name, lambda *_a, **_k: None)
    root = tk.Tk()
    root.withdraw()
    errors = []
    root.report_callback_exception = lambda typ, val, tb: errors.append(repr(val))
    try:
        app = gui.App(root)
        app.wall_dir = str(wall)
        for lang in ("zh", "en"):
            app.set_ui_lang(lang)
            app.set_theme_mode("light")
            app.switch_tab("mix")
            root.update_idletasks()
            ctrl = app._search_ctrl
            old_saves = list(app.st.get("search_history", []))
            old_query = app.st.get("last_query")
            assert q_placeholder() == "What light through yonder window breaks?"
            assert app.q_var.get() == q_placeholder() and app._ph_active
            author, ghost = app._search_author_lbl, app._search_quote_lbl
            assert ghost.cget("text") == q_placeholder() and ghost.winfo_manager() == ""
            assert author.cget("text") == ("— 莎士比亚" if lang == "zh" else "— William Shakespeare")
            # At a generous width the attribution sits next to the quote, as an independent label.
            app.q_entry.winfo_width = lambda: int(1100 * CS)
            app._paint_search_author()
            assert author.winfo_manager() == "place"
            assert int(author.place_info()["x"]) > dyn_font(16).measure(q_placeholder())
            # Tiny windows keep the prompt/control layout uncluttered.
            app.q_entry.winfo_width = lambda: int(100 * CS)
            app._paint_search_author()
            assert author.winfo_manager() == ""
            app.q_entry.winfo_width = lambda: int(1100 * CS)
            app._paint_search_author()
            assert author.winfo_manager() == "place"
            for ph in (q_placeholder(), *_OLD_PLACEHOLDERS):
                assert is_placeholder_text(ph)
                app.q_var.set(ph)
                ctrl._ph_active = app._ph_active = False
                ctrl.do_search()
                ctrl.record_search_history(ph)
                assert app.st.get("search_history", []) == old_saves and app.st.get("last_query") == old_query
            ctrl.ph_on()
            ctrl.q_focus_in()
            assert not app.q_var.get() and not app._ph_active and not app._search_clear_btn.winfo_manager()
            assert ghost.winfo_manager() == author.winfo_manager() == "place"
            assert ghost.bind("<Button-1>")
            assert int(ghost.place_info()["x"]) >= 4  # caret remains unobscured
            ctrl.do_search()
            assert app.st.get("search_history", []) == old_saves and app.st.get("last_query") == old_query
            app.q_entry.insert(0, "m")  # first keystroke is real input, not appended to visible quote
            assert app.q_var.get() == "m" and ghost.winfo_manager() == author.winfo_manager() == ""
            app.q_entry.delete(0, "end")
            assert not app.q_var.get() and ghost.winfo_manager() == author.winfo_manager() == "place"
            app.q_entry.insert(0, "mountain")  # multi-character paste/IME-style commit
            assert app.q_var.get() == "mountain" and ghost.winfo_manager() == author.winfo_manager() == ""
            assert app._search_clear_btn.winfo_manager() == "pack"
            ctrl.q_focus_out()
            assert app.q_var.get() == "mountain"
            app.q_var.set("")
            ctrl.q_focus_out()
            assert app.q_var.get() == q_placeholder() and not app._search_clear_btn.winfo_manager()
            assert author.winfo_manager() == "place" and ghost.winfo_manager() == ""
            app._search_row.winfo_width = lambda: int(880 * CS)
            got = []
            app._toast.show = lambda msg, *_a, **_k: got.append(msg)
            status = "多源融合 · 73 张" if lang == "zh" else "Multi-source · 73 items"
            app.status_var.set(status)
            label = app._parchment_search_status
            assert label.winfo_manager() == "pack" and "73" in label.cget("text") and not got
            assert label.cget("bg") == wp_theme.current_palette().win_bg
            assert app._search_row.pack_slaves().index(label) < app._search_row.pack_slaves().index(app.q_entry)
            for scale in (1.0, 1.25, 1.65):
                set_window_scale(scale, root, force=True)
                app._search_row.winfo_width = lambda: int(230 * CS)
                app._set_parchment_search_status()
                if label.winfo_manager():
                    assert dyn_font(12).measure(label.cget("text")) <= int(230*CS*0.36)-int(16*CS)
                app._search_row.winfo_width = lambda: int(880 * CS)
                app._set_parchment_search_status()
                assert label.winfo_manager() == "pack"
            ctrl.q_focus_in()
            app.q_var.set("山川")
            assert app._search_clear_btn.winfo_manager() == "pack" and label.winfo_manager() == "pack"
            app.q_var.set("")
            ctrl.q_focus_out()
            assert not app._search_clear_btn.winfo_manager() and label.winfo_manager() == "pack"
            app._src_filter = "b"
            ctrl.paint_chips()
            assert label.winfo_manager() == "" and not label.cget("text")
            app.status_var.set("Bing · 14 张")  # legacy lower-level localized late append
            assert "14" in label.cget("text") and not got
            app.status_var.set("Bing 加载失败: error · 14 张")
            assert got[-1] == "Bing 加载失败: error · 14 张" and not label.winfo_manager()
            # A normal count never replaces/cancels a previously displayed warning.
            hides = []
            app._toast.hide = lambda *_a: hides.append(True)
            app.status_var.set("Bing · 15 张")
            assert not hides and "15" in label.cget("text")
            app._searching, app._search_src, app._search_page = True, "Bing + Pexels", 2
            app._last_items = [{}, {}, {}]
            msg = "Bing + Pexels · 3 张 · 第 2 页" if lang == "zh" else "Bing + Pexels · 3 items · Page 2"
            app.status_var.set(msg)
            assert label.winfo_manager() == "pack" and "3" in label.cget("text")
            wrong = msg[:-2] + "3 页" if lang == "zh" else msg[:-1] + "3"
            app.status_var.set(wrong)
            assert got[-1] == wrong and not label.winfo_manager()
            app.status_var.set(msg.replace("· 3", "· 8"))
            assert got[-1] == msg.replace("· 3", "· 8") and not label.winfo_manager()
            app._toast.hide = lambda *_a: None  # existing hidden real window was never shown
            app._searching, app._last_items, app._src_filter = False, [], "all"
            set_window_scale(1.0, root, force=True)
            app.set_theme_mode("dark")
            root.update_idletasks()
            assert app._parchment_search_status is None and app._set_parchment_search_status is None
            assert app.q_var.get() == q_placeholder()
            dark_author = app._search_author_lbl
            assert dark_author.cget("text") == ("— 莎士比亚" if lang == "zh" else "— William Shakespeare")
            app.q_entry.winfo_width = lambda: int(1100 * CS)
            app._paint_search_author()
            assert dark_author.winfo_manager() == "place"
            dark_ghost = app._search_quote_lbl
            # Actual public UI path: expand dark search (automatically focuses and clears sentinel).
            app._toggle_vinyl_search(True)
            root.update_idletasks()
            assert app._vinyl_search_open and app._vinyl_search_bar.winfo_manager() == "pack"
            assert not app.q_var.get() and not app._ph_active
            assert dark_ghost.winfo_manager() == dark_author.winfo_manager() == "place"
            app._search_ctrl.set_search_ambient_bg("#202623")
            assert dark_ghost.cget("bg") == dark_author.cget("bg") == "#202623"
            app.q_entry.winfo_width = lambda: int(100 * CS)
            app._paint_search_author()
            assert dark_ghost.winfo_manager() == "place" and dark_author.winfo_manager() == ""
            assert int(dark_ghost.place_info()["width"]) <= int(100*CS) - int(dark_ghost.place_info()["x"])
            app.q_entry.winfo_width = lambda: int(1100 * CS)
            app._paint_search_author()
            assert dark_author.winfo_manager() == "place"
            app.q_entry.insert(0, "山")
            assert app.q_var.get() == "山" and dark_ghost.winfo_manager() == dark_author.winfo_manager() == ""
            app.q_entry.delete(0, "end")
            assert not app.q_var.get() and dark_ghost.winfo_manager() == dark_author.winfo_manager() == "place"
            app.q_entry.insert(0, "海边的风景")
            assert app.q_var.get() == "海边的风景" and dark_ghost.winfo_manager() == dark_author.winfo_manager() == ""
            app.q_entry.delete(0, "end")
            app._search_ctrl.q_focus_out()
            assert dark_author.winfo_manager() == "place" and dark_ghost.winfo_manager() == ""
            dark_font = str(app.q_entry.cget("font"))
            dark_toasts = []
            app._toast.show = lambda msg, *_a, **_k: dark_toasts.append(msg)
            app.status_var.set(status)
            assert dark_toasts == [status]
            app.set_theme_mode("light")
            root.update_idletasks()
            assert str(app.q_entry.cget("font")) == dark_font
        assert not errors, errors
        print("PASS 2206 search: actual dark expand and both themes, empty focused quote+author ghost, typing/paste/delete, ambient/narrow width, no history pollution, inline count and Toast routing.")
    finally:
        app._quitting = True
        app._pump_pause()
        root.destroy()
