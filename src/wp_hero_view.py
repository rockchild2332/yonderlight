# -*- coding: utf-8 -*-
"""精选横幅控制器与黑胶黄铜展厅主舞台（VinylShowcaseController）模块。"""
import io
import os
import threading
import time
import tkinter as tk
from PIL import Image, ImageTk

from wp_const import CS, atomic_write
from wp_net import _PROXY_SEM, http_get, log
from wp_render import _rounded_mask, draw_minimal_icon
from wp_sources import (
    PREVIEW_CACHE, load_cached_thumb, make_local_thumb,
    res_tag_of, src_name_of, thumb_path, thumb_url,
)
import wp_sources as _wp_sources
import wp_theme as _wp_theme
from wp_theme import _hex2rgb, contrast_ratio, lerp_color
from wp_util import current_win_scale, dyn_font, register_scale_listener
from wp_widgets import BrassScaleSlider, _canvas_round_rect


def _quiet(fn, *args, **kwargs):
    """安全调用 Tk 控件方法，忽略已销毁引发的 TclError。"""
    try:
        return fn(*args, **kwargs)
    except tk.TclError:
        return None


def _preview_cache_path(sid):
    fn = getattr(_wp_sources, "preview_cache_path", None)
    if callable(fn):
        return fn(sid)
    os.makedirs(PREVIEW_CACHE, exist_ok=True)
    return os.path.join(PREVIEW_CACHE, f"{sid}.jpg")


def _fit_cover_rounded(img_rgb, size, radius, bg_rgb=None):
    """按 cover 方式裁切缩放并贴上抗锯齿圆角蒙版；bg_rgb=None 时输出透明四角 RGBA。"""
    W, H = max(2, int(size[0])), max(2, int(size[1]))
    pic = img_rgb.convert("RGB")
    scale = max(W / max(1, pic.width), H / max(1, pic.height))
    nw, nh = max(W, int(pic.width * scale)), max(H, int(pic.height * scale))
    pic = pic.resize((nw, nh), Image.LANCZOS)
    x0, y0 = (nw - W) // 2, (nh - H) // 2
    pic = pic.crop((x0, y0, x0 + W, y0 + H))
    mask = _rounded_mask((W, H), radius=radius)
    if bg_rgb is None:
        rgba = pic.convert("RGBA")
        rgba.putalpha(mask)
        return rgba
    out = Image.new("RGB", (W, H), bg_rgb)
    out.paste(pic, (0, 0), mask)
    return out


def _sync_gallery_toolbar_bg(tb, col_hex):
    """安全同步 GalleryToolbar 全部容器、微词标签与按钮底色（不触碰 wp_gallery_view）。"""
    frame = getattr(tb, "frame", None) if (tb is not None and col_hex) else None
    if frame is None or not _quiet(frame.winfo_exists):
        return
    for attr in ("frame", "_right", "_offline_lbl", "_chip_canvas", "_chip_row"):
        w = getattr(tb, attr, None)
        if w is not None:
            _quiet(w.configure, bg=col_hex)
    chip_row = getattr(tb, "_chip_row", None)
    if chip_row is not None:
        for item in (_quiet(chip_row.winfo_children) or ()):
            _quiet(item.configure, bg=col_hex)
            for sub in (_quiet(item.winfo_children) or ()):
                _quiet(sub.configure, bg=col_hex)
    for bname in ("retry_btn", "hidden_btn"):
        btn = getattr(tb, bname, None)
        if btn is not None and hasattr(btn, "set_state"):
            _quiet(btn.set_state, bg=col_hex)


class HeroController:
    """精选横幅零网络、零 PIL 轻量兼容桩（保留历史接口与 timer 句柄维护）。"""

    HERO_DWELL = 7000

    def __init__(self, app):
        self.app, self._hero_pool, self._hero_idx, self._hero_job = app, [], 0, None

    def reset_canvas_state(self):
        self.timer_pause()
        self._hero_pool, self._hero_idx = [], 0

    def draw_hero(self): pass
    def hero_click(self, _e=None): pass
    def hero_cta(self, _on): pass
    def hero_cta_apply(self, _e): pass
    def build_pager(self): pass
    def paint_pager(self): pass
    def load_hero(self, _item): pass

    def sync_hero(self, items):
        self._hero_pool, self._hero_idx = list(items or [])[:4], 0

    def timer_reset(self):
        app = self.app
        if self._hero_job:
            _quiet(app.root.after_cancel, self._hero_job)
        self._hero_job = None
        pool = self._hero_pool or getattr(app, "_hero_pool", [])
        if getattr(app, "_tab", "") == "mix" and not getattr(app, "_searching", False) and len(pool) > 1:
            self._hero_job = app.root.after(self.HERO_DWELL, self.hero_next)
        app._hero_job = self._hero_job

    def timer_pause(self):
        app = self.app
        if self._hero_job:
            _quiet(app.root.after_cancel, self._hero_job)
        self._hero_job = app._hero_job = None

    def hero_next(self):
        if len(self._hero_pool) >= 2:
            self._hero_idx = (self._hero_idx + 1) % len(self._hero_pool)

    def hero_goto(self, idx):
        if self._hero_pool:
            self._hero_idx = max(0, min(len(self._hero_pool) - 1, int(idx)))


