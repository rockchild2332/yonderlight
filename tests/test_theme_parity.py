# -*- coding: utf-8 -*-
"""Real isolated Tk: identical loading/no-results recovery without stale vinyl actions."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

with tempfile.TemporaryDirectory(prefix="wp_theme_parity_") as td:
    base = Path(td)
    data, wall, appdata = (base / n for n in ('data', 'wall', 'appdata'))
    for path in (data, wall, appdata): path.mkdir()
    os.environ.update(WP_DATA_DIR=str(data), WP_TRIAL_WALL_DIR=str(wall), APPDATA=str(appdata), WP_UI_LANG='en')
    (data / 'settings.json').write_text(json.dumps({'wall_dir':str(wall), 'theme_mode':'light', 'ui_lang':'en',
                                                    'auto_rotate':False, 'favorites':[]}), encoding='utf-8')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
    import tkinter as tk
    import wallpaper_picker_gui as gui
    import wp_net, wp_wall, wp_sources
    from wp_widgets import FlatButton
    from wp_grid_helpers import resolve_empty_state_spec
    from PIL import Image
    def blocked(*a, **kw): raise AssertionError('network/system wallpaper unexpectedly called')
    def noop(*a, **kw): pass
    wp_net.http_get = gui.http_get = wp_sources.http_get = blocked
    wp_wall.set_wallpaper_win = wp_wall.set_wallpaper_smart = blocked
    for name in ('_load_first','_start_background_services','_setup_tray','_repair_autostart','_cleanup_legacy_task',
                 '_load_page','_load_source','_wake_watch','rotator'):
        setattr(gui.App, name, noop)
    gui._set_taskbar = gui._set_window_icon = noop
    root = tk.Tk(); root.withdraw(); root.attributes('-alpha', 0.0)
    errors = []
    root.report_callback_exception = lambda typ,val,tb: errors.append(repr(val))
    def descendants(w):
        for ch in w.winfo_children():
            yield ch
            yield from descendants(ch)
    def actions(w):
        return {ch._text:ch for ch in descendants(w) if isinstance(ch, FlatButton)}
    def texts(w):
        return [str(ch.cget('text')) for ch in descendants(w) if isinstance(ch, tk.Label)]
    try:
        app=gui.App(root)
        app._ui = lambda fn: fn()
        app._gallery_index = None
        app._thumb_pool.submit = lambda *a,**kw: True
        p=wall/'fixture.jpg'; Image.new('RGB',(64,40),(50,80,90)).save(p)
        item={'sid':'l-theme-fixture','label':'Fixture','author':'Test','thumb':str(p),'full':str(p),'path':str(p),
              'w':64,'h':40,'_offline':True,'source':'local'}
        observed=[]
        app.apply_now=lambda it: observed.append(('apply',it['sid']))
        app.toggle_fav=lambda it: observed.append(('favorite',it['sid']))
        app.preview=lambda it: observed.append(('preview',it['sid']))
        app.card_menu=lambda event,it: observed.append(('menu',it['sid']))
        root.deiconify(); root.geometry('1150x800'); root.update_idletasks()
        for lang in ('en','zh'):
            app.set_ui_lang(lang)
            signatures={}
            for theme in ('light','dark'):
                app.set_theme_mode(theme); app.switch_tab('mix'); root.update_idletasks()
                dark=theme=='dark'; ctrl=app._vinyl_ctrl if dark else None
                if dark:
                    ctrl._load_main_artwork=noop; ctrl._prefetch_filmstrip=noop
                app._render_grid([dict(item)])
                if dark:
                    assert ctrl._cur_item()['sid']==item['sid'] and ctrl._status_view is None
                    ctrl._apply_current(); ctrl._toggle_fav_current(); ctrl._on_main_click(); ctrl._on_main_menu(None)
                    assert [a for a,_sid in observed[-4:]]==['apply','favorite','preview','menu']
                obsolete=app._snapshot_load_req(); req=app._bump_load_req()
                app._show_grid_loading('Theme loading fixture', req=req)
                root.update_idletasks()
                assert not app._last_items and not app.items
                grid=app._grid_ctrl
                if dark:
                    assert not grid._skel_active and grid._skel_cv is None and not grid._skel_after_jobs
                    assert not any(app.anim.is_animating(k) for k in ('skel_sweep','skel_breathe'))
                    grid.paint_skeleton()  # even a direct legacy call may not render hidden vinyl skeleton
                    assert not grid._skel_active and grid._skel_cv is None
                    assert ctrl._cur_item() is None and ctrl._status_view.winfo_manager()=='place'
                    assert 'Theme loading fixture' in texts(ctrl._status_view)
                    count=len(observed); ctrl._apply_current(); ctrl._toggle_fav_current(); ctrl._on_main_click(); ctrl._on_main_menu(None)
                    assert len(observed)==count, 'stale artwork actionable during loading'
                    assert not actions(ctrl._status_view)
                else:
                    assert grid._skel_active and grid._skel_cv is not None and grid._skel_cv.winfo_exists()
                    assert app.anim.is_animating('skel_breathe')
                app._render_grid([dict(item)],req=obsolete)
                assert not app._last_items
                if dark: assert ctrl._cur_item() is None
                app._render_grid([dict(item)],req=req)
                if dark: assert ctrl._cur_item()['sid']==item['sid'] and ctrl._status_view is None
                assert not grid._skel_active and grid._skel_cv is None and not grid._skel_after_jobs
                assert not any(app.anim.is_animating(k) for k in ('skel_sweep','skel_breathe'))
                signatures[theme]=[]
                for mode in ('mix','source','search','gallery','tag'):
                    if mode in ('gallery','tag'):
                        app.switch_tab('gallery')
                        app._gallery_tag='fixture tag' if mode=='tag' else ''
                    else:
                        app.switch_tab('mix')
                        app._searching=mode=='search'; app._search_q='fixture words'; app._src_filter='l' if mode=='source' else 'all'
                    app._render_grid([]); root.update_idletasks()
                    widget=ctrl._status_view if dark else app.grid_frame
                    _,title,sub,acts,_status=resolve_empty_state_spec(app)
                    assert title in texts(widget), (theme,mode,title,texts(widget))
                    assert set(actions(widget))=={a[0] for a in acts}, (theme,mode,actions(widget),acts)
                    if dark: assert ctrl._cur_item() is None and widget.winfo_manager()=='place'
                    signatures[theme].append((title,sub,list(actions(widget))))
                # Return nonempty gallery, then back to discovery and verify no overlay survives.
                app._render_grid([dict(item)])
                if dark: assert ctrl._status_view is None and ctrl._cur_item()['sid']==item['sid']
                app.switch_tab('mix'); app._render_grid([])
                widget=ctrl._status_view if dark else app.grid_frame
                next(b for b in actions(widget).values() if b._text==resolve_empty_state_spec(app)[3][1][0]).invoke()
                assert app._tab=='gallery'
            assert signatures['light']==signatures['dark'], (lang,signatures)
            # Cancel a pending sweep restart and rebuild black→white before its old timer would fire.
            app.set_theme_mode('light'); app.switch_tab('mix')
            app._show_grid_loading('Switch loading fixture',req=app._bump_load_req())
            grid=app._grid_ctrl; stale=[]
            grid._skel_after(lambda: stale.append('old restart'))
            pending=set(grid._skel_after_jobs)
            assert pending and pending.issubset(set(root.tk.call('after','info')))
            app.set_theme_mode('dark'); root.update_idletasks()
            assert not grid._skel_active and grid._skel_cv is None and not grid._skel_after_jobs
            assert pending.isdisjoint(set(root.tk.call('after','info')))
            app._show_grid_loading('Vinyl after switch',req=app._bump_load_req())
            assert not app._grid_ctrl._skel_active and app._grid_ctrl._skel_cv is None
            app.set_theme_mode('light'); app.switch_tab('mix')
            app._show_grid_loading('New white loading',req=app._bump_load_req())
            newgrid=app._grid_ctrl
            assert newgrid._skel_active and newgrid._skel_cv is not None
            time.sleep(.05); root.update()
            assert not stale, 'canceled skeleton restarted on new canvas'
            app._render_grid([])
            assert not newgrid._skel_active and newgrid._skel_cv is None and not newgrid._skel_after_jobs
            # Leaving the white gallery for any functional page must cancel its hidden skeleton.
            for origin in ('mix','gallery'):
                for target in ('rotate','settings','about'):
                    app.switch_tab(origin)
                    req=app._bump_load_req()
                    app._show_grid_loading('Leaving the gallery',req=req)
                    grid=app._grid_ctrl; stale=[]
                    assert grid._skel_active and app.anim.is_animating('skel_breathe')
                    grid._skel_after(lambda: stale.append('page restart'))
                    pending=set(grid._skel_after_jobs)
                    assert pending
                    app.switch_tab(target)
                    assert app._tab==target and not grid._skel_active and grid._skel_cv is None
                    assert not grid._skel_after_jobs and pending.isdisjoint(set(root.tk.call('after','info')))
                    assert not any(app.anim.is_animating(k) for k in ('skel_sweep','skel_breathe'))
                    app._show_grid_loading('Stale page load',req=req)
                    app._render_grid([dict(item)],req=req)
                    assert not grid._skel_active and grid._skel_cv is None and not app._last_items
                    time.sleep(.03); root.update()
                    assert not stale and not grid._skel_after_jobs
        assert not errors, errors
        print('PASS theme parity: zh/en × light/dark, source/search/archive/tag empty actions, stale req and old artwork action suppression, recovery; no hidden skeleton/timer after dark loading, theme switch, or leaving the gallery')
    finally:
        app._quitting=True; app._pump_pause(); root.destroy()