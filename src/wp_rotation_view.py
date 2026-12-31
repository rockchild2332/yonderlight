# -*- coding: utf-8 -*-
"""轮换页去框化高定视图组件与轮换/时段/历史回退控制器（弹窗迁入 wp_dialogs）。"""
from wp_i18n import t as _trui
import io
import os
import threading
import time
import tkinter as tk
from PIL import Image, ImageDraw, ImageOps, ImageTk

from wp_const import CS
from wp_dialogs import _df, _pal, _wscale, open_sched_rule_dialog, show_history_dialog
import wp_history as _wp_history
from wp_net import log
import wp_rotation as _wp_rotation
import wp_scheduler as _wp_scheduler
import wp_sources as _wp_sources
from wp_theme import _hex2rgb, lerp_color
import wp_util as _wp_util
from wp_widgets import BrassScaleSlider, FlatButton
from wp_controls import CompactSwitch, RoundedButton, SegmentedControl
from wp_i18n import t
from wp_interactive_image import check_preview_pixels

_MISSING = object()
MODES = (
    ("online", "在线随机"), ("favorites", "仅收藏"), ("local", "仅本地"),
    ("mixed", "收藏+在线"), ("schedule", "时段主题"),
)
MODE_KEYS = tuple(k for k, _ in MODES)
MODE_LABEL = dict(MODES)
_MODE_EN = {"online": "Online", "favorites": "Favorites", "local": "Local", "mixed": "Mixed", "schedule": "Schedule"}


def mode_label(key):
    return t(MODE_LABEL.get(key, key), _MODE_EN.get(key, key))
_ROT_STEPS = [
    (10, "10m"), (15, "15m"), (30, "30m"), (45, "45m"),
    (60, "1h"), (120, "2h"), (240, "4h"), (720, "12h"),
]


def _quiet(fn, *args, **kwargs):
    """安全调用 UI/属性更新函数，忽略已销毁或桩对象异常。"""
    try:
        return fn(*args, **kwargs)
    except Exception:
        return None


def _format_interval(minutes):
    """将分钟数格式化为易读停留时长文案。"""
    try:
        m = max(1, int(minutes))
    except Exception:
        m = 60
    if m < 60:
        return _trui(f"{m} 分钟", f'{m} min')
    return _trui(f"{m // 60} 小时", f'{m // 60} hr') if m % 60 == 0 else _trui(f"{m // 60} 小时 {m % 60} 分", f'{m // 60} hr {m % 60} min')


def _rotate_countdown_text(st, now=None):
    try:
        from wp_tray import tray_status_text
        tray = str(tray_status_text(st, now=now) or "")
    except Exception:
        return ""
    if tray.startswith("运行中 · "):
        return tray[len("运行中 · "):]
    return tray.split(" · ", 1)[-1].strip() if " · " in tray else tray.strip()


def mode_status_text(st, match_fn=None, now=None):
    """生成轮换页状态栏文案（模式、命中时段与倒计时）。"""
    st = st if isinstance(st, dict) else {}
    mode = str(st.get("rotation_mode") or "").strip().lower()
    if mode not in MODE_LABEL:
        mode = "schedule" if st.get("theme_sched_on") else "online"
    extra = ""
    if mode == "schedule":
        q, win = (None, "")
        if callable(match_fn):
            res = _quiet(match_fn, st)
            if isinstance(res, tuple) and len(res) == 2:
                q, win = res
        extra = (_trui(" · 此刻 %s %s", ' · Now %s %s') % (win, q)) if q else _trui(" · 此刻未命中时段，将回退在线池", ' · No active rule; use online pool')
    auto = _trui("定时开", 'Scheduled on') if st.get("auto_rotate") else _trui("定时关", 'Scheduled off')
    text = _trui("当前模式：%s（%s）%s", 'Mode: %s (%s)%s') % (mode_label(mode), auto, extra)
    if st.get("auto_rotate"):
        cd = _rotate_countdown_text(st, now=now)
        if cd:
            text = "%s · %s" % (text, cd)
    return text


def build_mode_section(parent, st, on_mode, status_var):
    """兼容旧版调用：构建轮换模式选择区，返回 (card_frame, status_label, buttons_dict)。"""
    pal, px = _pal(), int(16 * CS)
    card = tk.Frame(parent, bg=pal.card_bg)
    card.pack(fill="x", pady=(0, int(12 * CS)))
    tk.Label(card, text=_trui("轮换模式", 'Rotation mode'), bg=pal.card_bg, fg=pal.ink, font=_df(15)).pack(
        anchor="w", padx=px, pady=(int(10 * CS), int(2 * CS)))
    tk.Label(card, text=_trui("定时与「立即换」按此选图；「换图库」仍是收藏+成品单次快捷", 'Controls scheduled and next wallpaper; archive shortcut stays separate'),
             bg=pal.card_bg, fg=pal.muted, font=_df(12)).pack(anchor="w", padx=px, pady=(0, int(4 * CS)))
    status = tk.Label(card, textvariable=status_var, bg=pal.card_bg, fg=pal.muted,
                      font=_df(13), anchor="w", justify="left")
    status.pack(fill="x", padx=px, pady=(int(4 * CS), int(6 * CS)))
    row = tk.Frame(card, bg=pal.card_bg)
    row.pack(fill="x", padx=px, pady=(0, int(10 * CS)))
    buttons = {}
    for key, title in MODES:
        btn = FlatButton(row, text=mode_label(key), command=lambda k=key: on_mode(k), bg=pal.elevated,
                         fg=pal.ink, hover_bg=pal.border_hl, hover_fg=pal.ink, font=_df(13), padx=10, pady=5)
        btn.pack(side="left", padx=(0, int(6 * CS)))
        buttons[key] = btn
    paint_mode_buttons(buttons, str((st or {}).get("rotation_mode") or "online"))
    return card, status, buttons


