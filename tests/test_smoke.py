# -*- coding: utf-8 -*-
"""Fresh public UI smoke; --english-smoke intentionally tests a cold English process."""
import os
import sys
import json
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory(prefix="yonder_public_cold_") as directory:
    p = Path(directory)
    for sub in ("data", "wall", "appdata"):
        (p / sub).mkdir()
    lang = "en" if "--english-smoke" in sys.argv else "zh"
    os.environ.update(WP_DATA_DIR=str(p/"data"), WP_TRIAL_WALL_DIR=str(p/"wall"), APPDATA=str(p/"appdata"), WP_UI_LANG=lang)
    (p/"data"/"settings.json").write_text(json.dumps({"wall_dir":str(p/"wall"),"ui_lang":"auto","auto_rotate":False,"theme_mode":"light"}), encoding="utf-8")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"src"))
    import tkinter as tk
    import wallpaper_picker_gui as G, wp_i18n, wp_sources, wp_net, wp_wall, wp_theme
    def forbid(*_a,**_k): raise AssertionError("unexpected external effect in cold smoke")
    def noop(*_a,**_k): pass
    wp_net.http_get=G.http_get=wp_sources.http_get=forbid
    wp_wall.set_wallpaper_win=wp_wall.set_wallpaper_smart=forbid
    for n in ("_load_first","_start_background_services","_setup_tray","_repair_autostart","_cleanup_legacy_task","_load_page","_load_source","_wake_watch","rotator"):
        setattr(G.App,n,noop)
    G._set_taskbar=G._set_window_icon=noop
    root=tk.Tk();root.withdraw();root.attributes("-alpha",0.0)
    errors=[];root.report_callback_exception=lambda typ,val,tb:errors.append(repr(val))
    def texts(w):
        out=[]
        try:out.append(str(w.cget("text")))
        except tk.TclError:pass
        for sub in w.winfo_children():out.extend(texts(sub))
        return out
    try:
        app=G.App(root);root.update_idletasks();root.update()
        assert wp_i18n.current_lang()==lang and set(wp_sources.SOURCES)=={"w","l"}
        assert app.wall_dir==str(p/"wall")
        for mode in ("vinyl","parchment"):
            from wp_pages_view import set_ui_scheme
            set_ui_scheme(app,mode,toggle_tone=True);root.update_idletasks();root.update()
            assert wp_theme.current_palette().scheme==mode
            for tab in ("mix","gallery","rotate","settings","about"):
                app.switch_tab(tab);root.update_idletasks();root.update()
                assert app._tab==tab
            assert set(app._src_switches)=={"w","l"}
            about=texts(app.page_about);assert any("DESIGNED BY ECHO" in v for v in about)
            assert not any(any(old in v for old in ("Pexels","Unsplash","SkyPixel","Picsum","Bing")) for v in texts(app.page_settings))
        assert not errors,errors
        print("PASS public cold-start",lang,"both themes/five views, no old providers, no real IO")
    finally:
        app._quitting=True;app._pump_pause();root.destroy()
