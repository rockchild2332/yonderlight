# -*- coding: utf-8 -*-
"""Real Tk public-edition workflow; no network, clipboard or OS wallpaper writes."""
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

with tempfile.TemporaryDirectory(prefix="yonder_public_flows_") as td:
    base = Path(td)
    data, wall, local, appdata = [base / p for p in ("data", "wall", "local", "appdata")]
    for p in (data, wall, local, appdata):
        p.mkdir()
    os.environ.update(WP_DATA_DIR=str(data), WP_TRIAL_WALL_DIR=str(wall), APPDATA=str(appdata),
                      WP_UI_LANG="en")
    (data / "settings.json").write_text(json.dumps({"wall_dir":str(wall), "local_dir":str(local),
        "theme_mode":"light", "ui_lang":"en", "auto_rotate":False, "favorites":[]}), encoding="utf-8")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import tkinter as tk
    from PIL import Image
    import wallpaper_picker_gui as gui
    import wp_sources, wp_net, wp_wall, wp_const, wp_discovery, wp_grid_helpers, wp_gallery
    import wp_apply, wp_history
    from wp_provenance import verified_provenance

    buf = io.BytesIO()
    Image.frombytes("RGB", (640, 360), __import__("random").Random(42).randbytes(640*360*3)).save(buf, "JPEG")
    jpeg = buf.getvalue()
    local_file = local / "Local.jpg"
    local_file.write_bytes(jpeg)
    full = "https://upload.wikimedia.org/wikipedia/commons/a/ab/Sample.jpg"
    thumb = "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/Sample.jpg/640px-Sample.jpg"
    template = dict(sid="w123", label="Synthetic Commons", author="Sample photographer",
        commons_verified=True, license_name="CC0 1.0",
        license_url="https://creativecommons.org/publicdomain/zero/1.0/",
        source_page="https://commons.wikimedia.org/wiki/File:Sample.jpg",
        full=full, thumb=thumb, w=640, h=360)
    requests, searched, applied, clipboard, failures = [], [], [], [], []
    def noop(*args, **kwargs): pass
    def blocked(*args, **kwargs):
        failures.append(("blocked", str(args)[:100]))
        raise AssertionError("unexpected OS/network call")
    def fixture(url, *args, **kwargs):
        if url in (full, thumb):
            requests.append(url)
            return jpeg
        if url == str(local_file) or (isinstance(url, str) and str(wall) in url and Path(url).is_file()):
            return Path(url).read_bytes()
        failures.append(("unexpected URL", url))
        raise AssertionError("unexpected URL: " + str(url))
    def search(key, q, *args, **kwargs):
        searched.append((key, q))
        return [dict(template), dict(template, sid="w124", commons_verified=False)] if q == "mountain" else []
    def stub_apply(data_bytes, path):
        assert Path(path).resolve().is_relative_to(wall.resolve()) and Path(path).is_file()
        assert data_bytes == jpeg
        applied.append(path)
        return {"test-monitor": path}
    wp_net.http_get = gui.http_get = wp_sources.http_get = fixture
    wp_sources.source_search = search
    wp_sources.mixed_pool = lambda **_k: [dict(template)]
    wp_sources.source_random = lambda *a, **k: [dict(template)]
    wp_wall.set_wallpaper_win = wp_wall.set_wallpaper_smart = blocked
    wp_wall.apply_fitted = stub_apply
    wp_wall.screen_res = lambda: (640, 360)
    for name in ("_load_first", "_start_background_services", "_setup_tray",
                 "_repair_autostart", "_cleanup_legacy_task", "_wake_watch", "rotator"):
        setattr(gui.App, name, noop)
    gui._set_taskbar = gui._set_window_icon = noop
    tk.Menu.tk_popup = noop
    root = tk.Tk()
    root.withdraw()
    root.attributes("-alpha", 0.0)
    root.clipboard_clear = noop
    root.clipboard_append = clipboard.append
    root.report_callback_exception = lambda typ, val, tb: failures.append(("Tk", repr(val)))
    def pump_until(pred, label, timeout=5):
        expiry = time.monotonic() + timeout
        while time.monotonic() < expiry:
            root.update()
            app._pump_ui()
            if pred():
                return
            time.sleep(.025)
        raise AssertionError(label + ": " + str(app.status_var.get()))
    def walk(w):
        for child in w.winfo_children():
            yield child
            yield from walk(child)
    def labels(w):
        out = []
        for c in walk(w):
            try: out.append(str(c.cget("text")))
            except tk.TclError: pass
        return out
    def menu_for(item):
        wp_grid_helpers.show_card_context_menu(app, SimpleNamespace(x_root=0,y_root=0), item, clipboard.append)
        menu = app._card_ctx_menu
        return menu, {menu.entrycget(i,"label"):i for i in range(menu.index("end")+1)}
    def invoke(item, label):
        menu, entries = menu_for(item)
        assert label in entries, entries
        menu.invoke(entries[label])
    def contains(sid):
        return any(x.get("sid") == sid for x in app._last_items)
    def close_preview():
        for child in root.winfo_children():
            if isinstance(child, tk.Toplevel):
                try: child.event_generate("<Escape>"); root.update()
                except tk.TclError: pass
                if child.winfo_exists():
                    child.destroy()
        app._lb_open = False
    try:
        app = gui.App(root)
        assert wp_const.DATA_DIR == str(data) and app.wall_dir == str(wall)
        assert verified_provenance(template)
        root.deiconify()
        root.geometry(f"{int(1180*wp_const.CS)}x{int(800*wp_const.CS)}+0+0")
        for mode in ("light", "dark"):
            app.set_theme_mode(mode)
            app.switch_tab("mix")
            pump_until(lambda: contains("w123"), mode + " initial discovery")
            ctrl = app._search_ctrl
            ctrl.focus_search()
            app.q_entry.delete(0, "end")
            app.q_entry.insert(0, "mountain")
            before = len(searched)
            ctrl.do_search()
            pump_until(lambda: len(searched)>before and contains("w123")
                       and not app._discovery_main_pending, mode + " actual search")
            assert searched[-1] == ("w","mountain") and app.st["last_query"] == "mountain"
            assert not contains("w124"), "unverified discovery item leaked"
            stale = app._snapshot_load_req()
            app._bump_load_req()
            assert not app._load_req_ok(stale)
            app._commit_discovery_result([dict(template,sid="w125")], stale, status="STALE")
            root.update(); app._pump_ui()
            assert contains("w123") and not contains("w125") and app.status_var.get() != "STALE"
            item = next(x for x in app._last_items if x.get("sid") == "w123")
            assert verified_provenance(item)
            if mode == "dark":
                assert app._vinyl_ctrl._cur_item()["sid"] == "w123"
            menu, actions = menu_for(item)
            assert set(("Set as Wallpaper","View Fullscreen","♥ Favorite","Tags / Categories",
                        "Dislike / Hide","Open Source Page ↗","Copy attribution and license")) <= set(actions), actions
            invoke(item, "Copy attribution and license")
            assert "Sample photographer" in clipboard[-1] and template["license_url"] in clipboard[-1]
            invoke(item, "♥ Favorite")
            assert app._is_item_favorited(item)
            invoke(item, "View Fullscreen")
            pump_until(lambda: app._lb_open and any(isinstance(c,tk.Toplevel) for c in root.winfo_children()),
                       mode + " fullscreen")
            pump_until(lambda: any(isinstance(c,tk.Toplevel) and "♥ Favorited" in labels(c)
                                   for c in root.winfo_children()), mode+" favorite state in preview")
            preview = next(c for c in root.winfo_children() if isinstance(c,tk.Toplevel)
                           and "♥ Favorited" in labels(c))
            fav_btn = next(w for w in walk(preview) if hasattr(w,"invoke") and w.cget("text")=="♥ Favorited")
            fav_btn.invoke()
            assert not app._is_item_favorited(item) and fav_btn.cget("text")=="♡ Favorite"
            fav_btn.invoke()
            assert app._is_item_favorited(item) and fav_btn.cget("text")=="♥ Favorited"
            closer = next(w for w in walk(preview) if hasattr(w,"invoke") and w.cget("text")=="Close")
            closer.invoke()
            pump_until(lambda: not app._lb_open and not preview.winfo_exists(), mode+" close preview")
            app.switch_tab("gallery")
            pump_until(lambda: contains("w123"), mode + " favorites archive")
            item = next(x for x in app._last_items if x.get("sid") == "w123")
            invoke(item, "Tags / Categories")
            dlg = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel) and "Tags / categories" in w.title())
            ent = next(w for w in walk(dlg) if isinstance(w,tk.Entry))
            ent.delete(0,"end"); ent.insert(0,"sample")
            btn = next(w for w in walk(dlg) if hasattr(w,"invoke") and "Save" in str(w.cget("text")))
            btn.invoke()
            assert "sample" in wp_gallery.tags_for_item(app.st, item)
            app._on_gallery_tag("sample")
            assert contains("w123")
            invoke(item, "Dislike / Hide")
            pump_until(lambda: not contains("w123") and "w123" in app.st.get("hidden_sids", []), mode+" hide")
            assert app._restore_hidden_sid("w123")
            pump_until(lambda: contains("w123"), mode+" restore")
            app._on_gallery_tag("")
            invoke(item, "Remove Favorite")
            assert not app._is_item_favorited(item)
            app.switch_tab("mix")
            pump_until(lambda: contains("w123"), mode + " after archive")
            item = next(x for x in app._last_items if x.get("sid") == "w123")
            count = len(applied)
            if mode == "dark":
                app._vinyl_ctrl._apply_current()
            else:
                invoke(item, "Set as Wallpaper")
            pump_until(lambda: len(applied)>count and not app._apply_lock.locked(),
                       mode + " actual Commons apply")
            assert "Wallpaper applied" in app.status_var.get(), app.status_var.get()
            assert requests and Path(applied[-1]).is_file()
            history = wp_history.history_for_gui(app.st)
            assert history[-1]["sid"]=="w123" and verified_provenance(history[-1])==verified_provenance(template)
            app._seen = []
            app._set_src_filter("l")
            pump_until(lambda: any(str(x.get("full"))==str(local_file) for x in app._last_items),
                       mode + " local discovery")
            local_item = next(x for x in app._last_items if str(x.get("full"))==str(local_file))
            assert not verified_provenance(local_item)
            count = len(applied)
            invoke(local_item, "Set as Wallpaper")
            pump_until(lambda: len(applied)>count and not app._apply_lock.locked(), mode+" actual local apply")
            assert not verified_provenance(wp_history.history_for_gui(app.st)[-1])
            assert local_file.read_bytes() == jpeg
            app.switch_tab("rotate")
            app.iv.set("45")
            assert app._rotation_ctrl.on_interval_change() and app.st["interval_min"] == 45
            assert app._rotation_ctrl.on_rotation_mode("favorites") and app.st["rotation_mode"] == "favorites"
            app.root.focus_get = lambda: None
            assert app._on_kb(SimpleNamespace(keysym="g",state=0)) == "break" and app._tab=="gallery"
            assert app._on_kb(SimpleNamespace(keysym="slash",state=0)) == "break"
            del app.root.focus_get
            app._rotation_ctrl.on_rotation_mode("online")
            print("PASS", mode, "search, preview, archive/favorite/tag/hide, real apply, local/Commons, rotation and shortcut")
        assert not failures, failures
        print("PASS public workflows (isolated data, no system changes)")
    finally:
        app._quitting=True
        app._pump_pause()
        root.destroy()