def paint_mode_buttons(buttons, mode):
    """刷新共享分段控件；兼容旧版独立按钮调用。"""
    mode = str(mode or "online")
    first = next(iter((buttons or {}).values()), None)
    if isinstance(first, SegmentedControl):
        target = mode if mode in MODE_KEYS else "online"
        if first.get_value() != target:
            first.set_value(target, notify=False)
        return
    pal = _pal()
    for key, btn in (buttons or {}).items():
        active = (key == mode)
        if hasattr(btn, "set_active"):
            _quiet(btn.set_active, active)
        elif hasattr(btn, "set_state"):
            kw = (dict(bg=pal.accent, fg=pal.accent_text, hover_bg=pal.accent_hl, hover_fg=pal.accent_text)
                  if active else dict(bg=pal.elevated, fg=pal.ink, hover_bg=pal.border_hl, hover_fg=pal.ink))
            _quiet(btn.set_state, **kw)
        else:
            _quiet(btn.configure, bg=(pal.accent if active else pal.elevated),
                   fg=(pal.accent_text if active else pal.ink))


def build_history_section(parent, on_open):
    """兼容旧版调用：构建壁纸历史入口区。"""
    pal = _pal()
    card = tk.Frame(parent, bg=pal.card_bg)
    card.pack(fill="x", pady=(0, int(12 * CS)))
    row = tk.Frame(card, bg=pal.card_bg)
    row.pack(fill="x", padx=int(16 * CS), pady=int(10 * CS))
    left = tk.Frame(row, bg=pal.card_bg)
    left.pack(side="left", fill="x", expand=True)
    tk.Label(left, text=_trui("壁纸历史", 'Wallpaper history'), bg=pal.card_bg, fg=pal.ink, font=_df(15)).pack(anchor="w")
    tk.Label(left, text=_trui("最近 20 组，可按组回退到当时的多屏组合", 'Restore any of the last 20 multi-monitor sets'), bg=pal.card_bg,
             fg=pal.muted, font=_df(12)).pack(anchor="w", pady=(int(2 * CS), 0))
    FlatButton(row, text=_trui("历史记录", 'History'), command=on_open, bg=pal.elevated, fg=pal.ink,
               hover_bg=pal.hairline, hover_fg=pal.ink, font=_df(13), padx=16, pady=6).pack(
        side="right", padx=(int(12 * CS), 0))
    return card


def _hairline(parent):
    line = tk.Frame(parent, bg=_pal().hairline, height=1)
    line.pack(fill="x", pady=int(14 * CS))
    return line


def _section_row(box, title, desc=None):
    """添加发丝分隔线并返回带左栏标题的水平行容器。"""
    pal = _pal()
    _hairline(box)
    row = tk.Frame(box, bg=pal.win_bg)
    row.pack(fill="x")
    left = tk.Frame(row, bg=pal.win_bg)
    left.pack(side="left", fill="x", expand=True)
    tk.Label(left, text=title, bg=pal.win_bg, fg=pal.ink, font=_df(15), anchor="w").pack(anchor="w")
    if desc:
        tk.Label(left, text=desc, bg=pal.win_bg, fg=pal.muted, font=_df(13), anchor="w").pack(
            anchor="w", pady=(int(2 * CS), 0))
    return row


def _render_fallback_scenery(w, h, pal):
    """无壁纸缓存时绘柔和渐变山峦微景。"""
    c_top = _hex2rgb(lerp_color(pal.win_bg, pal.elevated, 0.6))
    c_bot = _hex2rgb(lerp_color(pal.card_bg, pal.brass, 0.16))
    img = Image.new("RGB", (w, h), c_top)
    d = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        d.line([(0, y), (w, y)], fill=tuple(int(c_top[i] + (c_bot[i] - c_top[i]) * t) for i in range(3)))
    far = _hex2rgb(lerp_color(pal.win_bg, pal.ink, 0.22))
    near = _hex2rgb(lerp_color(pal.win_bg, pal.ink, 0.36))
    d.polygon([(0, h), (0, int(h * 0.68)), (int(w * 0.28), int(h * 0.44)),
               (int(w * 0.56), int(h * 0.62)), (int(w * 0.82), int(h * 0.38)),
               (w, int(h * 0.58)), (w, h)], fill=far)
    d.polygon([(0, h), (0, int(h * 0.78)), (int(w * 0.36), int(h * 0.58)),
               (int(w * 0.68), int(h * 0.74)), (w, int(h * 0.64)), (w, h)], fill=near)
    return img


def _crop_cover(pil_img, tw, th):
    # Source-space crop avoids giant intermediate rasters for panoramas.
    return ImageOps.fit(pil_img, (tw, th), method=Image.LANCZOS)


