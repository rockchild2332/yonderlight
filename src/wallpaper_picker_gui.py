# -*- coding: utf-8 -*-
"""Echo's Wallpaper - 桌面壁纸挑选器主程序（窗口装配、核心协调与入口）。"""
import ctypes, functools, gc, json, os, queue, sys, threading, time, traceback
import tkinter as tk
from tkinter import filedialog, messagebox

_SMOKE_TEST, _SMOKE_TMP = "--smoke-test" in sys.argv, None
if _SMOKE_TEST:
    import tempfile
    _SMOKE_TMP = tempfile.TemporaryDirectory(prefix="wp_smoke_test_")
    _sd, _sa, _sw = (os.path.join(_SMOKE_TMP.name, x) for x in ("data", "appdata", "wall"))
    for _d in (_sd, _sa, _sw):
        os.makedirs(_d, exist_ok=True)
    os.environ["WP_DATA_DIR"], os.environ["APPDATA"] = _sd, _sa
    os.environ["WP_TRIAL_WALL_DIR"] = _sw
    with open(os.path.join(_sd, "settings.json"), "w", encoding="utf-8") as _sf:
        json.dump({"wall_dir": _sw, "auto_rotate": False, "favorites": []}, _sf)

import wp_apply as _wp_apply, wp_desktop as _wp_desktop, wp_discovery as _wp_discovery, wp_i18n as _wp_i18n
import wp_gallery as _wp_gallery, wp_gallery_view as _wp_gallery_view, wp_grid_view as _wp_grid_view
import wp_hero_view as _wp_hero_view, wp_pages_view as _wp_pages_view, wp_preview as _wp_preview
import wp_rotation_view as _wp_rotation_view, wp_scheduler as _wp_scheduler, wp_search_view as _wp_search_view
import wp_settings, wp_settings_view as _wp_settings_view
import wp_source_pexels, wp_source_unsplash, wp_sources as _wp_sources  # noqa: F401
import wp_net as _wp_net, wp_render as _wp_render, wp_theme as _wp_theme, wp_tray as _wp_tray, wp_util as _wp_util
from wp_const import APP_DISPLAY, APP_USER_MODEL_ID, CS, DATA_DIR, ICO_FILE, WALL_DIR_DEFAULT, check_wall_dir
from wp_i18n import t as _t
from wp_net import http_get, log
from wp_render import CardSkin, CardView, make_app_icon
from wp_settings import load_settings, save_settings
from wp_sources import SRC_NAMES, bing_api_window, bing_archive_update
from wp_theme import _resolve_theme
from wp_tray import tray_status_text
from wp_util import Animator, CARD_PAD, _set_taskbar, _set_window_icon, _toplevel_hwnd, _win_restore, _work_area
from wp_wall import partial_fail_note, set_wallpaper_per_monitor_fits, set_wallpaper_smart
from wp_widgets import FlatButton

_ThumbPool, _ITASK_DISPID_STOP = _wp_grid_view.ThumbPool, _wp_desktop._ITASK_DISPID_STOP
_com_hresult, _is_access_denied = _wp_desktop._com_hresult, _wp_desktop._is_access_denied