class VinylShowcaseController:
    """黑胶展厅与黄铜刻度主舞台控制器：巨幅单画 + 策展台 + 横向胶片微缩拾取带。"""

    _FILM_WINDOW_PAD = 18
    _FILM_CACHE_MAX = 96

    def __init__(self, app):
        self.app = app
        self._items, self._idx = [], 0
        self._stage = self._main_cv = self._main_img_id = None
        self._main_photo = self._main_photo_size = self._main_pil = None
        self._main_gen = self._film_gen = self._film_scroll_x = 0
        self._resize_job = self._load_job = self._film_cv = None
        self._film_photos, self._film_raw, self._film_inflight = {}, {}, set()
        self._counter_lbl = self._meta_tag = self._title_lbl = self._author_lbl = None
        self._interval_val_lbl = self._slider = self._apply_btn = self._fav_btn = None
        self._fav_photo = self._top_frame = self._div_line = self._strip_bar = None
        self._film_scale, self._last_stage_sz = current_win_scale(), (0, 0)
        self._ambient_widgets = []
        self._ambient_bg = self._ambient_target = self._artwork_ambient_bg = None
        self._apply_hover = self._fav_hover = False
        self._heavy_sync_ts = self._wheel_ts = 0.0

    @staticmethod
    def extract_ambient_tint(pil_rgb, base_hex="#141414", weight=0.08):
        """提取展画微环境底光色（8x8 均值 + 暗/亮亮度归一 + 低权重融合 + AAA 对比度保障）。"""
        if pil_rgb is None:
            return base_hex
        try:
            raw = pil_rgb.convert("RGB").resize((8, 8), Image.BILINEAR).tobytes()
            n = max(1, len(raw) // 3)
            r, g, b = sum(raw[0::3]) / n, sum(raw[1::3]) / n, sum(raw[2::3]) / n
            lum = 0.299 * r + 0.587 * g + 0.114 * b
            if lum < 1e-3:
                return base_hex
            if lum < 35.0:
                k = 90.0 / lum
                r, g, b = min(255.0, r * k), min(255.0, g * k), min(255.0, b * k)
            elif lum > 210.0:
                k = 175.0 / lum
                r, g, b = r * k, g * k, b * k
            w = max(0.0, min(1.0, float(weight)))
            br, bg, bb = _hex2rgb(base_hex)
            hx = "#%02x%02x%02x" % (
                max(0, min(255, int(round(br + (r - br) * w)))),
                max(0, min(255, int(round(bg + (g - bg) * w)))),
                max(0, min(255, int(round(bb + (b - bb) * w)))),
            )
            if contrast_ratio("#A8A59E", base_hex) > 7.05 and (
                contrast_ratio("#A8A59E", hx) <= 7.05 or contrast_ratio("#F2F0EB", hx) <= 7.05
            ):
                lo, hi = 0.0, 1.0
                for _ in range(12):
                    mid = (lo + hi) * 0.5
                    cand = lerp_color(base_hex, hx, mid)
                    if contrast_ratio("#A8A59E", cand) > 7.05 and contrast_ratio("#F2F0EB", cand) > 7.05:
                        lo = mid
                    else:
                        hi = mid
                hx = lerp_color(base_hex, hx, lo)
            return hx
        except Exception:
            return base_hex

    def _apply_ambient_bg(self, col_hex):
        """逐帧同步舞台内部、顶栏、导航、搜索栏、图库工具条与动作按钮底色，消除横切断层。"""
        if not col_hex or not _wp_theme.current_palette().is_dark:
            return
        self._ambient_bg = col_hex
        app = self.app
        for w in list(self._ambient_widgets) + list(getattr(app, "_vinyl_ambient_bg_widgets", ()) or ()):
            if _quiet(w.winfo_exists):
                _quiet(w.configure, bg=col_hex)
        if self._apply_btn is not None and not self._apply_hover and _quiet(self._apply_btn.winfo_exists):
            _quiet(self._apply_btn.configure, bg=col_hex)
        for tab in list(getattr(app, "_vinyl_nav_tabs", ()) or ()):
            if _quiet(tab.winfo_exists):
                tab.set_bg(col_hex)
        sctrl = getattr(app, "_search_ctrl", None)
        if sctrl is not None and hasattr(sctrl, "set_search_ambient_bg"):
            sctrl.set_search_ambient_bg(col_hex)
        _sync_gallery_toolbar_bg(getattr(app, "_gallery_toolbar", None), col_hex)
        now = time.monotonic()
        if now - self._heavy_sync_ts >= 0.085:
            self._heavy_sync_ts = now
            self._sync_ambient_controls(col_hex, final=False)

    def _sync_ambient_controls(self, col_hex, final=True):
        """同步需重绘的滑轨、收藏心形图标、顶栏微图标与胶片带，彻底消灭滞后与色块补丁。"""
        if not col_hex or not _wp_theme.current_palette().is_dark:
            return
        app = self.app
        if self._slider is not None and _quiet(self._slider.winfo_exists):
            self._slider._bg = col_hex
            _quiet(self._slider.configure, bg=col_hex)
            self._slider._redraw()
        if self._apply_btn is not None and not self._apply_hover and _quiet(self._apply_btn.winfo_exists):
            _quiet(self._apply_btn.configure, bg=col_hex)
        if self._fav_btn is not None and _quiet(self._fav_btn.winfo_exists):
            self.refresh_fav()
        for btn in list(getattr(app, "_tb_icon_btns", ()) or ()):
            if _quiet(btn.winfo_exists) and hasattr(btn, "set_ambient_bg"):
                btn.set_ambient_bg(col_hex, rebuild_all=final)
        trig = getattr(app, "_vinyl_search_trigger", None)
        if trig is not None and _quiet(trig.winfo_exists) and hasattr(trig, "set_bg"):
            trig.set_bg(col_hex)
        _sync_gallery_toolbar_bg(getattr(app, "_gallery_toolbar", None), col_hex)
        self._redraw_filmstrip()

    def sync_shell_ambient(self, tab=None):
        """供切页/刷新图库工具条或展开搜索栏后立即对齐当前黑胶微环境底光；功能页复归 pal.win_bg。"""
        pal = _wp_theme.current_palette()
        if not pal.is_dark:
            return
        cur_tab = getattr(self.app, "_tab", "mix") if tab is None else tab
        in_gallery = cur_tab in ("mix", "gallery")
        tgt = (self._artwork_ambient_bg or self._ambient_bg or pal.win_bg) if in_gallery else pal.win_bg
        anim = getattr(self.app, "anim", None)
        if anim is not None:
            anim.cancel("vinyl_ambient")
        self._ambient_target = tgt
        self._apply_ambient_bg(tgt)
        self._sync_ambient_controls(tgt, final=True)

    def _transition_ambient(self, tint_hex):
        """0.42s 呼吸平滑过渡全窗微环境底光（无 anim 时直接应用，静止时 0 定时器）。"""
        pal = _wp_theme.current_palette()
        if not tint_hex or not self._ambient_widgets or not pal.is_dark:
            return
        c1 = str(tint_hex)
        self._artwork_ambient_bg = c1
        if getattr(self.app, "_tab", "mix") not in ("mix", "gallery"):
            return
        c0 = self._ambient_bg or pal.win_bg
        self._ambient_target = c1
        anim = getattr(self.app, "anim", None)
        if c0.lower() == c1.lower() or anim is None:
            self._apply_ambient_bg(c1)
            self._sync_ambient_controls(c1, final=True)
            return
        self._heavy_sync_ts = 0.0
        anim.to(
            "vinyl_ambient", 0.42,
            lambda e: self._apply_ambient_bg(lerp_color(c0, c1, e)),
            ease="out_cubic",
            on_done=lambda: (self._apply_ambient_bg(c1), self._sync_ambient_controls(c1, final=True)),
        )

    def reset_state(self):
        """主题或方案重建时复位画布、环境光动画、列表与控件引用。"""
        self._main_gen += 1
        self._film_gen += 1
        anim = getattr(self.app, "anim", None)
        if anim is not None:
            anim.cancel("vinyl_ambient")
            anim.cancel("vinyl_main")
        for attr in ("_resize_job", "_load_job"):
            job = getattr(self, attr, None)
            if job:
                _quiet(self.app.root.after_cancel, job)
                setattr(self, attr, None)
        self._items.clear()
        self._idx = 0
        self._stage = self._main_cv = self._film_cv = self._slider = self._apply_btn = self._fav_btn = None
        self._counter_lbl = self._meta_tag = self._title_lbl = self._author_lbl = self._interval_val_lbl = None
        self._top_frame = self._div_line = self._strip_bar = None
        self._ambient_widgets.clear()
        self._ambient_bg = self._ambient_target = self._artwork_ambient_bg = None
        self._apply_hover = self._fav_hover = False
        self._heavy_sync_ts = self._wheel_ts = 0.0
        self._main_photo = self._main_photo_size = self._main_pil = self._main_img_id = None
        self._film_photos.clear()
        self._film_raw.clear()
        self._film_inflight.clear()
        self._film_scroll_x, self._fav_photo, self._last_stage_sz = 0, None, (0, 0)
        self._film_scale = current_win_scale()

    def build_stage(self, parent):
        """在 parent 中构建黑胶展厅主舞台并返回容器 Frame。"""
        pal, app = _wp_theme.current_palette(), self.app
        self.reset_state()
        stage = tk.Frame(parent, bg=pal.win_bg)
        self._stage = stage

        # 上半部主舞台（左右 ~58% : ~42% 分栏）
        top = tk.Frame(stage, bg=pal.win_bg)
        top.pack(fill="both", expand=True, padx=int(42 * CS), pady=(int(18 * CS), int(16 * CS)))
        top.grid_columnconfigure(0, weight=58, uniform="vinyl_cols")
        top.grid_columnconfigure(1, weight=42, uniform="vinyl_cols")
        top.grid_rowconfigure(0, weight=1)
        self._top_frame = top

        # 左侧巨幅主展画 Canvas（点击灯箱、右键菜单、120ms 节流滚轮翻片）
        art_box = tk.Frame(top, bg=pal.win_bg)
        art_box.grid(row=0, column=0, sticky="nsew", padx=(0, int(36 * CS)))
        cv = tk.Canvas(art_box, bg=pal.win_bg, highlightthickness=0, bd=0, cursor="hand2")
        cv.pack(fill="both", expand=True)
        cv.bind("<Configure>", self._on_main_resize)
        cv.bind("<Button-1>", self._on_main_click)
        cv.bind("<Button-3>", self._on_main_menu)
        cv.bind("<MouseWheel>", self._on_main_wheel)
        self._main_cv = cv

        # 右侧留白策展台（垂直居中对齐左侧主展画）
        info = tk.Frame(top, bg=pal.win_bg)
        info.grid(row=0, column=1, sticky="nsew")
        info.grid_rowconfigure(0, weight=1)
        info.grid_rowconfigure(2, weight=1)
        info.grid_columnconfigure(0, weight=1)
        inner = tk.Frame(info, bg=pal.win_bg)
        inner.grid(row=1, column=0, sticky="ew")

        sc = current_win_scale()
        self._film_scale = sc
        tag_row = tk.Frame(inner, bg=pal.win_bg)
        tag_row.pack(fill="x", anchor="w")
        tag_dot = tk.Label(tag_row, text="●", bg=pal.win_bg, fg=pal.brass, font=dyn_font(10))
        tag_dot.pack(side="left", padx=(0, int(8 * CS)))
        self._meta_tag = tk.Label(tag_row, text="UHD 4K  •  CURATED", bg=pal.win_bg, fg=pal.muted,
                                  font=dyn_font(12), anchor="w")
        self._meta_tag.pack(side="left")

        self._title_lbl = tk.Label(inner, text="静候画作展开…", bg=pal.win_bg, fg=pal.ink,
                                   font=dyn_font(26), justify="left", anchor="w", wraplength=int(360 * CS))
        self._title_lbl.pack(fill="x", anchor="w", pady=(int(14 * CS), int(8 * CS)))
        self._author_lbl = tk.Label(inner, text="—", bg=pal.win_bg, fg=pal.muted, font=dyn_font(14), anchor="w")
        self._author_lbl.pack(fill="x", anchor="w", pady=(0, int(28 * CS)))

        iv_hdr = tk.Frame(inner, bg=pal.win_bg)
        iv_hdr.pack(fill="x", pady=(0, int(4 * CS)))
        iv_lbl = tk.Label(iv_hdr, text="ROTATION INTERVAL", bg=pal.win_bg, fg=pal.muted, font=dyn_font(12))
        iv_lbl.pack(side="left")
        try:
            cur_iv = int((app.st or {}).get("interval_min", 60))
        except Exception:
            cur_iv = 60
        self._interval_val_lbl = tk.Label(iv_hdr, text=self._fmt_interval(cur_iv), bg=pal.win_bg,
                                          fg=pal.brass, font=dyn_font(12))
        self._interval_val_lbl.pack(side="right")

        # 传入逻辑基准高 int(44 * CS)（不预先乘 sc，交由 BrassScaleSlider 统一按 sc 缩放）
        self._slider = BrassScaleSlider(inner, value=cur_iv, on_change=self._on_slider_change,
                                        bg=pal.win_bg, width=int(300 * CS), height=int(44 * CS))
        self._slider.pack(fill="x", pady=(0, int(28 * CS)))

        act_row = tk.Frame(inner, bg=pal.win_bg)
        act_row.pack(fill="x", anchor="w")
        _btn_bg = lambda: self._ambient_bg or _wp_theme.current_palette().win_bg

        apply_btn = tk.Label(act_row, text="设为桌面壁纸", bg=pal.win_bg, fg=pal.ink, font=dyn_font(14),
                             padx=int(22 * CS * sc), pady=int(9 * CS * sc),
                             highlightthickness=1, highlightbackground=pal.brass, cursor="hand2")
        apply_btn.pack(side="left")
        apply_btn.bind("<Enter>", lambda _e: (setattr(self, "_apply_hover", True),
                       apply_btn.configure(bg=_wp_theme.current_palette().elevated)))
        apply_btn.bind("<Leave>", lambda _e: (setattr(self, "_apply_hover", False),
                       apply_btn.configure(bg=_btn_bg())))
        apply_btn.bind("<Button-1>", lambda _e: self._apply_current())
        self._apply_btn = apply_btn

        fav_btn = tk.Label(act_row, bg=pal.win_bg, padx=int(12 * CS * sc), pady=int(9 * CS * sc),
                           highlightthickness=1, highlightbackground=pal.hairline, cursor="hand2")
        fav_btn.pack(side="left", padx=(int(12 * CS), 0), fill="y")
        fav_btn.bind("<Enter>", lambda _e: (setattr(self, "_fav_hover", True), self.refresh_fav()))
        fav_btn.bind("<Leave>", lambda _e: (setattr(self, "_fav_hover", False), self.refresh_fav()))
        fav_btn.bind("<Button-1>", lambda _e: self._toggle_fav_current())
        self._fav_btn = fav_btn
        self.refresh_fav()

        # 底部无框横向胶片微缩拾取带（统一走唯一倍率 sc = current_win_scale()）
        div_line = tk.Frame(stage, bg=pal.hairline, height=1)
        div_line.pack(fill="x", padx=int(42 * CS))
        self._div_line = div_line
        strip_bar = tk.Frame(stage, bg=pal.win_bg, height=int(round(64 * CS * sc)))
        strip_bar.pack(fill="x", padx=int(42 * CS), pady=(int(10 * CS), int(14 * CS)))
        strip_bar.pack_propagate(False)
        self._strip_bar = strip_bar
        self._counter_lbl = tk.Label(strip_bar, text="00 / 00", bg=pal.win_bg, fg=pal.muted,
                                     font=dyn_font(13), width=9, anchor="w")
        self._counter_lbl.pack(side="left", padx=(0, int(12 * CS)))

        fcv = tk.Canvas(strip_bar, bg=pal.win_bg, height=int(round(52 * CS * sc)),
                        highlightthickness=0, bd=0, cursor="hand2")
        fcv.pack(side="left", fill="both", expand=True)
        fcv.bind("<Configure>", lambda _e: self._redraw_filmstrip())
        fcv.bind("<Button-1>", self._on_film_click)
        fcv.bind("<MouseWheel>", self._on_film_wheel)
        self._film_cv = fcv

        self._ambient_bg = self._ambient_target = self._artwork_ambient_bg = pal.win_bg
        self._ambient_widgets = [
            stage, top, art_box, cv, info, inner, tag_row, tag_dot,
            self._meta_tag, self._title_lbl, self._author_lbl,
            iv_hdr, iv_lbl, self._interval_val_lbl, act_row,
            strip_bar, self._counter_lbl, fcv,
        ]
        stage.bind("<Configure>", self._on_stage_resize)
        register_scale_listener(self._on_scale_change)
        return stage

    def _on_scale_change(self, sc):
        """全局窗口缩放唯一数据源：同步按钮、心形图标、黄铜滑轨与胶片条高度及缩略图尺寸。"""
        if not _wp_theme.current_palette().is_dark or self._stage is None or not _quiet(self._stage.winfo_exists):
            return
        sc = float(sc)
        if self._apply_btn is not None:
            _quiet(self._apply_btn.configure, padx=int(22 * CS * sc), pady=int(9 * CS * sc))
        if self._fav_btn is not None:
            _quiet(self._fav_btn.configure, padx=int(12 * CS * sc), pady=int(9 * CS * sc))
            self.refresh_fav()
        if self._slider is not None:
            self._slider.rescale(sc)
        if self._strip_bar is not None:
            _quiet(self._strip_bar.configure, height=int(round(64 * CS * sc)))
        if self._film_cv is not None:
            _quiet(self._film_cv.configure, height=int(round(52 * CS * sc)))
        if abs(sc - self._film_scale) >= 0.05:
            self._film_scale = sc
            self._film_gen += 1
            self._film_raw.clear()
            self._film_inflight.clear()
            self._prefetch_filmstrip()
        self._redraw_filmstrip()

    def _on_stage_resize(self, e):
        """舞台宽高变化仅自适应外边距与标题折行宽度，不覆写由 _on_scale_change 托管的高度。"""
        sw, sh = int(getattr(e, "width", 0) or 0), int(getattr(e, "height", 0) or 0)
        if sw < 200 or sh < 200:
            return
        lw, lh = self._last_stage_sz
        if abs(sw - lw) < 24 and abs(sh - lh) < 24:
            return
        self._last_stage_sz = (sw, sh)
        px, py = max(int(38 * CS), int(sw * 0.045)), max(int(16 * CS), int(sh * 0.03))
        if self._top_frame is not None:
            _quiet(self._top_frame.pack_configure, padx=px, pady=(py, py))
        if self._div_line is not None:
            _quiet(self._div_line.pack_configure, padx=px)
        if self._strip_bar is not None:
            _quiet(self._strip_bar.pack_configure, padx=px)
        if self._title_lbl is not None:
            _quiet(self._title_lbl.configure, wraplength=max(int(280 * CS), int(sw * 0.34)))
        self._redraw_filmstrip()

    @staticmethod
    def _fmt_interval(m):
        return f"{m // 60}h" if m >= 60 and m % 60 == 0 else f"{m}m"

    def _on_slider_change(self, m):
        app = self.app
        if self._interval_val_lbl is not None:
            _quiet(self._interval_val_lbl.configure, text=self._fmt_interval(m))
        try:
            if hasattr(app, "iv") and app.iv is not None:
                app.iv.set(str(m))
            if hasattr(app, "on_interval_change"):
                app.on_interval_change()
        except Exception as e:
            log(f"vinyl interval change fail {e}")

    def _cur_item(self):
        return self._items[self._idx] if 0 <= self._idx < len(self._items) else None

    def _apply_current(self):
        it = self._cur_item()
        if it:
            self.app.apply_now(it)

    def _toggle_fav_current(self):
        it = self._cur_item()
        if it:
            self.app.toggle_fav(it)
            self.refresh_fav()

    def refresh_fav(self):
        """刷新策展台心形收藏按钮图标与底色（悬停态与环境光底色实时严丝合缝）。"""
        btn = self._fav_btn
        if btn is None:
            return
        pal, it = _wp_theme.current_palette(), self._cur_item()
        is_fav = False
        if it is not None:
            try:
                is_fav = bool(self.app._is_item_favorited(it))
            except Exception:
                is_fav = bool(it.get("_fav"))
        px = max(16, int(18 * CS * current_win_scale()))
        col = pal.brass if is_fav else pal.muted
        ic = draw_minimal_icon("heart_fill" if is_fav else "heart", px, _hex2rgb(col) + (255,))
        bg_hex = pal.elevated if self._fav_hover else (self._ambient_bg or pal.win_bg)
        bg_im = Image.new("RGBA", (px, px), _hex2rgb(bg_hex) + (255,))
        bg_im.alpha_composite(ic, (0, 0))
        self._fav_photo = ImageTk.PhotoImage(bg_im.convert("RGB"))
        _quiet(btn.configure, bg=bg_hex, image=self._fav_photo,
               highlightbackground=(pal.brass if is_fav else pal.hairline))

    def set_items(self, items):
        """更新展厅壁纸列表，立即清理旧批次 _film_raw 内存并刷新主展画与胶片带。"""
        self._items = list(items or [])
        keep_sids = {it.get("sid") for it in self._items if it and it.get("sid")}
        for stale in [s for s in list(self._film_raw) if s not in keep_sids]:
            self._film_raw.pop(stale, None)
        self._film_inflight.intersection_update(keep_sids)
        if not self._items:
            self._idx = 0
            self._film_photos.clear()
            self._film_raw.clear()
            self._film_inflight.clear()
            self._update_meta(None)
            self._transition_ambient(_wp_theme.current_palette().win_bg)
            self._redraw_filmstrip()
            self._draw_empty_main()
            return
        if self._idx >= len(self._items):
            self._idx = 0
        self._film_scroll_x = 0
        self.select(self._idx)
        self._prefetch_filmstrip()

    def step(self, delta):
        """前后翻片（支持键盘左右方向键与主展画滚轮）。"""
        if self._items:
            self.select((self._idx + delta) % len(self._items))

    def select(self, idx):
        """切换到指定索引壁纸，刷新策展信息、滑动窗口胶片带与主展画。"""
        if not self._items:
            return
        self._idx = max(0, min(len(self._items) - 1, int(idx)))
        it = self._items[self._idx]
        self._update_meta(it)
        self.refresh_fav()
        self._ensure_film_visible(self._idx)
        self._redraw_filmstrip()
        self._prefetch_filmstrip()
        self._load_main_artwork(it)

    def _update_meta(self, item):
        n = len(self._items)
        if self._counter_lbl is not None:
            _quiet(self._counter_lbl.configure, text=f"{(f'{self._idx + 1:02d}' if n else '00')} / {n:02d}")
        if not item:
            if self._meta_tag is not None: _quiet(self._meta_tag.configure, text="UHD 4K  •  EMPTY")
            if self._title_lbl is not None: _quiet(self._title_lbl.configure, text="暂无可展出的画作")
            if self._author_lbl is not None: _quiet(self._author_lbl.configure, text="点击右上角刷新或切换图源")
            return
        src, res = (src_name_of(item) or "CURATED").upper(), (res_tag_of(item) or "UHD 4K")
        author, title = (item.get("author") or "Unknown Artist"), (item.get("label") or "Untitled Study")
        if self._meta_tag is not None: _quiet(self._meta_tag.configure, text=f"{res}  •  {src}")
        if self._title_lbl is not None: _quiet(self._title_lbl.configure, text=title)
        if self._author_lbl is not None: _quiet(self._author_lbl.configure, text=f"{author}  /  {res}")

    def _draw_empty_main(self):
        cv = self._main_cv
        if cv is None:
            return
        pal = _wp_theme.current_palette()
        _quiet(cv.delete, "all")
        self._main_img_id = None
        rw, rh = _quiet(cv.winfo_width) or 0, _quiet(cv.winfo_height) or 0
        w, h = max(200, rw if rw > 10 else 200), max(160, rh if rh > 10 else 160)
        _quiet(cv.create_text, w // 2, h // 2, text="NO ARTWORK", fill=pal.muted, font=dyn_font(13))

    def _target_main_size(self):
        cv = self._main_cv
        if cv is None:
            return (640, 400)
        rw, rh = _quiet(cv.winfo_width) or 0, _quiet(cv.winfo_height) or 0
        cw, ch = max(240, rw if rw > 10 else int(640 * CS)), max(180, rh if rh > 10 else int(400 * CS))
        tw, th = (int(ch * 1.6), ch) if (cw / ch > 1.6) else (cw, int(cw / 1.6))
        return max(160, tw), max(100, th)

    def _on_main_resize(self, _e=None):
        if not self._cur_item():
            return
        if self._resize_job:
            _quiet(self.app.root.after_cancel, self._resize_job)
        self._resize_job = self.app.root.after(180, lambda: self._load_main_artwork(self._cur_item()))

    def _on_main_click(self, _e=None):
        it = self._cur_item()
        if it:
            self.app.preview(it)

    def _on_main_menu(self, e):
        it = self._cur_item()
        if it and hasattr(self.app, "card_menu"):
            self.app.card_menu(e, it)

    def _on_main_wheel(self, e):
        """主展画 120ms 节流滚轮翻上/下一张。"""
        if not self._items:
            return "break"
        now, delta = time.monotonic(), int(getattr(e, "delta", 0) or 0)
        if delta == 0 or (now - self._wheel_ts) < 0.12:
            return "break"
        self._wheel_ts = now
        self.step(-1 if delta > 0 else 1)
        return "break"

    def _present_main(self, pil, gen, dissolve=True):
        """主线程将展画原地 paste 上屏，支持 0.24s 柔和交叉溶解。"""
        cv = self._main_cv
        if gen != self._main_gen or cv is None or not _quiet(cv.winfo_exists):
            return
        try:
            prev_pil, self._main_pil = self._main_pil, pil
            rw, rh = _quiet(cv.winfo_width) or 0, _quiet(cv.winfo_height) or 0
            cw, ch = max(pil.width, rw if rw > 10 else pil.width), max(pil.height, rh if rh > 10 else pil.height)
            cx, cy = cw // 2, ch // 2
            anim = getattr(self.app, "anim", None)
            if self._main_photo is None or self._main_photo_size != pil.size or self._main_img_id is None:
                if anim is not None:
                    anim.cancel("vinyl_main")
                cv.delete("all")
                self._main_photo, self._main_photo_size = ImageTk.PhotoImage(pil), pil.size
                self._main_img_id = cv.create_image(cx, cy, image=self._main_photo, anchor="center")
                return
            cv.coords(self._main_img_id, cx, cy)
            if dissolve and prev_pil is not None and prev_pil.size == pil.size and anim is not None:
                def _step(e):
                    if gen == self._main_gen and self._main_photo is not None:
                        try:
                            self._main_photo.paste(pil if e >= 0.999 else Image.blend(prev_pil, pil, e))
                        except Exception:
                            pass
                anim.to("vinyl_main", 0.24, _step, ease="out_cubic", on_done=lambda: _step(1.0))
            else:
                if anim is not None:
                    anim.cancel("vinyl_main")
                self._main_photo.paste(pil)
        except Exception as e:
            log(f"vinyl present fail {e}")

    def _preview_cap_dims(self):
        try:
            sw = int(self.app.root.winfo_screenwidth() or 1920)
            sh = int(self.app.root.winfo_screenheight() or 1200)
        except Exception:
            sw, sh = 1920, 1200
        return max(1920, min(sw, 2560)), max(1200, min(sh, 1600))

    def _load_main_artwork(self, item):
        """两阶段加载主展画：本地缩略图秒出 + 70ms 防抖限幅高清升级，落盘后自动触发缓存 GC。"""
        if not item:
            return
        app, pal = self.app, _wp_theme.current_palette()
        self._main_gen += 1
        gen = self._main_gen
        if self._load_job is not None:
            _quiet(app.root.after_cancel, self._load_job)
            self._load_job = None
        size, rad, sid = self._target_main_size(), max(6, int(10 * CS)), item.get("sid", "")
        cap_w, cap_h = self._preview_cap_dims()

        cached_thumb, tint_ref = load_cached_thumb(sid), [None]
        if cached_thumb:
            try:
                with Image.open(io.BytesIO(cached_thumb)) as im:
                    rgb0 = im.convert("RGB")
                    t_hex = self.extract_ambient_tint(rgb0, base_hex=pal.win_bg) if pal.is_dark else pal.win_bg
                    tint_ref[0] = t_hex
                    pil0 = _fit_cover_rounded(rgb0, size, rad, _hex2rgb(t_hex))
                self._transition_ambient(t_hex)
                self._present_main(pil0, gen, dissolve=True)
            except Exception:
                pass

        def _spawn_net():
            self._load_job = None
            if gen != self._main_gen:
                return

            def work():
                # 阶段一：拉取缩略图并提取微环境底光，落盘后触发 _gc_thumb_cache
                if not cached_thumb and gen == self._main_gen:
                    try:
                        full = str(item.get("full") or "")
                        if sid[:1] == "l" and os.path.isfile(full):
                            data = make_local_thumb(full, sid)
                        else:
                            with _PROXY_SEM:
                                if gen != self._main_gen:
                                    return
                                data = http_get(thumb_url(item), timeout=25, retries=1)
                            if data:
                                try:
                                    with atomic_write(thumb_path(sid)) as f:
                                        f.write(data)
                                    _wp_sources._gc_thumb_cache()
                                except Exception:
                                    pass
                        if data and gen == self._main_gen:
                            with Image.open(io.BytesIO(data)) as im:
                                rgb1 = im.convert("RGB")
                                t_hex = self.extract_ambient_tint(rgb1, base_hex=pal.win_bg) if pal.is_dark else pal.win_bg
                                tint_ref[0] = t_hex
                                pil = _fit_cover_rounded(rgb1, size, rad, _hex2rgb(t_hex))
                            app._ui(lambda p=pil, th=t_hex: (
                                self._transition_ambient(th) if gen == self._main_gen else None,
                                self._present_main(p, gen, dissolve=True),
                            ))
                    except Exception as e:
                        log(f"vinyl thumb stage fail {sid}: {e}")

                # 阶段二：按屏幕合理限幅下载高清预览图，超限缩图落盘后立即 _gc_preview_cache
                try:
                    if gen != self._main_gen:
                        return
                    pcache, hd_data, from_net = _preview_cache_path(sid), None, False
                    full = str(item.get("full") or "")
                    if os.path.isfile(pcache):
                        with open(pcache, "rb") as f:
                            hd_data = f.read()
                    elif full and not full.startswith(("http://", "https://")) and os.path.isfile(full):
                        with open(full, "rb") as f:
                            hd_data = f.read()
                    else:
                        hd_url = _wp_sources.full_url(item, cap_w, cap_h)
                        if hd_url and str(hd_url).startswith(("http://", "https://")):
                            with _PROXY_SEM:
                                if gen != self._main_gen:
                                    return
                                hd_data = http_get(hd_url, timeout=30, retries=1)
                            from_net = bool(hd_data)
                    if hd_data and gen == self._main_gen:
                        with Image.open(io.BytesIO(hd_data)) as im:
                            hd_rgb = im.convert("RGB")
                            if from_net:
                                try:
                                    if hd_rgb.width > cap_w or hd_rgb.height > cap_h:
                                        capped = hd_rgb.copy()
                                        capped.thumbnail((cap_w, cap_h), Image.LANCZOS)
                                        buf = io.BytesIO()
                                        capped.save(buf, "JPEG", quality=90)
                                        save_bytes = buf.getvalue()
                                    else:
                                        save_bytes = hd_data
                                    with atomic_write(pcache) as f:
                                        f.write(save_bytes)
                                    _wp_sources._gc_preview_cache()
                                except Exception:
                                    pass
                            need_tint = tint_ref[0] is None
                            t_hex = tint_ref[0] or (
                                self.extract_ambient_tint(hd_rgb, base_hex=pal.win_bg) if pal.is_dark else pal.win_bg
                            )
                            hd_pil = _fit_cover_rounded(hd_rgb, size, rad, _hex2rgb(t_hex))
                        app._ui(lambda p=hd_pil, th=t_hex, nt=need_tint: (
                            self._transition_ambient(th) if (nt and gen == self._main_gen) else None,
                            self._present_main(p, gen, dissolve=False),
                        ))
                except Exception:
                    pass

            threading.Thread(target=work, daemon=True).start()

        try:
            self._load_job = app.root.after(70, _spawn_net)
        except Exception:
            _spawn_net()

    # ── 底部横向胶片微缩拾取带（滑动窗口加载 + 透明圆角实时合底光）────

    def _film_metrics(self):
        sc = float(getattr(self, "_film_scale", current_win_scale()) or 1.0)
        return max(56, int(round(76 * CS * sc))), max(34, int(round(48 * CS * sc))), max(8, int(round(10 * CS * sc)))

    def _ensure_film_visible(self, idx):
        fcv = self._film_cv
        if fcv is None:
            return
        fw, _fh, gap = self._film_metrics()
        rw = _quiet(fcv.winfo_width) or 0
        step, vw = fw + gap, max(200, rw if rw > 10 else 600)
        x0, x1 = idx * step, idx * step + fw
        if x0 < self._film_scroll_x:
            self._film_scroll_x = max(0, x0 - gap)
        elif x1 > self._film_scroll_x + vw:
            self._film_scroll_x = max(0, x1 - vw + gap)

    def _on_film_wheel(self, e):
        fcv = self._film_cv
        if fcv is None or not self._items:
            return "break"
        fw, _fh, gap = self._film_metrics()
        rw = _quiet(fcv.winfo_width) or 0
        step, vw = fw + gap, max(200, rw if rw > 10 else 600)
        max_sc = max(0, len(self._items) * step - vw)
        self._film_scroll_x = max(0, min(max_sc, self._film_scroll_x + int((-e.delta / 120.0) * step * 2)))
        self._redraw_filmstrip()
        center_idx = max(0, min(len(self._items) - 1, int((self._film_scroll_x + vw * 0.5) // step)))
        self._prefetch_filmstrip(center_idx=center_idx)
        return "break"

    def _on_film_click(self, e):
        fw, _fh, gap = self._film_metrics()
        idx = int((e.x + self._film_scroll_x) // (fw + gap))
        if 0 <= idx < len(self._items):
            self.select(idx)

    def _prune_film_cache(self, anchor_idx):
        """超限按距当前中心距离淘汰最远胶片缓存，防止大图库长驻内存膨胀。"""
        if len(self._film_raw) <= self._FILM_CACHE_MAX:
            return
        pos_map = {it.get("sid"): i for i, it in enumerate(self._items) if it and it.get("sid")}
        ranked = sorted(self._film_raw.keys(), key=lambda s: abs(pos_map.get(s, -9999) - anchor_idx), reverse=True)
        for s in ranked[: len(self._film_raw) - self._FILM_CACHE_MAX]:
            self._film_raw.pop(s, None)

    def _prefetch_filmstrip(self, center_idx=None):
        """围绕当前焦点/视口滑动窗口按需加载全部列表胶片缩略图（无 36 张截断）。"""
        if not self._items:
            return
        app, pool, fgen = self.app, getattr(self.app, "_thumb_pool", None), self._film_gen
        fw, fh, gap = self._film_metrics()
        center = self._idx if center_idx is None else max(0, min(len(self._items) - 1, int(center_idx)))
        rw = (_quiet(self._film_cv.winfo_width) or 0) if self._film_cv is not None else 0
        vw = max(200, rw if rw > 10 else 600)
        vis_i0, vis_i1 = max(0, self._film_scroll_x // (fw + gap)), min(len(self._items), (self._film_scroll_x + vw) // (fw + gap) + 2)
        lo, hi = max(0, min(center, vis_i0) - self._FILM_WINDOW_PAD), min(len(self._items), max(center, vis_i1) + self._FILM_WINDOW_PAD)
        for i in sorted(range(lo, hi), key=lambda k: abs(k - center)):
            it = self._items[i]
            sid = it.get("sid")
            if not sid or sid in self._film_raw or sid in self._film_inflight:
                continue
            self._film_inflight.add(sid)

            def _load(item=it, s=sid, fg=fgen, w=fw, h=fh, anc=center):
                if fg != self._film_gen:
                    return
                raw = None
                try:
                    data = load_cached_thumb(s)
                    if data is None:
                        full = str(item.get("full") or "")
                        if s[:1] == "l" and os.path.isfile(full):
                            data = make_local_thumb(full, s)
                        else:
                            with _PROXY_SEM:
                                if fg != self._film_gen:
                                    return
                                data = http_get(thumb_url(item), timeout=20, retries=1)
                            if data:
                                try:
                                    with atomic_write(thumb_path(s)) as f:
                                        f.write(data)
                                    _wp_sources._gc_thumb_cache()
                                except Exception:
                                    pass
                    if data and fg == self._film_gen:
                        with Image.open(io.BytesIO(data)) as im:
                            raw = _fit_cover_rounded(im.convert("RGB"), (w, h), max(3, int(5 * CS)), bg_rgb=None)
                except Exception:
                    raw = None

                def _commit(s_=s, raw_=raw, fg_=fg, w_=w, h_=h, a_=anc):
                    if fg_ != self._film_gen:
                        return
                    self._film_inflight.discard(s_)
                    if raw_ is None or raw_.size != (w_, h_):
                        return
                    self._film_raw[s_] = raw_
                    self._prune_film_cache(a_)
                    self._redraw_filmstrip()

                app._ui(_commit)

            if pool is not None:
                if not pool.submit(_load, key=("vinyl_film", fgen, sid)):
                    self._film_inflight.discard(sid)
            else:
                threading.Thread(target=_load, daemon=True).start()

    @staticmethod
    def _compose_film_frame(raw_img, bg_rgb, is_cur):
        """将透明圆角 RGBA 胶片帧实时合成到当前环境底色 bg_rgb（零纯黑脏角、零滞后）。"""
        w, h = raw_img.size
        base = Image.new("RGBA", (w, h), bg_rgb + (255,))
        if raw_img.mode == "RGBA":
            if is_cur:
                return Image.alpha_composite(base, raw_img).convert("RGB")
            r, g, b, a = raw_img.split()
            return Image.alpha_composite(base, Image.merge("RGBA", (r, g, b, a.point(lambda v: int(v * 0.58))))).convert("RGB")
        return raw_img if is_cur else Image.blend(raw_img, Image.new("RGB", (w, h), bg_rgb), 0.42)

    def _redraw_filmstrip(self):
        fcv = self._film_cv
        if fcv is None or not _quiet(fcv.winfo_exists):
            return
        try:
            pal = _wp_theme.current_palette()
            fcv.delete("all")
            self._film_photos.clear()
            if not self._items:
                return
            fw, fh, gap = self._film_metrics()
            step = fw + gap
            rw, rh = _quiet(fcv.winfo_width) or 0, _quiet(fcv.winfo_height) or 0
            vw, vh = max(200, rw if rw > 10 else 600), max(fh + 6, rh if rh > 10 else (fh + 8))
            y0, rad = (vh - fh) // 2, max(3, int(5 * CS))
            i0, i1 = max(0, self._film_scroll_x // step), min(len(self._items), (self._film_scroll_x + vw) // step + 2)
            bg_rgb = _hex2rgb(self._ambient_bg) if self._ambient_bg else pal.win_bg_rgb
            for i in range(i0, i1):
                x, sid, is_cur = i * step - self._film_scroll_x + 2, self._items[i].get("sid", ""), (i == self._idx)
                raw = self._film_raw.get(sid)
                if raw is not None and raw.size == (fw, fh):
                    ph = ImageTk.PhotoImage(self._compose_film_frame(raw, bg_rgb, is_cur))
                    self._film_photos[i] = ph
                    fcv.create_image(x, y0, image=ph, anchor="nw")
                else:
                    _canvas_round_rect(fcv, x, y0, x + fw, y0 + fh, rad, fill=(pal.elevated if is_cur else pal.card_bg))
                if is_cur:
                    fcv.create_rectangle(x - 1, y0 - 1, x + fw + 1, y0 + fh + 1, outline=pal.brass, width=1)
        except tk.TclError:
            pass