def _decode_monitor(source, pixel_limit=80_000_000):
    """Check headers before loading; reduce both axes, then correct EXIF orientation."""
    with Image.open(source) as im:
        check_preview_pixels(im, pixel_limit)
        im.thumbnail((960, 960), Image.LANCZOS)
        return ImageOps.exif_transpose(im).convert("RGB")


class RotationController:
    """轮换开关、间隔、模式、时段规则与壁纸历史回退控制器。"""

    _UI_REFS = (
        ("rot_switch", None), ("sched_switch", None), ("_rot_slider", None),
        ("_interval_lbl", None), ("_mode_buttons", {}), ("_sched_list", None),
        ("_monitor_cv", None), ("_monitor_photo", None),
    )

    def __init__(self, app):
        self.app = app
        self._sched_row_idx, self._sched_add_win = [], None
        self._mode_before_schedule = "online"
        self._monitor_size = (int(340 * CS), int(210 * CS))
        self._monitor_cache = (None, None)
        self._mon_resize_job = self._mon_loading_key = None
        self.reset_ui_refs(clear_app=False)

    def reset_ui_refs(self, clear_app=True):
        """换肤或重建页面前清空已销毁的 Tk 控件引用、宿主双写引用与悬挂定时器。"""
        job, self._mon_resize_job = self._mon_resize_job, None
        root = getattr(self.app, "root", None)
        if job is not None and root is not None:
            _quiet(root.after_cancel, job)
        app = self.app
        app_dict = getattr(app, "__dict__", ()) if clear_app and app is not None else ()
        for name, default in self._UI_REFS:
            setattr(self, name, {} if isinstance(default, dict) else default)
            if name in app_dict:
                _quiet(setattr, app, name, {} if isinstance(default, dict) else default)

    @staticmethod
    def _is_live_ref(val):
        if val is None or val == {}:
            return False
        if isinstance(val, tk.Misc):
            return bool(_quiet(val.winfo_exists))
        if isinstance(val, dict):
            return any(not isinstance(v, tk.Misc) or bool(_quiet(v.winfo_exists)) for v in val.values())
        return True

    def _ref(self, name, default=None):
        val = getattr(self, name, None)
        if self._is_live_ref(val):
            return val
        app_val = getattr(self.app, name, default)
        if self._is_live_ref(app_val):
            return app_val
        return default

    def _set_mode_before_schedule(self, val):
        self._mode_before_schedule = val
        _quiet(setattr, self.app, "_mode_before_schedule", val)

    def build_page(self, parent):
        """构建响应式流体留白的高定「自动放映」页面。"""
        app, pal = self.app, _pal()
        page = tk.Frame(parent, bg=pal.win_bg)
        page.pack(fill="both", expand=True)
        box = tk.Frame(page, bg=pal.win_bg)
        box.pack(fill="x", padx=int(72 * CS), pady=int(28 * CS))

        tk.Label(box, text=_trui("自动放映", 'Playback'), bg=pal.win_bg, fg=pal.ink, font=_df(24), anchor="w").pack(fill="x")
        status_var = getattr(app, "mode_status_var", None)
        if status_var is None:
            status_var = tk.StringVar(value=mode_status_text(app.st, _wp_rotation.match_schedule))
            _quiet(setattr, app, "mode_status_var", status_var)
        tk.Label(box, textvariable=status_var, bg=pal.win_bg, fg=pal.muted,
                 font=_df(13), anchor="w", justify="left").pack(fill="x", pady=(int(4 * CS), int(16 * CS)))

        mon_wrap = tk.Frame(box, bg=pal.win_bg)
        mon_wrap.pack(fill="x", pady=(0, int(6 * CS)))
        cw, ch = self._monitor_size
        cv = tk.Canvas(mon_wrap, width=cw, height=ch, bg=pal.win_bg, highlightthickness=0, bd=0)
        cv.pack(anchor="center")
        self._monitor_cv = cv
        self.refresh_monitor_preview()

        _last_w = [0]

        def _schedule_monitor_redraw():
            root = getattr(app, "root", None)
            if self._mon_resize_job is not None and root is not None:
                _quiet(root.after_cancel, self._mon_resize_job)
                self._mon_resize_job = None
            if root is not None and hasattr(root, "after"):
                job = _quiet(root.after, 100, self._do_debounced_monitor_redraw)
                if job is not None:
                    self._mon_resize_job = job
                    return
            self.refresh_monitor_preview()

        def _on_resize(e=None, force=False):
            if not _quiet(page.winfo_exists):
                return
            avail_w = int(getattr(e, "width", 0) or page.winfo_width() or 0)
            if avail_w < 100 or (not force and abs(avail_w - _last_w[0]) < 24):
                return
            _last_w[0] = avail_w
            sc = CS * _wscale()
            target_w = min(int(1420 * sc), max(int(580 * sc), int(avail_w * 0.76)))
            try:
                box.pack_configure(padx=max(int(36 * sc), (avail_w - target_w) // 2))
                mon_w = min(int(560 * sc), max(int(320 * sc), int(target_w * 0.45)))
                mon_h = int(mon_w * 0.62)
                if force or abs(mon_w - self._monitor_size[0]) >= 12:
                    self._monitor_size = (mon_w, mon_h)
                    cv.configure(width=mon_w, height=mon_h)
                    _schedule_monitor_redraw()
            except tk.TclError:
                pass

        page.bind("<Configure>", _on_resize)
        reg = getattr(_wp_util, "register_scale_listener", None)
        if callable(reg):
            _quiet(reg, lambda _s=None: _on_resize(force=True))

        # 行 1 — 定时静默更替
        r1 = _section_row(box, _trui("定时静默更替", 'Scheduled rotation'), _trui("在后台无感切换桌面风景，零弹窗打扰", 'Change the desktop quietly in the background'))
        self.rot_switch = app.rot_switch = CompactSwitch(
            r1, value=bool((app.st or {}).get("auto_rotate", False)),
            command=self.on_rotate_toggle, bg=pal.win_bg)
        self.rot_switch.pack(side="right")

        # 行 2 — 画面停留时长
        r2_top = _section_row(box, _trui("画面停留时长", 'Interval'))
        cur_min = _quiet(int, (app.st or {}).get("interval_min", 60)) or 60
        self._interval_lbl = tk.Label(
            r2_top, text=_format_interval(cur_min), bg=pal.win_bg, fg=pal.brass, font=_df(13), anchor="e")
        self._interval_lbl.pack(side="right")

        def _on_slider(m):
            if getattr(app, "iv", None) is not None:
                _quiet(app.iv.set, str(m))
            if self._interval_lbl is not None:
                _quiet(self._interval_lbl.configure, text=_format_interval(m))
            self.on_interval_change()

        self._rot_slider = BrassScaleSlider(
            box, steps=_ROT_STEPS, value=cur_min, on_change=_on_slider,
            bg=pal.win_bg, width=int(520 * CS))
        self._rot_slider.pack(fill="x", pady=(int(8 * CS), 0))

        # 行 3 — 选图策展策略
        r3 = _section_row(box, _trui("选图策略", 'Selection mode'))
        opts = tk.Frame(r3, bg=pal.win_bg)
        opts.pack(side="right")
        cur_mode = str((app.st or {}).get("rotation_mode") or "online")
        choice = SegmentedControl(opts, [(key, mode_label(key)) for key in MODE_KEYS],
                                  value=cur_mode, on_change=self._set_rotation_mode, bg=pal.win_bg)
        choice.pack(side="left", padx=(int(10 * CS), 0))
        # Preserve the old key-indexed UI reference for theme/host consumers.
        self._mode_buttons = app._mode_buttons = dict.fromkeys(MODE_KEYS, choice)

        # 行 4 — 按时段选主题
        r4_top = _section_row(box, _trui("时段主题规则", 'Time-based themes'), _trui("按时间段匹配搜索主题词，未命中回退随机", 'Use a theme during its time window; otherwise random'))
        self.sched_switch = app.sched_switch = CompactSwitch(
            r4_top, value=bool((app.st or {}).get("theme_sched_on", False)),
            command=self.on_sched_toggle, bg=pal.win_bg)
        self.sched_switch.pack(side="right")

        lb = tk.Listbox(box, height=3, font=_df(13), bg=pal.card_bg, fg=pal.ink, bd=0,
                        highlightthickness=1, highlightbackground=pal.hairline, relief="flat",
                        selectbackground=pal.accent, selectforeground=pal.accent_text, activestyle="none")
        lb.pack(fill="x", pady=(int(10 * CS), int(6 * CS)))
        self._sched_list = app._sched_list = lb
        self._refresh_sched_list()

        r4_act = tk.Frame(box, bg=pal.win_bg)
        r4_act.pack(fill="x")
        RoundedButton(r4_act, text=_trui("删除选中", 'Delete selected'), command=self.sched_rule_del,
                      variant="secondary", host_bg=pal.win_bg).pack(side="right")
        RoundedButton(r4_act, text=_trui("+ 添加时段", '+ Add rule'), command=self.sched_rule_add,
                      variant="secondary", host_bg=pal.win_bg, fg=pal.brass).pack(
            side="right", padx=(0, int(8 * CS)))

        # 底部动作栏
        _hairline(box)
        foot = tk.Frame(box, bg=pal.win_bg)
        foot.pack(fill="x", pady=(int(2 * CS), int(12 * CS)))

        def _thin_foot_btn(txt, cmd, padx_l=0):
            b = RoundedButton(foot, text=txt, command=cmd, variant="secondary", host_bg=pal.win_bg)
            b.pack(side="left", padx=(padx_l, 0))

        def _rotate_favs():
            fn = getattr(app, "rotate_now", None)
            if callable(fn):
                try:
                    fn(from_favs=True, manual=True)
                except TypeError:
                    fn()

        _thin_foot_btn(_trui("历史回退", 'History'), self.show_wall_history)
        _thin_foot_btn(_trui("换一张图库图", 'Next from archive'), _rotate_favs, int(8 * CS))
        RoundedButton(foot, text=_trui("立即切换下一幅", 'Next wallpaper'),
                      command=getattr(app, "rotate_now", None) or (lambda: None),
                      variant="primary", host_bg=pal.win_bg).pack(side="right")

        self._refresh_mode_status()
        return page

    def _do_debounced_monitor_redraw(self):
        self._mon_resize_job = None
        self.refresh_monitor_preview()

    def _resolve_monitor_source(self):
        """解析当前壁纸预览来源，返回 (cache_key, file_path, sid, title)。"""
        app, title = self.app, ""
        hist = (app.st or {}).get("wall_history") or []
        if hist and isinstance(hist[-1], dict):
            last = hist[-1]
            title, p = str(last.get("label") or ""), last.get("path")
            if p and os.path.isfile(p):
                mtime = _quiet(os.path.getmtime, p) or 0
                return (("file", p, mtime), p, last.get("sid"), title)
            if last.get("sid"):
                return (("sid", last["sid"]), None, last["sid"], title)
        items = getattr(app, "_last_items", None) or []
        if items and isinstance(items[0], dict):
            it = items[0]
            title = title or str(it.get("label") or "")
            if it.get("sid"):
                return (("sid", it["sid"]), None, it["sid"], title)
        return (None, None, None, title)

    def _load_monitor_async(self, cache_key, file_path, sid):
        """Single worker for local previews; discard results for superseded sources."""
        if self._mon_loading_key is not None:
            return
        self._mon_loading_key = cache_key
        app = self.app

        def _work():
            pil_img = None
            try:
                with open(file_path, "rb") as stream:
                    if not 0 < os.fstat(stream.fileno()).st_size <= 50 * 1024 * 1024:
                        raise OSError("image exceeds monitor byte limit")
                    pil_img = _decode_monitor(stream)
            except Exception:
                pass  # no remote SID fallback for an existing local path

            def _apply():
                if self._mon_loading_key != cache_key:
                    return
                self._mon_loading_key = None
                if self._resolve_monitor_source()[0] != cache_key:
                    self.refresh_monitor_preview()  # load latest source instead
                elif pil_img is not None:
                    self._monitor_cache = (cache_key, pil_img)
                    self.refresh_monitor_preview()

            ui_fn = getattr(app, "_ui", None)
            if callable(ui_fn):
                try:
                    ui_fn(_apply)
                    return
                except Exception:
                    pass
            root = getattr(app, "root", None)
            if root is not None and hasattr(root, "after"):
                _quiet(root.after, 0, _apply)

        threading.Thread(target=_work, daemon=True).start()

    def _load_monitor_image(self, sw, sh):
        """优先从内存缓存快速缩放，未命中本地大图时后台异步解码。"""
        pal = _pal()
        cache_key, file_path, sid, title = self._resolve_monitor_source()
        pil_img = None
        if cache_key is not None and self._monitor_cache[0] == cache_key and self._monitor_cache[1] is not None:
            pil_img = self._monitor_cache[1]
        elif cache_key is not None:
            if file_path:
                self._load_monitor_async(cache_key, file_path, sid)
            elif sid:
                try:
                    data = _wp_sources.load_cached_thumb(sid)
                    if data:
                        pil_img = _decode_monitor(io.BytesIO(data), 2_000_000)
                        self._monitor_cache = (cache_key, pil_img)
                except Exception:
                    pil_img = None
        pil_img = _render_fallback_scenery(sw, sh, pal) if pil_img is None else _crop_cover(pil_img, sw, sh)
        return pil_img, (title[:22] or _trui("当前桌面风景", 'Current desktop'))

    def refresh_monitor_preview(self):
        """重绘微缩桌面显示器实景框。"""
        cv = self._monitor_cv
        if cv is None or not _quiet(cv.winfo_exists):
            return
        pal, sc = _pal(), CS * _wscale()
        cw, ch = self._monitor_size
        sw, sh = max(160, int(cw * 0.86)), max(100, int(ch * 0.82))
        sx0, sy0 = (cw - sw) // 2, int(6 * CS)
        sx1, sy1 = sx0 + sw, sy0 + sh
        pil_img, title = self._load_monitor_image(sw - 2, sh - 2)
        rgba = pil_img.convert("RGBA")
        ov = Image.new("RGBA", rgba.size, (0, 0, 0, 0))
        ov_h = min(rgba.height, max(24, int(26 * sc)))
        ImageDraw.Draw(ov).rectangle([0, rgba.height - ov_h, rgba.width, rgba.height],
                                     fill=(12, 12, 14, 150))
        self._monitor_photo = ImageTk.PhotoImage(Image.alpha_composite(rgba, ov).convert("RGB"))
        cv.delete("all")
        cv.configure(bg=pal.win_bg)
        cv.create_rectangle(sx0, sy0, sx1, sy1, outline=pal.border_hl, width=1, fill=pal.card_bg)
        cv.create_image(sx0 + 1, sy0 + 1, anchor="nw", image=self._monitor_photo)
        cv.create_text(sx0 + int(8 * sc), sy1 - 1 - ov_h // 2,
                       text=title, fill="#F2F0EB", anchor="w", font=_df(12))
        cx, base_y, half_base = cw // 2, min(ch - 2, sy1 + int(16 * sc)), int(26 * CS)
        cv.create_line(cx, sy1, cx, base_y, fill=pal.border_hl, width=1)
        cv.create_line(cx - half_base, base_y, cx + half_base, base_y,
                       fill=pal.border_hl, width=max(1, int(1.5 * CS)))

    def _wake_rotator(self):
        fn = getattr(self.app, "wake_rotator", None)
        if callable(fn):
            _quiet(fn)

    def on_rotate_toggle(self, on=None):
        """切换自动轮换总开关；开启时清理退避标记，保存失败完整回滚。"""
        app, sw = self.app, self._ref("rot_switch")
        on = bool((sw.get() if sw is not None else False) if on is None else on)
        keys = ("auto_rotate", "last_rotate", "next_rotate_attempt", "rotate_fused")
        snap, prev_on = {k: app.st.get(k, _MISSING) for k in keys}, bool(app.st.get("auto_rotate", False))

        def _sync_widgets(val):
            for w in (sw, getattr(app, "rotate_var", None)):
                if w is not None:
                    _quiet(w.set, val)

        _sync_widgets(on)
        app.st["auto_rotate"] = on
        if on:
            app.st["last_rotate"] = time.time()
            app.st.pop("next_rotate_attempt", None)
            app.st.pop("rotate_fused", None)
        self._refresh_mode_status()
        app._refresh_tray_status()
        if app._save_then(t("已开启定时自动换壁纸", "Automatic wallpaper rotation enabled") if on else t("已关闭定时自动换壁纸", "Automatic wallpaper rotation disabled")) is False:
            for k, v in snap.items():
                app.st.pop(k, None) if v is _MISSING else app.st.__setitem__(k, v)
            _sync_widgets(prev_on)
            self._refresh_mode_status()
            app._refresh_tray_status()
            return False
        self._wake_rotator()
        return True

    def _toggle_auto_rotate_from_tray(self):
        self.on_rotate_toggle(not bool(self.app.st.get("auto_rotate", False)))

    def _sync_interval_widgets(self, minutes):
        """同步自动放映页与暗黑黑胶展厅的停留时长读数和滑轨位置。"""
        app = self.app
        if getattr(app, "iv", None) is not None:
            _quiet(app.iv.set, str(minutes))
        lbl = self._ref("_interval_lbl")
        if lbl is not None:
            _quiet(lbl.configure, text=_format_interval(minutes))
        slider = self._ref("_rot_slider")
        if slider is not None and hasattr(slider, "set_minutes"):
            _quiet(slider.set_minutes, minutes)
        vctrl = app.__dict__.get("_vinyl_ctrl_inst") or app.__dict__.get("_vinyl_ctrl")
        if vctrl is None and not isinstance(getattr(type(app), "_vinyl_ctrl", None), property):
            vctrl = getattr(app, "_vinyl_ctrl", None)
        if vctrl is not None:
            vslider = getattr(vctrl, "_slider", None)
            if vslider is not None and (not isinstance(vslider, tk.Misc) or _quiet(vslider.winfo_exists)):
                _quiet(vslider.set_minutes, minutes)
            vlbl = getattr(vctrl, "_interval_val_lbl", None)
            if vlbl is not None and (not isinstance(vlbl, tk.Misc) or _quiet(vlbl.winfo_exists)):
                fmt = getattr(vctrl, "_fmt_interval", None)
                txt = (fmt(minutes) if callable(fmt)
                       else (f"{minutes // 60}h" if minutes >= 60 and minutes % 60 == 0 else f"{minutes}m"))
                _quiet(vlbl.configure, text=txt)

    def on_interval_change(self, _e=None):
        app = self.app
        prev_min = _quiet(int, app.st.get("interval_min", 60)) or 60
        prev_next = app.st.get("rotate_next_at", _MISSING)
        try:
            minutes = int(str(app.iv.get()).strip())
        except Exception:
            minutes = prev_min
        minutes = max(10, min(1440, minutes))
        _quiet(app.iv.set, str(minutes))
        app.st["interval_min"] = minutes
        if app.st.get("auto_rotate") and app.st.get("last_rotate"):
            lr = _quiet(float, app.st.get("last_rotate")) or 0
            if lr > 0:
                app.st["rotate_next_at"] = lr + _wp_scheduler.interval_seconds(app.st)
        if app.save() is False:
            app.st["interval_min"] = prev_min
            if prev_next is _MISSING:
                app.st.pop("rotate_next_at", None)
            else:
                app.st["rotate_next_at"] = prev_next
            self._sync_interval_widgets(prev_min)
            self._refresh_mode_status()
            app._refresh_tray_status()
            return False
        self._sync_interval_widgets(minutes)
        self._wake_rotator()
        self._refresh_mode_status()
        app._refresh_tray_status()
        return True

    def _sync_rotation_mode_from_st(self):
        st = self.app.st
        mode = str(st.get("rotation_mode") or "").strip().lower()
        if mode not in _wp_rotation.MODES:
            mode = "schedule" if st.get("theme_sched_on") else "online"
        st["rotation_mode"], st["theme_sched_on"] = mode, (mode == "schedule")

    def _sync_sched_switch(self, on):
        sw = self._ref("sched_switch")
        if sw is not None:
            _quiet(sw.set, bool(on))

    def _set_rotation_mode(self, mode, rules_backup=None):
        app = self.app
        mode = str(mode or "").strip().lower()
        if mode not in _wp_rotation.MODES:
            return False
        snap_mode, snap_on = app.st.get("rotation_mode"), app.st.get("theme_sched_on")
        snap_before = getattr(app, "_mode_before_schedule", None) or self._mode_before_schedule
        snap_rules = list(rules_backup) if rules_backup is not None else list(app.st.get("theme_sched_rules") or [])
        prev = str(snap_mode or "online")
        if mode == "schedule" and prev != "schedule":
            self._set_mode_before_schedule(prev)
        app.st["rotation_mode"], app.st["theme_sched_on"] = mode, (mode == "schedule")
        self._sync_sched_switch(mode == "schedule")
        self._refresh_mode_status()
        if app.save() is False:
            app.st["rotation_mode"], app.st["theme_sched_on"] = snap_mode, snap_on
            self._set_mode_before_schedule(snap_before)
            app.st["theme_sched_rules"] = snap_rules
            self._sync_sched_switch(bool(snap_on) or snap_mode == "schedule")
            self._refresh_mode_status()
            _quiet(self._refresh_sched_list)
            return False
        app._set_status(_trui("轮换模式已切换为：%s", 'Rotation mode: %s') % mode_label(mode))
        tray_fn = getattr(app, "_refresh_tray_status", None)
        if callable(tray_fn):
            _quiet(tray_fn)
        return True

    on_rotation_mode = _apply_rotation_mode = _set_rotation_mode

    def _paint_mode_buttons(self):
        paint_mode_buttons(self._ref("_mode_buttons", {}), self.app.st.get("rotation_mode"))

    def _refresh_mode_status(self):
        _quiet(lambda: (
            self.app.mode_status_var.set(mode_status_text(self.app.st, match_fn=_wp_rotation.match_schedule)),
            self._paint_mode_buttons(),
        ))

    def _on_sched_toggle(self, _e=None):
        sw = self._ref("sched_switch")
        if sw is not None and sw.get():
            self._set_rotation_mode("schedule")
            return
        back = getattr(self.app, "_mode_before_schedule", None) or self._mode_before_schedule or "online"
        self._set_rotation_mode(back if (back in _wp_rotation.MODES and back != "schedule") else "online")

    on_sched_toggle = _on_sched_toggle

    def _refresh_sched_list(self):
        app, lb = self.app, self._ref("_sched_list")
        if lb is None:
            return
        try:
            lb.delete(0, "end")
        except tk.TclError:
            return
        self._sched_row_idx = []
        for i, r in enumerate(app.st.get("theme_sched_rules", []) or []):
            try:
                f, t = int(r.get("from", 0)), int(r.get("to", 0))
            except Exception:
                continue
            lb.insert("end", f"{f:02d}:00 – {t:02d}:00   {str(r.get('query', '')).strip()}")
            self._sched_row_idx.append(i)
        _quiet(setattr, app, "_sched_row_idx", self._sched_row_idx)

    def sched_rule_add(self):
        """打开添加时段规则弹窗（委托 wp_dialogs.open_sched_rule_dialog）。"""
        app = self.app

        def _on_add(f, t, q):
            if not q:
                app.status_var.set(_trui("请输入主题词", 'Enter a theme'))
                return False
            rules = app.st.setdefault("theme_sched_rules", [])
            backup = [dict(r) if isinstance(r, dict) else r for r in rules]

            def _same_slot(r):
                if not isinstance(r, dict):
                    return False
                try:
                    return int(r.get("from", -1)) == f and int(r.get("to", -1)) == t
                except Exception:
                    return False

            rules[:] = [r for r in rules if not _same_slot(r)] + [{"from": f, "to": t, "query": q}]
            if not self._set_rotation_mode("schedule", rules_backup=backup):
                return False
            self._refresh_sched_list()
            return True

        win = open_sched_rule_dialog(app.root, _on_add)
        self._sched_add_win = win
        _quiet(setattr, app, "_sched_add_win", win)
        return win

    def sched_rule_del(self):
        app, lb = self.app, self._ref("_sched_list")
        if lb is None:
            return
        sel = list(lb.curselection())
        if not sel:
            app.status_var.set(_trui("先在列表里选中一条时段再删除", 'Select a time rule first'))
            return
        rules = app.st.get("theme_sched_rules", []) or []
        mapping = self._sched_row_idx or getattr(app, "_sched_row_idx", None) or list(range(len(rules)))
        deleted = False
        if 0 <= sel[0] < len(mapping):
            idx = mapping[sel[0]]
            if 0 <= idx < len(rules):
                removed = rules.pop(idx)
                if app.save() is False:
                    rules.insert(idx, removed)
                else:
                    deleted = True
        self._refresh_sched_list()
        if deleted:
            self._refresh_mode_status()
            tray_fn = getattr(app, "_refresh_tray_status", None)
            if callable(tray_fn):
                _quiet(tray_fn)

    def show_wall_history(self):
        show_history_dialog(
            self.app.root, _wp_history.history_for_gui(self.app.st),
            self._restore_history_entry, self.undo_wallpaper)

    def _restore_history_entry(self, entry):
        threading.Thread(target=self._restore_history_bg, args=(entry,), daemon=True).start()

    def _copy_wall_history(self):
        return [dict(e) if isinstance(e, dict) else e for e in (self.app.st.get("wall_history") or [])]

    def _set_wall_history(self, hist):
        self.app.st["wall_history"] = [dict(e) if isinstance(e, dict) else e for e in (hist or [])]

    def _history_status(self, msg, ui=False):
        self.app._ui(lambda m=msg: self.app.status_var.set(m)) if ui else self.app.status_var.set(msg)

    def _history_save_fail_text(self):
        base = _trui("桌面已经变更，但历史没有保存，可重试", 'Wallpaper changed, but history was not saved')
        reason = _quiet(self.app._settings_block_text, "") or ""
        return ("%s（%s）" % (base, reason)) if reason else base

    def _history_stack_keys(self, hist=None):
        src = self.app.st.get("wall_history") if hist is None else hist
        return [(e.get("path"), e.get("ts")) if isinstance(e, dict) else (None, None) for e in (src or [])]

    def _retry_history_save(self, kind, entry=None, ui=False):
        app, pending = self.app, self.app._history_save_pending
        if not pending:
            return False
        entry = entry if isinstance(entry, dict) else {}
        same = (pending.get("kind") == kind
                and self._history_stack_keys() == self._history_stack_keys(pending.get("original"))
                and (kind != "group" or (pending.get("path") == entry.get("path")
                                         and pending.get("ts") == entry.get("ts"))))
        if not same:
            app._history_save_pending = None
            return False
        self._set_wall_history(pending.get("committed"))
        if app.save() is not False:
            app._history_save_pending = None
            self._history_status(_trui("已回到：%s%s", 'Restored: %s%s') % (pending.get("label") or "", pending.get("note") or ""), ui)
        else:
            self._set_wall_history(pending.get("original"))
            self._history_status(self._history_save_fail_text(), ui)
        return True

    def _commit_history_save(self, original, note, label, ui=False, kind="undo", entry=None):
        app, committed = self.app, self._copy_wall_history()
        if app.save() is not False:
            app._history_save_pending = None
            self._history_status(_trui("已回到：%s%s", 'Restored: %s%s') % (label, note or ""), ui)
            return True
        self._set_wall_history(original)
        entry = entry if isinstance(entry, dict) else {}
        app._history_save_pending = {
            "kind": kind, "path": entry.get("path"), "ts": entry.get("ts"),
            "original": original, "committed": committed,
            "note": note or "", "label": label or "",
        }
        self._history_status(self._history_save_fail_text(), ui)
        return False

    def _release_apply(self, lock):
        _quiet(self.app.st.pop, "rotate_inflight", None)
        _quiet(lock.release)
        self.app._refresh_tray_status()

    def _notify_wall_applied(self):
        """历史回退成功后统一通过主线程回调刷新微缩显示器实景框与黑胶状态。"""
        app = self.app
        fn = getattr(app, "_after_wall_applied", None)
        if not callable(fn):
            return
        ui = getattr(app, "_ui", None)
        if callable(ui):
            _quiet(ui, fn)
        else:
            _quiet(fn)

    def _restore_history_bg(self, entry):
        app, lock = self.app, self.app._apply_lock
        if not lock.acquire(blocking=False):
            app._ui(lambda: app.status_var.set(_trui("上一个还在进行中，请稍候…", 'Previous operation is still running…')))
            return
        try:
            app.st["rotate_inflight"] = time.time()
            app._refresh_tray_status()
            if self._retry_history_save("group", entry, ui=True):
                self._notify_wall_applied()
                return
            original = self._copy_wall_history()
            note = _wp_history.restore_group(app.st, entry)
            self._commit_history_save(original, note, str((entry or {}).get("label") or "")[:24],
                                      ui=True, kind="group", entry=entry)
            self._notify_wall_applied()
        except Exception as e:
            log(f"restore history fail: {e}")
            app._ui(lambda err=e: app.status_var.set(_trui("回退失败: %s", 'Restore failed: %s') % str(err)[:80]))
        finally:
            self._release_apply(lock)

    def undo_wallpaper(self):
        """回到上一张壁纸，失败不破坏历史栈。"""
        app = self.app
        hist = app.st.get("wall_history") or []
        if not app._history_save_pending and len(hist) < 2:
            app.status_var.set(_trui("没有更早的壁纸可回退", 'No earlier wallpaper to restore'))
            return
        lock = app._apply_lock
        if not lock.acquire(blocking=False):
            app.status_var.set(_trui("上一个还在进行中，请稍候…", 'Previous operation is still running…'))
            return
        try:
            app.st["rotate_inflight"] = time.time()
            app._refresh_tray_status()
            if self._retry_history_save("undo", ui=False):
                self._notify_wall_applied()
                return
            if len(app.st.get("wall_history") or []) < 2:
                app.status_var.set(_trui("没有更早的壁纸可回退", 'No earlier wallpaper to restore'))
                return
            original = self._copy_wall_history()
            try:
                note = _wp_history.undo(app.st)
            except Exception as e:
                log(f"undo wallpaper fail: {e}")
                app.status_var.set(_trui(f"回退失败: {str(e)[:80]}", f'Restore failed: {str(e)[:80]}'))
                return
            top = (app.st.get("wall_history") or [{}])[-1]
            label = str(top.get("label") or "")[:24] if isinstance(top, dict) else ""
            self._commit_history_save(original, note, label, ui=False, kind="undo")
            self._notify_wall_applied()
        finally:
            self._release_apply(lock)

    def _can_undo_wallpaper(self):
        return len(self.app.st.get("wall_history") or []) >= 2 or bool(self.app._history_save_pending)