def _quiet(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except Exception:
        return None
def _call(obj, attr, *args, **kwargs):
    try:
        return getattr(obj, attr)(*args, **kwargs)
    except Exception:
        return None
def _source_sid_from_filename(label): return _wp_gallery.source_sid_from_stem(label)
def _ctrl_of(obj, attr, cls):
    c = obj.__dict__.get(attr)
    if c is None:
        c = obj.__dict__[attr] = cls(obj)
    return c
def _ctrl_attr_prop(inst_attr, ctrl_cls, field, default=None):
    return property(lambda self: getattr(_ctrl_of(self, inst_attr, ctrl_cls), field, default),
                    lambda self, val: setattr(_ctrl_of(self, inst_attr, ctrl_cls), field, val))


class App:
    GAP, MIN_CARD_W, MAX_CARD_W = int(14 * CS), int(240 * CS), int(540 * CS)
    HERO_DWELL = _wp_hero_view.HeroController.HERO_DWELL
    CHIP_DEFS, CHIP_QUERY = _wp_search_view.SearchController.CHIP_DEFS, _wp_search_view.SearchController.CHIP_QUERY
    Q_PLACEHOLDER, SEARCH_HIST_MAX = _wp_search_view.SearchController.Q_PLACEHOLDER, _wp_search_view.SearchController.SEARCH_HIST_MAX
    _event_pump_ready, _PUMP_MAX_TASKS, _PUMP_MAX_MS, _PUMP_TRAY_MS = False, 8, 4.0, 400
    _VIRT_BUFFER = _wp_grid_view.GridController._VIRT_BUFFER
    card_w, card_h, cols, _row_h = int(262 * CS), int(148 * CS), 4, int(148 * CS) + 2 * CARD_PAD

    # 类级默认属性：同时服务运行态初始值与 App.__new__(App) 测试桩
    _boot_services_started = _searching = _discovery_main_pending = _ph_active = False
    _smoke_test = _quitting = _rotate_manual_ok = _maxed = _diag_running = False
    _theme_watch_pending = _theme_watch_paused = _ui_wake_pending = _pump_fast = False
    busy = _lb_open = _cleanup_legacy_task_done = _load_pending = False
    _page_fresh, _search_page, _pump_interval = True, 1, 60
    _boot_ts = _mode_status_tick = _tray_tip_tick = _scroll_page = 0.0
    _load_seq = _ui_dropped = _content_w = _content_h = _last_w = hwnd = _hero_gen = _card_gen = _vis_r0 = _vis_r1 = 0
    _tab, _src_filter, theme_mode, ui_scheme, _mode_before_schedule, _search_src = "mix", "all", "light", "parchment", "online", "搜索"
    _search_q = wall_dir = _gallery_tag = _settings_load_source = ""
    st = _theme_chip = _gallery_toolbar = _gallery_index = _pin_queue = _favio_status = _settings_recover_row = status_var = None
    _history_save_pending = _tray_svc = _tray = _tray_icon = sched_switch = _mode_buttons = _rotate_clock = _rotator_wake = None
    _key_test_btns = _sched_add_win = _theme_watch_after = _pump_job = _ui_wake_fn = _ui_queue = _resize_job = _last_place = None
    _virt_job = _hero_item = _scroll_target = _func_scroll_target = _hero_pil = _hero_rejob = _hero_cta_items = _q_hist_win = None
    _sched_row_idx = _save_dir_title = _local_dir_title = autostart_sw = autostart_status = _startup_show_row = startup_show_sw = None

    def __init__(self, root, minimized=False):
        self.root, self._minimized_launch, self._boot_ts = root, minimized, time.time()
        self.st = load_settings()
        _wp_i18n.set_lang(self.st.get("ui_lang", "auto"))
        self._settings_load_source = wp_settings.settings_load_status()
        self.st["run_started_at"], self.anim = self._boot_ts, None
        self._wall_dir_fallback = None
        wd = str(self.st.get("wall_dir") or WALL_DIR_DEFAULT)
        if not check_wall_dir(wd):
            if check_wall_dir(WALL_DIR_DEFAULT):
                self._wall_dir_fallback, wd = wd, WALL_DIR_DEFAULT
            else:
                wd = os.path.join(DATA_DIR, "wallpapers")
                os.makedirs(wd, exist_ok=True)
        self.wall_dir = wd
        self._gallery_index, self._pin_queue = _wp_gallery.GalleryIndex(), _wp_gallery.PinQueue()
        self.items, self._last_items, self._hero_pool, self._pager_items, self._lb_nav_items = [], [], [], [], []
        try:
            _sr = self.st.get("seen")
            self._seen = [str(s) for s in _sr if s is not None][-400:] if isinstance(_sr, (list, tuple)) else []
        except Exception as _e:
            log(f"seen 载入异常，已重置为空: {_e!r}")
            self._seen = []
        self._busy_lock, self._data_lock = threading.Lock(), threading.Lock()
        self._apply_lock = _wp_apply.APPLY_LOCK
        self._thumb_pool = _ThumbPool()
        self.card_w, self.card_h, self.cols = int(262 * CS), int(148 * CS), 4
        self.skin, self._row_h = CardSkin(self.card_w, self.card_h), self.card_h + 2 * CARD_PAD
        self.nav_items, self._src_dots, self._mode_buttons = {}, {}, {}
        self._ui_queue = queue.Queue(maxsize=2048)
        self._rotator_wake = threading.Event()
        self.q_var, self.mode_status_var = tk.StringVar(), tk.StringVar(value="")
        self.rotate_var = tk.BooleanVar(value=self.st.get("auto_rotate", False))
        self.iv = tk.StringVar(value=str(self.st.get("interval_min", 60)))
        self.net_mode, self.status_var = tk.StringVar(value="auto"), tk.StringVar(value=_t("就绪", "Ready"))
        self.theme_mode = _resolve_theme(self.st.get("theme_mode", "light"))
        pal = _wp_theme.resolve_palette(self.theme_mode)
        self.ui_scheme, self._cur_theme = pal.scheme, pal.name
        _wp_theme.apply_palette(pal)
        self._pump_job = None; self._pump_fast = False
        self._build_ui()
        self._smoke_test, self._tab = _SMOKE_TEST, "mix"
        self.seg.set_key("mix")
        self._update_save_dir_btn()
        if self._wall_dir_fallback:
            self.status_var.set(_t("⚠ 原壁纸目录不可用({old})，本次已改存 {new}", "⚠ Wallpaper folder unavailable ({old}), saving to {new}", old=self._wall_dir_fallback, new=self.wall_dir))
        self._announce_settings_load()
        if self._smoke_test: return
        for _fn in (self._apply_net_mode, self._setup_tray): _fn()
        # Portable or parallel launches must not take over another installation's
        # registry entry or delete the legacy scheduled task automatically.
        if "--repair-startup" in sys.argv:
            self._repair_autostart()
            threading.Thread(target=self._cleanup_legacy_task, daemon=True).start()
        self.root.after_idle(self._load_first)
        threading.Thread(target=self._bing_archive_job, daemon=True).start()

    def _bing_archive_job(self):
        """启动后台服务扇出与 Bing 归档增量更新（只扇出一次）。"""
        if not self._boot_services_started:
            self._boot_services_started = True
            for tgt in (self.rotator, self._wake_watch): threading.Thread(target=tgt, daemon=True).start()
            if self._minimized_launch: threading.Thread(target=self._boot_wallpaper_guard, daemon=True).start()
            self._ui(self._rearm_theme_watch)
        try:
            if not _wp_sources.source_on("b"):
                log("bing archive skipped: source off"); return
            total, added = bing_archive_update(_quiet(bing_api_window, 8) or [])
            if added:
                self._ui(lambda: self.status_var.set(_t("Bing 归档已更新：+{added} 张（本地共 {total} 张，随使用持续积累）", "Bing archive updated: +{added} ({total} total)", added=added, total=total)))
        except Exception as e:
            log(f"bing archive job fail {e}\n{traceback.format_exc()[-600:]}")

    def _wake_watch(self):
        _wp_desktop._wake_watch(lambda: self._ui(self._bring_to_front),
                                boot_ts=self._boot_ts or time.time(),
                                wake_sock=_wp_desktop.current_instance_socket())
    def _boot_wallpaper_guard(self): _wp_desktop._boot_wallpaper_guard()

    def _bring_to_front(self):
        was_hidden = not bool(_call(self.root, "winfo_viewable"))
        try:
            self._make_window_visible()
            self.root.lift(); self.root.focus_force(); self.anim.resume()
            self.root.attributes("-topmost", True)
            self.root.after(200, lambda: self.root.attributes("-topmost", False))
        except Exception:
            pass
        if was_hidden: self._resume_from_tray()

    def _resume_from_tray(self):
        """窗口从托盘/最小化恢复后的统一拉起动作。"""
        self._hero_timer_reset(); self._pump_resume(); self._theme_watch_paused = False
        try:
            if _resolve_theme(self.theme_mode) != self._cur_theme: self.rebuild_ui(self.theme_mode)
        except Exception as e:
            log(f"resume theme re-resolve fail: {e}")
        self._rearm_theme_watch()
        vinyl = getattr(self, "_vinyl_ctrl_inst", None)
        if vinyl is not None: _quiet(vinyl.resume_artwork)

    def _make_window_visible(self):
        try:
            self.root.deiconify(); self.root.attributes("-alpha", 1.0)
            _set_taskbar(self.hwnd, APP_DISPLAY, show_in_taskbar=True); _win_restore(self.hwnd)
        except Exception:
            log(f"make window visible fail {traceback.format_exc()[-300:]}")

    def _build_ui(self):
        """构建无边框主窗口、恢复几何记忆、绑定全局快捷键与事件驱动 UI 泵。"""
        self.anim = _wp_util.ANIM = Animator(self.root, fps=60)
        self.root.title(APP_DISPLAY)
        W0, H0, min_w, min_h = int(1280 * CS), int(840 * CS), int(1000 * CS), int(660 * CS)
        sx, sy, sw, sh = _work_area()
        min_w, min_h = min(min_w, sw), min(min_h, sh)
        wg = self.st.get("win_geom") if isinstance(self.st, dict) else None
        wg = wg if isinstance(wg, dict) else {}
        maxed = bool(wg.get("maxed"))
        _rw, _rh = _quiet(int, wg.get("w")), _quiet(int, wg.get("h"))
        W0 = max(min_w, min(sw, _rw if (_rw and _rw > 0) else W0))
        H0 = max(min_h, min(sh, _rh if (_rh and _rh > 0) else H0))
        _rx, _ry = _quiet(int, wg.get("x")), _quiet(int, wg.get("y"))
        wx = max(sx, min(sx + max(0, sw - W0), sx + (sw - W0) // 2 if _rx is None else _rx))
        wy = max(sy, min(sy + max(0, sh - H0), sy + max(0, (sh - H0) // 2) if _ry is None else _ry))
        self._win_w0, self._win_h0, self._win_x0, self._win_y0, self._maxed = W0, H0, wx, wy, maxed
        self._resize_edge, self._drag_off, self._resize_geom = "", None, None
        self.root.minsize(min_w, min_h)
        self.root.configure(bg=_wp_theme.current_palette().win_bg)
        self.root.overrideredirect(True)
        self.root.geometry(f"{sw}x{sh}+{sx}+{sy}" if maxed else f"{W0}x{H0}+{wx}+{wy}")
        self.root.update_idletasks()
        self.hwnd = _toplevel_hwnd(self.root)
        def _taskbar_setup():
            _set_window_icon(self.hwnd, ICO_FILE)
            _set_taskbar(self.hwnd, APP_DISPLAY, show_in_taskbar=not self._minimized_launch)
        self.root.after(80, _taskbar_setup)
        self.root.bind("<Motion>", self._on_root_motion)
        for ev, fn in (("<Button-1>", self._on_root_press), ("<B1-Motion>", self._on_root_drag),
                       ("<ButtonRelease-1>", self._on_root_release)):
            self.root.bind(ev, fn, add="+")
        self.root.bind("<<UiPump>>", lambda _e: self._pump_ui(from_event=True))
        self._ui_wake_fn = lambda: self.root.event_generate("<<UiPump>>", when="tail")
        self._kb_binds = [self.root.bind_all(ev, self._on_kb) for ev in (
            "<slash>", "<Control-k>", "<Control-K>", "<Escape>",
            "<r>", "<R>", "<g>", "<G>", "<Left>", "<Right>", "<Control-Left>", "<Control-Right>")]
        self._build_tree()
        if maxed:
            _quiet(_wp_util.set_window_scale, _wp_util.compute_win_scale(sw, sh, maxed=True), self.root, force=True)
        self._pump_ui()

    def _build_tree(self):
        """构建可换肤重建的主界面控件树。"""
        self.anim.stop_all()
        _wp_util.clear_scale_listeners()
        self._grid_ctrl.clear_card_pool()
        self._hero_ctrl.reset_canvas_state()
        for _attr, _meth in (("_vinyl_ctrl_inst", "reset_state"), ("_settings_ctrl_inst", "reset_ui_refs"),
                             ("_rotation_ctrl_inst", "reset_ui_refs"), ("_search_ctrl_inst", "reset_ui_refs"),
                             ("_gallery_ctrl_inst", "reset_ui_refs")):
            _call(self.__dict__.get(_attr), _meth)
        for _c in list(self.root.winfo_children()):
            if not isinstance(_c, tk.Toplevel):
                _c.destroy()
        gc.collect()
        main = _wp_pages_view.build_chrome_and_gallery(self)
        _wp_pages_view.build_functional_pages(self, main)
        self._update_autostart_ui()
        self._update_local_dir_btn()
        self._update_save_dir_btn()

    def rebuild_ui(self, new_theme=None, force=False):
        rebuilt = _wp_pages_view.rebuild_ui(self, self.theme_mode if new_theme is None else new_theme, force=force)
        if rebuilt: gc.collect(1)
        return rebuilt
    def toggle_theme(self): return _wp_pages_view.toggle_theme(self)
    def set_ui_scheme(self, scheme, toggle_tone=False): return _wp_pages_view.set_ui_scheme(self, scheme, toggle_tone=toggle_tone)

    def set_ui_lang(self, mode):
        """切换界面语言模式并持久化，写盘或重建失败自动回滚。"""
        norm = _wp_i18n.normalize_lang_mode(mode)
        st = self.st if isinstance(self.st, dict) else {}
        prev_mode = _wp_i18n.normalize_lang_mode(st.get("ui_lang", _wp_i18n.get_lang_mode()))
        st["ui_lang"] = norm
        if self.save() is False:
            st["ui_lang"] = prev_mode
            _wp_i18n.set_lang(prev_mode)
            return False
        _wp_i18n.set_lang(norm)
        _quiet(getattr(_wp_render, "clear_hover_bake_cache", lambda: None))
        try:
            self.rebuild_ui(force=True)
        except Exception as ex:
            st["ui_lang"] = prev_mode
            _wp_i18n.set_lang(prev_mode)
            _quiet(self.save)
            _quiet(getattr(_wp_render, "clear_hover_bake_cache", lambda: None))
            try:
                self.rebuild_ui(force=True)
            except Exception as rollback_error:
                log(f"set_ui_lang: rollback rebuild fail {rollback_error}")
            log(f"set_ui_lang: 重建失败已回滚 {ex}")
            raise
        self._refresh_tray_status()
        if self._tray_svc is not None:
            _call(self._tray_svc, "refresh_menu")
        lbl = _t("简体中文", "English")
        msg = (_t("界面语言已设为跟随系统（{l}）", "Language set to Auto ({l})", l=lbl)
               if norm == "auto" else _t("界面语言已切换为简体中文", "Language switched to English"))
        self._set_status(msg)
        return True

    def set_theme_mode(self, mode):
        """切换黑白外观模式，先重建成功再落盘并更新主题轮询定时器。"""
        mode = _resolve_theme(mode)
        scheme = "vinyl" if mode == "dark" else "parchment"
        if mode == self.theme_mode:
            if mode != self._cur_theme: self.rebuild_ui(mode)
            if hasattr(self, "_rearm_theme_watch"): self._rearm_theme_watch()
            return
        _prev_mode, _prev_scheme = self.theme_mode, getattr(self, "ui_scheme", "parchment")
        self.theme_mode, self.ui_scheme = mode, scheme
        self.st["theme_mode"], self.st["ui_scheme"] = mode, scheme
        try:
            self.rebuild_ui(mode)
        except Exception as ex:
            self.theme_mode, self.ui_scheme = _prev_mode, _prev_scheme
            self.st["theme_mode"], self.st["ui_scheme"] = _prev_mode, _prev_scheme
            log(f"set_theme_mode: 重建失败已回滚（未落盘）{ex}")
            raise
        self.save()
        if hasattr(self, "_rearm_theme_watch"): self._rearm_theme_watch()

    def _rearm_theme_watch(self):
        if self._theme_watch_paused or self._quitting: return
        if self._theme_watch_after is not None:
            _call(self.root, "after_cancel", self._theme_watch_after); self._theme_watch_after = None
        self._theme_watch_pending = False
        if getattr(self, "theme_mode", "auto") not in ("auto", "time"): return
        try:
            self._theme_watch_after = self.root.after(60000, self._theme_watch)
        except Exception as e:
            self._theme_watch_after, self._theme_watch_pending = None, True
            log(f"theme watch 排期失败(将由 UI 泵重试): {e}")

    # 以下 3 个控制器入口保留显式定义以兼容外部源码检查
    def export_favorites(self): return _ctrl_of(self, "_settings_ctrl_inst", _wp_settings_view.SettingsController).export_favs()
    export_favs = export_favorites
    def sched_rule_add(self): return _ctrl_of(self, "_rotation_ctrl_inst", _wp_rotation_view.RotationController).sched_rule_add()
    def undo_wallpaper(self): return _ctrl_of(self, "_rotation_ctrl_inst", _wp_rotation_view.RotationController).undo_wallpaper()

    # ---------- 发现流与加载协调 ----------
    def _bump_load_req(self):
        self._load_seq = int(self._load_seq or 0) + 1
        return self._snapshot_load_req()
    def _snapshot_load_req(self):
        return _wp_discovery.snapshot_load_req({
            "id": int(self._load_seq or 0), "searching": bool(self._searching),
            "theme": self._theme_chip, "tab": self._tab, "src": self._src_filter,
            "page": int(self._search_page or 1), "q": self._search_q or "",
        })
    def _load_req_ok(self, req): return _wp_discovery.load_req_ok(req, self._snapshot_load_req())
    def _visible_items(self, items):
        seq = list(items or [])
        if isinstance(self.st, dict):
            raw = self.st.get("hidden_sids") or []
            hid = {str(x) for x in raw if x} if isinstance(raw, (list, tuple, set)) else set()
            return [it for it in seq if str((it or {}).get("sid") or "") not in hid] if hid else seq
        return _quiet(_wp_sources.drop_hidden_items, seq) or seq
    def _spawn_load_page(self, req=None):
        req = self._bump_load_req() if req is None else req
        threading.Thread(target=self._load_page, args=(req,), daemon=True).start()
        return req
    def _commit_discovery_result(self, items, req, status=None, search_src=None):
        def job(r=req, batch=list(items or []), stxt=status, src=search_src):
            if r is not None and not self._load_req_ok(r):
                return
            batch = self._visible_items(batch)
            with self._data_lock:
                self._seen = (self._seen + [it["sid"] for it in batch if (it or {}).get("sid")])[-400:]
            if src:
                self._search_src = src
            if stxt:
                self.status_var.set(stxt)
            self._render_grid(batch, req=r)
            self._discovery_main_pending = False
        self._ui(job)
    def _set_src_filter(self, key):
        if key == self._src_filter and not self._searching:
            return
        self._src_filter = key
        self._paint_chips()
        if self._searching:
            self._searching = False
            self._apply_tab_chrome("mix")
        req = self._bump_load_req()
        self._show_grid_loading(
            _t("正在加载多源融合…", "Loading curated mix…") if key == "all"
            else _t("正在加载 {src}…", "Loading {src}…", src=SRC_NAMES.get(key, key)), req=req)
        self._spawn_load_page(req) if key == "all" else threading.Thread(
            target=self._load_source, args=(key, req), daemon=True).start()
    def _exit_search_mode(self):
        self._searching, self._theme_chip, self._search_page, self._src_filter = False, None, 1, "all"
        self._paint_chips(); self._ph_on(); self._apply_tab_chrome("mix")
        req = self._bump_load_req()
        self._show_grid_loading(_t("正在加载多源融合…", "Loading curated mix…"), req=req)
        self._spawn_load_page(req)
    def _acquire_busy(self):
        with self._busy_lock:
            if self.busy:
                self._load_pending = True
                return False
            self.busy = True
            return True
    def _release_busy_and_flush(self):
        with self._busy_lock:
            self.busy, pending, self._load_pending = False, self._load_pending, False
        if pending:
            self._spawn_load_page()
    def _load_source(self, key, req=None):
        req = self._snapshot_load_req() if req is None else req
        if not self._load_req_ok(req) or not self._acquire_busy():
            return
        try:
            self._fetch_source(key, req)
        finally:
            self._release_busy_and_flush()
    def _fetch_source(self, key, req=None):
        if (req is not None and not self._load_req_ok(req)) or self._src_filter != key or self._tab != "mix":
            return
        with self._data_lock:
            seen_snap = list(self._seen)
        got = _wp_discovery.fetch_single_source(key, seen=seen_snap, local_dir=self.st.get("local_dir", ""))
        self._commit_discovery_result(got.get("items") or [], req, status=got.get("status") or "")
    def _append_cards(self, items, status_fn):
        items = self._visible_items(items)
        with self._data_lock:
            cur = {it["sid"] for it in self._last_items}
            add = [it for it in items if it["sid"] not in cur]
            if not add:
                return
            self._last_items = self.items = self._last_items + add
            self._seen = (self._seen + [it["sid"] for it in add])[-400:]
            total_len = len(self._last_items)
        self._update_content_size(total_len)
        self._place_grid_window()
        self._sync_cards()
        self.status_var.set(status_fn(add))
    def _append_skypixel(self, base_items, req=None):
        if req is not None and (req.get("searching") or req.get("mode") != "browse" or req.get("src") != "all"):
            return
        try:
            with self._data_lock:
                seen_snap = list(self._seen)
            items = self._visible_items(_wp_discovery.fetch_sky_append(seen=seen_snap))
        except Exception as ex:
            log(f"append skypixel fail {ex}")
            return
        if items:
            self._ui(lambda: self._append_cards(
                items, lambda _a: _t("多源融合 · {n} 张", "Curated mix · {n} items", n=len(self._last_items)))
                if (req is None or self._load_req_ok(req))
                and self._tab == "mix" and self._src_filter == "all" and not self._searching else None)
    def _append_theme_slow(self, q, page, base_items, req=None):
        try:
            got = _wp_discovery.fetch_theme_slow(q, page=page)
            items, note = self._visible_items(got.get("items") or []), got.get("note") or ""
        except Exception as ex:
            log(f"theme slow fail: {ex}"); items, note = [], ""
        def job():
            if (self._tab != "mix" or not self._searching or not self._theme_chip
                    or self._search_q != q or self._search_page != page): return
            if req is not None and not self._load_req_ok(req): return
            if req is not None and self._discovery_main_pending: self._ui(job); return
            if items:
                with self._data_lock: empty_now = not self._last_items
                if empty_now or not base_items:
                    self._search_src = _t("主题池 · {n}", "Theme · {n}", n=note or _t("天镜", "SkyPixel"))
                    self._render_grid(items, req=req)
                else:
                    merged = _wp_discovery.merge_append(self._last_items, items)
                    self._append_cards(merged, lambda _a: _t(
                        "{s}+{m} · 共 {n} 张", "{s}+{m} · {n} total",
                        s=self._search_src, m=note, n=len(self._last_items)))
            elif not base_items:
                self._render_grid([], req=req)
                self.status_var.set(_t("「{q}」暂无更多结果，换个主题或词试试",
                                       'No more results for "{q}", try another topic', q=q))
        self._ui(job)

    def _load_page(self, req=None):
        if self._tab != "mix": return
        req = self._snapshot_load_req() if req is None else req
        if not self._load_req_ok(req) or not self._acquire_busy(): return
        tab_at_start, self._discovery_main_pending = self._tab, True
        _empty = lambda r, msg: (self.status_var.set(msg), self._render_grid([], req=r),
                                 setattr(self, "_discovery_main_pending", False)) if self._load_req_ok(r) else None
        _slow = lambda its: threading.Thread(
            target=self._append_theme_slow, args=(req.get("q"), req.get("page") or 1, its, req), daemon=True).start()
        try:
            lbl = (_t("搜索中…", "Searching…") if self._searching else
                   (_t("正在加载多源融合…", "Loading curated mix…") if self._src_filter == "all"
                    else _t("正在加载 {s}…", "Loading {s}…", s=SRC_NAMES.get(self._src_filter, self._src_filter))))
            self._show_grid_loading(lbl, req=req)
            with self._data_lock: seen_snap = list(self._seen)
            plan = _wp_discovery.plan_page_load(req, seen=seen_snap, local_dir=self.st.get("local_dir", ""))
            if tab_at_start != self._tab or not self._load_req_ok(req): return
            kind = plan.get("kind")
            if kind == "single":
                self._commit_discovery_result(plan.get("items") or [], req, status=plan.get("status") or ""); return
            items = self._visible_items(plan.get("items") or [])
            if kind == "theme":
                self._ui(lambda c=req.get("theme"), r=req: self.status_var.set(
                    _t("主题「{c}」加载中…", 'Loading "{c}"…', c=c)) if self._load_req_ok(r) else None)
            elif kind == "search":
                if plan.get("ok") is False:
                    self._ui(lambda r=req, m=plan.get("empty_status"): _empty(r, m)); return
                self._ui(lambda r=req, qq=req.get("q"), h=plan.get("hint") or "", n=plan.get("bing_count") or 0:
                         self.status_var.set(_t(
                             "搜索「{qq}」{h}（本地 Bing {n} 张）…", 'Searching "{qq}"{h} ({n} local Bing)…',
                             qq=qq or _t("风景", "landscape"), h=h, n=n)) if self._load_req_ok(r) else None)
            if plan.get("wait_slow"):
                self._ui(lambda r=req: self.status_var.set(
                    _t("主题快源暂无结果，正在等待慢速图源…", "Waiting for additional sources…")) if self._load_req_ok(r) else None)
                self._discovery_main_pending = False
                if plan.get("schedule_slow"): _slow(items)
                return
            if not items:
                msg = plan.get("empty_status") or _t("「」暂无结果，换个词或点「换一批」", "No results yet — try another keyword or Shuffle")
                self._ui(lambda r=req, m=msg: _empty(r, m)); return
            self._commit_discovery_result(items, req, search_src=plan.get("search_src"))
            if plan.get("schedule_slow"): _slow(items)
            if plan.get("append_sky") and not req.get("searching"):
                threading.Thread(target=self._append_skypixel, args=(items, req), daemon=True).start()
        except Exception as ex:
            msg = str(ex)
            hint = (_t("（图源连接失败，请切换「网络」档位或稍后重试）", " (Connection failed, check network settings or retry)")
                    if any(k in msg for k in ("SSL", "timed out", "EOF", "getaddrinfo", "10060", "Tunnel")) else "")
            def _fail(m=_t("加载失败{h}: {e}", "Load failed{h}: {e}", h=hint, e=msg[:120]), tab=tab_at_start, r=req):
                if r is not None and not self._load_req_ok(r): return
                self.status_var.set(m)
                if tab == self._tab: self._render_grid([], req=r)
                self._discovery_main_pending = False
            self._ui(_fail)
        finally:
            self._release_busy_and_flush()

    def _load_first(self):
        self.switch_tab(self._tab) if threading.current_thread() is threading.main_thread() else self._ui(lambda: self.switch_tab(self._tab))
    # ---------- 设置保存、设壁纸与预览 ----------
    def _report_save_fail(self, fallback=None):
        msg = self._settings_block_text(fallback or _t("⚠ 设置保存失败，请检查磁盘/权限", "⚠ Failed to save settings; check disk/permissions"))
        self._set_status(msg) if threading.current_thread() is threading.main_thread() else _quiet(self._ui, lambda m=msg: self._set_status(m))
        return msg
    def save(self):
        try:
            raw = self.iv.get() if threading.current_thread() is threading.main_thread() else self.st.get("interval_min", 60)
            self.st["interval_min"] = max(10, int(raw))
        except (ValueError, tk.TclError) as e:
            log(f"save interval fail {e}")
        _quiet(self.st.__setitem__, "seen", list(self._seen)[-400:])
        if not save_settings(self.st):
            self._report_save_fail()
            return False
        self._apply_bak_warning()
        self._sync_settings_recovery_ui()
        return True

    def _save_ok(self):
        try:
            return _wp_gallery.save_succeeded(self.save())
        except Exception as e:
            log(f"save raised {e}")
            return False
    def _save_then(self, ok_msg):
        if self.save() is False:
            return False
        if ok_msg:
            self._set_status(ok_msg)
        self._apply_bak_warning()
        return True
    def _set_status(self, msg):
        self._settings_ui(lambda: _quiet(self.status_var.set, msg) if self.status_var is not None else None)
    def refresh(self):
        if self._tab == "gallery":
            self._show_gallery(rescan=True); return
        self.status_var.set(_t("加载中…", "Loading…"))
        self._spawn_load_page()
    def shuffle_batch(self):
        if self._tab == "mix" and self._searching: self._search_page += 1
        self.refresh()
    def _after_wall_applied(self, refresh_tray=False):
        self._invalidate_gallery_after_apply()
        if refresh_tray: self._refresh_tray_status()
        _call(self._rotation_ctrl, "refresh_monitor_preview")
        if getattr(self, "ui_scheme", "parchment") == "vinyl": _call(self._vinyl_ctrl, "refresh_fav")
    def apply_now(self, item):
        if not self._apply_lock.acquire(blocking=False):
            self.status_var.set(_t("上一个「设为壁纸」还在进行中，请稍候…", "Another wallpaper is still being applied…"))
            return
        self.status_var.set(_t("正在设为壁纸：{l}…", "Applying wallpaper: {l}…", l=item.get("label", "")[:24]))
        try:
            threading.Thread(target=self._apply_bg, args=(item,), daemon=True).start()
        except Exception as ex:
            log(f"apply thread start fail {ex}"); _quiet(self._apply_lock.release)
            self.status_var.set(_t("设壁纸失败: 系统线程资源不足，请稍候重试", "Failed to apply wallpaper: thread limit reached"))

    def _apply_bg(self, item):
        stat = lambda s: self._ui(lambda m=s: self.status_var.set(m))
        try:
            self.st["rotate_inflight"] = time.time()
            self._refresh_tray_status()
            stat(_t("正在设为壁纸：{l}…", "Applying wallpaper: {l}…", l=item.get("label", "")[:24]))
            result = _wp_apply.apply_manual(item, self.wall_dir, st=self.st)
            if not result.get("ok"):
                err = result.get("error") or _t("应用失败", "Apply failed")
                log(f"apply fail {err}"); stat(_t("设壁纸失败: {e}", "Failed to apply wallpaper: {e}", e=str(err)[:100])); return
            _wp_apply.finalize_success(result, self.st, self.wall_dir)
            try:
                self.st["last_rotate"] = time.time()
                self.st.pop("next_rotate_attempt", None); self.st.pop("rotate_fused", None)
                if self.st.get("auto_rotate"):
                    self.st["rotate_next_at"] = self.st["last_rotate"] + _wp_scheduler.interval_seconds(self.st)
                saved = self.save() is not False
            except Exception as ex:
                log(f"apply: 更新轮换基准失败 {ex}"); saved = False
            self.wake_rotator()
            if saved:
                _wp_apply.cleanup_after_save(self.wall_dir, self.st)
                stat(_t("已设为壁纸：{l}{n}", "Wallpaper applied: {l}{n}",
                        l=item.get("label", "")[:24], n=result.get("note") or partial_fail_note()))
            else:
                stat(_t("壁纸已更换，但设置未能保存", "Wallpaper applied, but settings failed to save"))
            self._ui(self._after_wall_applied)
        except Exception as ex:
            log(f"apply fail {ex}"); stat(_t("设壁纸失败: {e}", "Failed to apply wallpaper: {e}", e=str(ex)[:100]))
        finally:
            _quiet(self.st.pop, "rotate_inflight", None)
            self._refresh_tray_status(); _quiet(self._apply_lock.release)

    def preview(self, item):
        _wp_preview.open_preview(_wp_preview.PreviewHost(
            root=self.root, card_w=self.card_w, card_h=self.card_h,
            get_open=lambda: self._lb_open, set_open=lambda v: setattr(self, "_lb_open", v),
            data_lock=self._data_lock, get_last_items=lambda: self._last_items,
            set_nav_items=lambda items: setattr(self, "_lb_nav_items", items),
            get_nav_items=lambda: self._lb_nav_items, apply_now=self.apply_now,
            toggle_fav=self.toggle_fav, ui=self._ui, is_fav=self._is_item_favorited), item, download=http_get)

    # ---------- 轮换调度协调 ----------
    def wake_rotator(self):
        if self._rotator_wake is not None:
            self._rotator_wake.set()
    def _refresh_tray_status(self):
        def _do():
            if self._tray_svc is not None:
                _call(self._tray_svc, "refresh_tooltip")
            _quiet(self._refresh_mode_status)
            if (self._tray_svc is not None and isinstance(self.st, dict)
                    and self.st.get("auto_rotate") and self._pump_job is None and not self._quitting):
                self._pump_fast = False
                self._pump_job = _call(self.root, "after", 15000, self._pump_ui)
        _do() if threading.current_thread() is threading.main_thread() else _quiet(self._ui, _do)
    def rotate_now(self, from_favs=False, manual=True):
        threading.Thread(target=self._rotate_job,
                         kwargs={"from_favs": from_favs, "manual": manual}, daemon=True).start()
    def _rotate_job(self, from_favs=False, manual=False):
        def _on_success():
            if manual:
                self._rotate_manual_ok = True
                self.wake_rotator()
            self._ui(lambda: self._after_wall_applied(refresh_tray=True))
        return _wp_scheduler.rotate_job(
            self.st, self.wall_dir, lock=self._apply_lock, from_favs=from_favs,
            gallery_provider=self._gallery_items, save_fn=self.save, on_success=_on_success,
            log_fn=log, ui_fn=lambda s: self._ui(lambda m=s: self.status_var.set(m)),
            on_state_change=self._refresh_tray_status)
    def rotator(self):
        clock = self._rotate_clock or _wp_scheduler.RotateClock(self.st)
        self._rotate_clock = clock
        def _consume_manual():
            ok, self._rotate_manual_ok = self._rotate_manual_ok, False
            return bool(ok)
        _wp_scheduler.run_rotate_loop(
            clock, lambda: self.st, self._rotate_job, log_fn=log, save_fn=self.save,
            ui_fn=lambda s: self._ui(lambda m=s: self.status_var.set(m)),
            stop_fn=lambda: self._quitting, manual_ok_fn=_consume_manual,
            on_state_change=self._refresh_tray_status, wake_event=self._rotator_wake)

    # ---------- 事件驱动零空转 UI 泵 ----------
    def _ui(self, fn):
        """线程安全投递 UI 回调并按需事件唤醒主线程泵。"""
        try:
            self._ui_queue.put_nowait(fn)
        except queue.Full:
            self._ui_dropped += 1
            log(f"_ui queue full, dropped {self._ui_dropped} ui tasks -> discarded")
            return
        except Exception:
            return
        if self._quitting:
            return
        if threading.current_thread() is threading.main_thread():
            if self._pump_job is not None and not getattr(self, "_pump_fast", False):
                _call(self.root, "after_cancel", self._pump_job)
                self._pump_job = None
            if self._pump_job is None and not self._ui_wake_pending:
                self._ui_wake_pending = self._pump_fast = True
                try:
                    self._pump_job = self.root.after(0, self._pump_ui)
                except Exception:
                    self._ui_wake_pending = self._pump_fast = False
            return
        if self._event_pump_ready and not self._ui_wake_pending:
            self._ui_wake_pending = True
            try:
                self._ui_wake_fn() if self._ui_wake_fn is not None else setattr(self, "_ui_wake_pending", False)
            except Exception:
                self._ui_wake_pending = False

    def _pump_ui(self, from_event=False):
        """排空一批 UI 任务；无积压且无需倒计时/托盘刷新时彻底停表。"""
        if from_event and self._pump_job is not None:
            _call(self.root, "after_cancel", self._pump_job)
        self._ui_wake_pending, self._pump_job, self._pump_fast = False, None, False
        t0, done = time.perf_counter(), 0
        while done < self._PUMP_MAX_TASKS and (time.perf_counter() - t0) * 1000.0 < self._PUMP_MAX_MS:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            done += 1
            try:
                fn()
            except Exception as e:
                log(f"ui task fail {e}\n{traceback.format_exc()}")
        if self._theme_watch_pending:
            try:
                self._rearm_theme_watch()
            except Exception as e:
                log(f"theme watch retry fail: {e}")
        now_m, visible = time.monotonic(), bool(_call(self.root, "winfo_viewable"))
        if visible and self._tab == "rotate" and not self._quitting and now_m - self._mode_status_tick >= 1.0:
            self._mode_status_tick = now_m
            _quiet(self._refresh_mode_status)
        svc, auto_rot = self._tray_svc, isinstance(self.st, dict) and bool(self.st.get("auto_rotate"))
        if svc is not None and auto_rot and now_m - self._tray_tip_tick >= 15.0:
            self._tray_tip_tick = now_m
            _call(svc, "refresh_tooltip")
        if self._quitting:
            return
        fast_needed = not self._event_pump_ready or not self._ui_queue.empty() or self._theme_watch_pending
        delay = (self._pump_interval if fast_needed
                 else (1000 if (visible and self._tab == "rotate")
                       else (15000 if (svc is not None and auto_rot) else None)))
        if delay is not None:
            self._pump_fast = bool(fast_needed and delay <= 60)
            self._pump_job = _call(self.root, "after", delay, self._pump_ui)

    def _pump_pause(self):
        self._pump_interval, self._pump_fast = self._PUMP_TRAY_MS, False
        if self._pump_job is not None:
            _call(self.root, "after_cancel", self._pump_job)
            self._pump_job = None
        if self._quitting:
            return
        svc, st = getattr(self, "_tray_svc", None), getattr(self, "st", None)
        delay = (self._pump_interval if not self._event_pump_ready
                 else (15000 if svc is not None and isinstance(st, dict) and st.get("auto_rotate") else None))
        if delay is not None:
            self._pump_job = _call(self.root, "after", delay, self._pump_ui)

    def _pump_resume(self):
        self._pump_interval = 60
        if self._quitting:
            return
        svc, st = getattr(self, "_tray_svc", None), getattr(self, "st", None)
        auto_rot = isinstance(st, dict) and bool(st.get("auto_rotate"))
        need_fast = not self._ui_queue.empty() or self._theme_watch_pending
        if self._pump_job is not None:
            if getattr(self, "_pump_fast", False) or not (need_fast or self._tab == "rotate"):
                return
            _call(self.root, "after_cancel", self._pump_job)
            self._pump_job = None
        delay = self._pump_interval if (need_fast or self._tab == "rotate") else (15000 if svc is not None and auto_rot else None)
        if delay is not None:
            self._pump_fast = bool(need_fast)
            self._pump_job = _call(self.root, "after", delay, self._pump_ui)

    # ---------- 系统托盘与生命周期 ----------
    def _setup_tray(self):
        try:
            icon_img = make_app_icon(64).convert("RGBA")
        except Exception as e:
            log(f"tray icon fail {e}")
            return
        cb = _wp_tray.TrayCallbacks(
            on_show=self._show_window, on_undo=self.undo_wallpaper, on_quit=self.quit_app,
            on_next=lambda: threading.Thread(target=self._rotate_job, kwargs={"manual": True}, daemon=True).start(),
            on_toggle_autostart=self.toggle_autostart, autostart_checked=self._autostart_state,
            status_text=lambda: tray_status_text(self.st), enqueue=self._ui,
            on_toggle_rotate=self._toggle_auto_rotate_from_tray,
            rotate_checked=lambda: bool(self.st.get("auto_rotate", False)),
            can_undo=self._can_undo_wallpaper, tooltip_text=lambda: _wp_tray.tray_tooltip_text(self.st))
        self._tray_svc = _wp_tray.TrayService(cb, icon_img)
        self._tray_icon, self._tray = self._tray_svc.setup(), self._tray_svc.thread
    def _show_window(self):
        try:
            self._make_window_visible(); self.root.lift(); self.root.focus_force()
            self.anim.resume(); self._resume_from_tray()
        except Exception:
            pass
    def _capture_win_geom(self):
        """记录当前可见窗口几何与最大化态到热配置。"""
        if not isinstance(self.st, dict) or self._smoke_test or not _call(self.root, "winfo_viewable"): return
        maxed = bool(getattr(self, "_maxed", False))
        w = int((getattr(self, "_win_w0", 0) if maxed else _call(self.root, "winfo_width")) or 0)
        h = int((getattr(self, "_win_h0", 0) if maxed else _call(self.root, "winfo_height")) or 0)
        if w >= 320 and h >= 240:
            x = int((getattr(self, "_win_x0", 0) if maxed else _call(self.root, "winfo_x")) or 0)
            y = int((getattr(self, "_win_y0", 0) if maxed else _call(self.root, "winfo_y")) or 0)
            self.st["win_geom"] = {"w": w, "h": h, "x": x, "y": y, "maxed": maxed}

    def quit_app(self):
        _quiet(self._capture_win_geom); _quiet(self.save); self._quitting = True
        self.wake_rotator(); _call(self.anim, "stop_all"); _quiet(self._theme_watch_pause); self._pump_pause()
        _call(self._tray_svc if self._tray_svc is not None else self._tray_icon, "stop")
        _call(self.root, "destroy")
    def on_close(self):
        if self._tray_icon:
            try:
                prev_g = self.st.get("win_geom") if isinstance(self.st, dict) else None
                _quiet(self._capture_win_geom)
                if isinstance(self.st, dict) and self.st.get("win_geom") != prev_g: _quiet(self.save)
                self.anim.pause(); self._hero_timer_pause(); self._theme_watch_pause(); self._pump_pause()
                vinyl = getattr(self, "_vinyl_ctrl_inst", None)
                if vinyl is not None: _quiet(vinyl.pause_artwork)
                self.root.withdraw()
                _quiet(getattr(_wp_render, "clear_hover_bake_cache", lambda: None))
                _quiet(self._grid_ctrl.clear_card_pool); _quiet(getattr(_wp_net, "_pool_clear", lambda: None))
                gc.collect(2)
                self.status_var.set(_t("已最小化到系统托盘，右键图标可退出", "Minimized to system tray — right-click icon to quit"))
                return
            except Exception:
                pass
        self.quit_app()


def _bind_ctrl_methods(cls, inst_attr, ctrl_cls, spec_str):
    """按 'app_name:ctrl_name' 或 'name' 批量绑定控制器方法，保留原签名。"""
    for tok in spec_str.split():
        app_name, ctrl_name = tok.split(":", 1) if ":" in tok else (tok, tok)
        target = getattr(ctrl_cls, ctrl_name)
        def _make(a=inst_attr, c=ctrl_cls, m=ctrl_name, t=target, n=app_name):
            @functools.wraps(t)
            def _wrapper(self, *args, **kwargs):
                return getattr(_ctrl_of(self, a, c), m)(*args, **kwargs)
            _wrapper.__name__ = n
            return _wrapper
        setattr(cls, app_name, _make())


# 统一装配 8 个控制器属性、6 个桥接字段及全部委托方法
for _pname, _iattr, _ccls, _attrs, _specs in (
    ("_chrome_ctrl", "_chrome_ctrl_inst", _wp_pages_view.WindowChromeController, (),
     "_drag_start:drag_start _drag_move:drag_move _on_root_motion:on_root_motion _on_root_press:on_root_press _on_root_drag:on_root_drag _on_root_release:on_root_release toggle_max minimize_win _theme_watch:theme_watch _theme_watch_pause:theme_watch_pause"),
    ("_grid_ctrl", "_grid_ctrl_inst", _wp_grid_view.GridController, (),
     "_paint_skeleton:paint_skeleton _start_skel_anims _skel_after _skel_pulse:skel_pulse _stop_skel_anims _stop_skeleton:stop_skeleton _show_grid_loading:show_grid_loading _place_grid_window:place_grid_window _on_wheel:on_wheel _on_func_resize:on_func_resize _on_func_canvas_resize:on_func_canvas_resize _on_func_wheel:on_func_wheel _on_canvas_jump:on_canvas_jump _on_canvas_resize:on_canvas_resize _compute_layout:compute_layout _cell_rect:cell_rect _update_content_size:update_content_size _place_card:place_card _compute_visible_range:compute_visible_range _schedule_virtualize:schedule_virtualize _flush_virtualize:flush_virtualize _release_card:release_card _release_all_cards:release_all_cards _bind:bind_card _make_card:make_card _retry_rejected_thumbs:retry_rejected_thumbs _sync_cards:sync_cards _relayout:relayout _empty_state:empty_state _render_grid:render_grid _thumb_still_wanted:thumb_still_wanted _load_thumb:load_thumb card_menu _copy_link:copy_link"),
    ("_hero_ctrl", "_hero_ctrl_inst", _wp_hero_view.HeroController, (("_hero_job", None),),
     "_draw_hero:draw_hero _hero_click:hero_click _hero_cta:hero_cta _hero_cta_apply:hero_cta_apply _sync_hero:sync_hero _hero_timer_reset:timer_reset _hero_timer_pause:timer_pause _hero_next:hero_next _hero_goto:hero_goto _build_pager:build_pager _paint_pager:paint_pager load_hero"),
    ("_vinyl_ctrl", "_vinyl_ctrl_inst", _wp_hero_view.VinylShowcaseController, (), ""),
    ("_search_ctrl", "_search_ctrl_inst", _wp_search_view.SearchController, (("_chip_widgets", None),),
     "_build_chips:build_chips _paint_chips:paint_chips _chip_search:chip_search _ph_on:ph_on _ph_off:ph_off _q_focus_in:q_focus_in _q_focus_out:q_focus_out _hist_widget_inside:hist_widget_inside _record_search_history:record_search_history _q_hist_show:q_hist_show _q_hist_hide:q_hist_hide _focus_search:focus_search _apply_tab_chrome:apply_tab_chrome _on_kb:on_kb _kb_nav_step:kb_nav_step switch_tab do_search"),
    ("_settings_ctrl", "_settings_ctrl_inst", _wp_settings_view.SettingsController,
     (("_src_switches", {}), ("_src_switch_status", {}), ("_src_weight_vars", {}), ("_key_summary", None)),
     "_refresh_theme_cards _settings_block_text _settings_ui _announce_settings_load _apply_bak_warning _sync_settings_recovery_ui _recover_corrupt_settings _update_save_dir_btn _update_local_dir_btn change_local_dir:pick_local_dir pick_local_dir _clear_local_dir change_wall_dir:pick_wall_dir pick_wall_dir open_wall_dir _mk_diag run_diag _show_diag_dialog import_favorites:import_favs import_favs _startup_show_flag _autostart_expected_cmd _autostart_registered _repair_autostart _cleanup_legacy_task _autostart_on _autostart_off _autostart_state toggle_autostart _toggle_autostart_main _update_autostart_ui _toggle_startup_show _apply_net_mode _on_net_mode _refresh_src_status _src_dot_color _build_src_switches _toggle_src _refresh_key_summary _open_key_dialog _commit_key _save_api_keys"),
    ("_rotation_ctrl", "_rotation_ctrl_inst", _wp_rotation_view.RotationController, (),
     "_set_auto_rotate_with_rollback:on_rotate_toggle on_rotate_toggle _toggle_auto_rotate_from_tray on_interval_change on_sched_toggle:_on_sched_toggle _on_sched_toggle _sync_rotation_mode_from_st on_rotation_mode:_set_rotation_mode _sync_sched_switch _apply_rotation_mode:_set_rotation_mode _set_rotation_mode _paint_mode_buttons _refresh_mode_status _refresh_sched_list sched_rule_del show_wall_history _restore_history_entry _copy_wall_history _set_wall_history _history_status _history_save_fail_text _history_stack_keys _retry_history_save _commit_history_save _restore_history_bg _can_undo_wallpaper"),
    ("_gallery_ctrl", "_gallery_ctrl_inst", _wp_gallery_view.GalleryController, (),
     "_fav_items:fav_items _mine_items:mine_items _gallery_mine_cache:gallery_mine_cache _gallery_items:gallery_items _gallery_display_items:gallery_display_items _refresh_gallery_toolbar:refresh_gallery_toolbar _show_gallery:show_gallery _commit_gallery_scan:commit_gallery_scan _on_gallery_tag:on_gallery_tag _open_hidden_list:open_hidden_list _restore_hidden_sid:restore_hidden_sid _queue_pin_items:queue_pin_items _retry_offline_pins:retry_offline_pins _enqueue_pin:enqueue_pin _on_pin_done:on_pin_done _edit_item_tags:edit_item_tags _save_item_tags:save_item_tags _hide_item:hide_item _drop_item_from_current_view:drop_item_from_current_view _refresh_after_gallery_edit:refresh_after_gallery_edit toggle_fav _is_item_favorited:is_item_favorited _invalidate_gallery_after_apply:invalidate_gallery_after_apply"),
):
    setattr(App, _pname, property(lambda self, a=_iattr, c=_ccls: _ctrl_of(self, a, c)))
    for _fld, _def in _attrs:
        setattr(App, _fld, _ctrl_attr_prop(_iattr, _ccls, _fld, _def))
    if _specs:
        _bind_ctrl_methods(App, _iattr, _ccls, _specs)

single_instance, _acquire_instance_file_lock = _wp_desktop.single_instance, _wp_desktop._acquire_instance_file_lock
_wake_existing_and_exit, _InstanceLock = _wp_desktop._wake_existing_and_exit, _wp_desktop._InstanceLock
_LOCK_PORT_BASE, _LOCK_FILE, _single_instance_keepalive = (
    _wp_desktop._LOCK_PORT_BASE, _wp_desktop._LOCK_FILE, _wp_desktop._single_instance_keepalive,
)


def main():
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception as e:
        log(f"SetCurrentProcessExplicitAppUserModelID fail {e}")
    minimized = "--minimized" in sys.argv
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        _quiet(lambda: ctypes.windll.user32.SetProcessDPIAware())
    lock = None if _SMOKE_TEST else single_instance()
    root = tk.Tk()
    _smoke_errors, _smoke_done = [], [False]
    def _smoke_tk_exc(exc, val, tb):
        _smoke_errors.append(val)
        log("Tk 回调异常:\n" + "".join(traceback.format_exception(exc, val, tb)))
    if _SMOKE_TEST:
        root.report_callback_exception = _smoke_tk_exc
        threading.excepthook = lambda args: _smoke_errors.append(args.exc_value)
    else:
        root.report_callback_exception = lambda *a: log("Tk 回调异常:\n" + "".join(traceback.format_exception(*a)))
    if minimized and not _SMOKE_TEST:
        root.withdraw()
        _quiet(root.attributes, "-alpha", 0.0)
    app = App(root, minimized=minimized)
    if _SMOKE_TEST:
        root.withdraw()
        _quiet(root.attributes, "-alpha", 0.0)
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        root.after(6000, lambda: (_smoke_done.__setitem__(0, True), root.destroy()))
        if os.environ.get("WP_SMOKE_TEST_INJECT") == "1":
            root.after(80, lambda: (_ for _ in ()).throw(RuntimeError("smoke inject")))
    else:
        root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.after_idle(lambda: setattr(app, "_event_pump_ready", True))
    root.mainloop()
    if lock is not None: _quiet(lock.close)
    if _SMOKE_TMP is not None: _SMOKE_TMP.cleanup()
    return 1 if (_SMOKE_TEST and (_smoke_errors or not _smoke_done[0])) else 0


if __name__ == "__main__":
    try:
        sys.exit(main() or 0)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
