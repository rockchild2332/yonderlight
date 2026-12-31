# -*- coding: utf-8 -*-
"""精选横幅控制器与黑胶黄铜展厅主舞台（VinylShowcaseController）模块。"""
from wp_i18n import t as _trui
import io
import os
import threading
import time
import tkinter as tk
from PIL import Image, ImageTk

from wp_const import CS, atomic_write
from wp_net import _PROXY_SEM, RequestCancelled, http_get, log
from wp_net import http_get as _default_http_get
from wp_controls_buttons import RoundedButton
from wp_interactive_image import (_fit_cover_rounded, check_cancelled, cancellable_slot,
                                  interactive_download, write_active, decode_rgb)
from wp_provenance import verified_provenance
from wp_preview_cache import (classify_image_request, local_image_path, read_active,
                              hero_cache_path as _preview_cache_path, legacy_preview_path)
from wp_sources import (
    load_cached_thumb,
    res_tag_of, src_name_of, thumb_path, thumb_url,
)
import wp_sources as _wp_sources
import wp_theme as _wp_theme
from wp_theme import _hex2rgb, contrast_ratio, lerp_color
from wp_util import current_win_scale, dyn_font, register_scale_listener
from wp_widgets import BrassScaleSlider, _canvas_round_rect
from wp_hero_compat import HeroController
from wp_caption_view import CaptionLine
from wp_latest_jobs import LatestJobPool
from wp_filmstrip import FilmstripJobs, film_identity
from wp_i18n import t, fmt_interval_short, display_source_name


def _quiet(fn, *args, **kwargs):
    """安全调用 Tk 控件方法，忽略已销毁引发的 TclError。"""
    try:
        return fn(*args, **kwargs)
    except tk.TclError:
        return None


def _artwork_identity(item, dimensions):
    """Resolve source before SID-based caches; same SID can refer to local or remote."""
    url = _wp_sources.full_url(item, *dimensions)
    kind = classify_image_request(item, url)
    source = local_image_path(item, url) if kind == "local" else url
    return kind, str(item.get("sid") or ""), source


def _sync_gallery_toolbar_bg(tb, col_hex, *, controls=True):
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
    if not controls:
        return
    for bname in ("retry_btn", "hidden_btn"):
        btn = getattr(tb, bname, None)
        if btn is not None and hasattr(btn, "set_state"):
            if hasattr(btn, "set_host_bg"):
                _quiet(btn.set_host_bg, col_hex)
            _quiet(btn.set_state, bg=col_hex)


class VinylShowcaseController(FilmstripJobs):
    """黑胶展厅与黄铜刻度主舞台控制器：巨幅单画 + 策展台 + 横向胶片微缩拾取带。"""

    _FILM_WINDOW_PAD = 18
    _FILM_CACHE_MAX = 96
    def __init__(self, app):
        self.app = app
        self._main_jobs = LatestJobPool(2, "wp-vinyl")
        self._main_cancel_event = threading.Event()
        self._artwork_paused = False
        self._items, self._idx = [], 0
        self._stage = self._main_cv = self._main_img_id = None
        self._main_photo = self._main_photo_size = self._main_pil = None
        self._display_sid = self._display_identity = None
        self._main_gen = self._film_gen = self._film_scroll_x = 0
        self._resize_job = self._load_job = self._film_cv = None
        self._film_photos, self._film_raw, self._film_inflight = {}, {}, {}
        self._counter_lbl = self._meta_tag = self._title_lbl = self._author_lbl = self._caption = None
        self._caption_spacer = None
        self._interval_val_lbl = self._slider = self._apply_btn = self._fav_btn = None
        self._fav_style = self._top_frame = self._div_line = self._strip_bar = None
        self._film_scale, self._last_stage_sz = current_win_scale(), (0, 0)
        self._ambient_widgets = []
        self._status_view = None
        self._ambient_bg = self._ambient_target = self._artwork_ambient_bg = None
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
        for tab in list(getattr(app, "_vinyl_nav_tabs", ()) or ()):
            if _quiet(tab.winfo_exists):
                tab.set_bg(col_hex)
        sctrl = getattr(app, "_search_ctrl", None)
        if sctrl is not None and hasattr(sctrl, "set_search_ambient_bg"):
            sctrl.set_search_ambient_bg(col_hex)
        _sync_gallery_toolbar_bg(getattr(app, "_gallery_toolbar", None), col_hex, controls=False)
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
        if self._apply_btn is not None and _quiet(self._apply_btn.winfo_exists):
            self._apply_btn.set_host_bg(col_hex)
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
    def _cancel_main_work(self):
        self._main_cancel_event.set()
        self._main_gen += 1
        self._main_jobs.cancel(self)
        anim = getattr(self.app, "anim", None)
        if anim is not None:
            anim.cancel("vinyl_main")
        for attr in ("_resize_job", "_load_job"):
            job = getattr(self, attr, None)
            if job:
                _quiet(self.app.root.after_cancel, job)
                setattr(self, attr, None)

    def pause_artwork(self):
        self._artwork_paused = True
        self._cancel_main_work()
        self._cancel_film_jobs()

    def resume_artwork(self):
        self._artwork_paused = False
        stage = self._stage
        def visible_resume():
            if (not self._artwork_paused and stage is not None and self._stage is stage
                    and _quiet(stage.winfo_ismapped) and self._cur_item()):
                self._load_main_artwork(self._cur_item())
                self._prefetch_filmstrip()
        if stage is not None:
            try:
                self.app.root.after_idle(visible_resume)
            except (AttributeError, tk.TclError):
                visible_resume()

    def reset_state(self):
        """主题或方案重建时复位画布、环境光动画、列表与控件引用。"""
        self._cancel_main_work()
        self._film_gen += 1
        anim = getattr(self.app, "anim", None)
        if anim is not None:
            anim.cancel("vinyl_ambient")
        if self._caption is not None:
            dispose = getattr(self._caption, "dispose", None)
            if callable(dispose):
                dispose()
            else:
                self._caption.set_item(None)
        self._clear_status_view()
        self._items.clear()
        self._idx = 0
        self._stage = self._main_cv = self._film_cv = self._slider = self._apply_btn = self._fav_btn = None
        self._counter_lbl = self._meta_tag = self._title_lbl = self._author_lbl = self._interval_val_lbl = self._caption = None
        self._caption_spacer = None
        self._top_frame = self._div_line = self._strip_bar = None
        self._ambient_widgets.clear()
        self._ambient_bg = self._ambient_target = self._artwork_ambient_bg = None
        self._heavy_sync_ts = self._wheel_ts = 0.0
        self._main_photo = self._main_photo_size = self._main_pil = self._main_img_id = None
        self._display_sid = self._display_identity = None
        self._film_photos.clear()
        self._film_raw.clear()
        self._cancel_film_jobs()
        self._film_scroll_x, self._fav_style, self._last_stage_sz = 0, None, (0, 0)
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
        self._caption = CaptionLine(app, art_box, max_chars=108, lines=2, artwork_mood=True)
        self._caption_spacer = tk.Frame(art_box, bg=pal.win_bg, height=self._caption.label.winfo_reqheight()+int(10*CS))
        self._caption_spacer.pack(side="bottom", fill="x")
        cv = tk.Canvas(art_box, bg=pal.win_bg, highlightthickness=0, bd=0, cursor="hand2")
        cv.pack(side="top", fill="both", expand=True)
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
        self._meta_tag = tk.Label(tag_row, text=t("UHD 4K  •  精选", "UHD 4K  •  CURATED"), bg=pal.win_bg, fg=pal.muted,
                                  font=dyn_font(12), anchor="w")
        self._meta_tag.pack(side="left")

        self._title_lbl = tk.Label(inner, text=_trui("静候画作展开…", 'Preparing artwork…'), bg=pal.win_bg, fg=pal.ink,
                                   font=dyn_font(26), justify="left", anchor="w", wraplength=int(360 * CS))
        self._title_lbl.pack(fill="x", anchor="w", pady=(int(14 * CS), int(8 * CS)))
        self._author_lbl = tk.Label(inner, text="—", bg=pal.win_bg, fg=pal.muted, font=dyn_font(14), anchor="w")
        self._author_lbl.pack(fill="x", anchor="w", pady=(0, int(25 * CS)))

        iv_hdr = tk.Frame(inner, bg=pal.win_bg)
        iv_hdr.pack(fill="x", pady=(0, int(4 * CS)))
        iv_lbl = tk.Label(iv_hdr, text=t("轮换间隔", "ROTATION INTERVAL"), bg=pal.win_bg, fg=pal.muted, font=dyn_font(12))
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
        # Same button mechanics as dialogs/settings; retain the vinyl brass
        # outline and translucent ambient fill rather than recoloring the theme.
        self._apply_btn = RoundedButton(act_row, text=_trui("设为桌面壁纸", "Apply wallpaper"),
            command=self._apply_current, variant="ghost", host_bg=pal.win_bg,
            fg=pal.ink, border=pal.brass, hover_border=pal.brass, font=dyn_font(14),
            padx=22, pady=9)
        self._apply_btn.pack(side="left")
        self._fav_btn = RoundedButton(act_row, command=self._toggle_fav_current, icon="heart",
            variant="ghost", host_bg=pal.win_bg, fg=pal.muted, border=pal.hairline,
            hover_border=pal.brass)
        self._fav_btn.pack(side="left", padx=(int(12 * CS), 0))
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
            stage, top, art_box, cv, self._caption_spacer, info, inner, tag_row, tag_dot,
            self._meta_tag, self._title_lbl, self._author_lbl, self._caption.label,
            iv_hdr, iv_lbl, self._interval_val_lbl, act_row,
            strip_bar, self._counter_lbl, fcv,
        ]
        stage.bind("<Configure>", self._on_stage_resize)
        stage.bind("<Destroy>", lambda e: (self._cancel_main_work(), self._cancel_film_jobs())
                   if e.widget is stage and self._stage is stage else None, add="+")
        register_scale_listener(self._on_scale_change)
        return stage

    def _on_scale_change(self, sc):
        """全局窗口缩放唯一数据源：同步按钮、心形图标、黄铜滑轨与胶片条高度及缩略图尺寸。"""
        if not _wp_theme.current_palette().is_dark or self._stage is None or not _quiet(self._stage.winfo_exists):
            return
        sc = float(sc)
        # RoundedButton owns its own scale listener and geometry.
        if self._fav_btn is not None:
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
            self._cancel_film_jobs()
            self._prefetch_filmstrip()
        self._position_art_caption()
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
        self._position_art_caption()
        self._redraw_filmstrip()

    @staticmethod
    def _fmt_interval(m):
        return fmt_interval_short(m)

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
        btn.set_host_bg(self._ambient_bg or pal.win_bg)
        style = is_fav, pal.brass, pal.muted, pal.hairline
        if style != self._fav_style:
            self._fav_style = style
            btn.set_icon("heart_fill" if is_fav else "heart")
            col = pal.brass if is_fav else pal.muted
            btn.set_state(fg=col, hover_fg=pal.brass,
                          border=pal.brass if is_fav else pal.hairline, hover_border=pal.brass)

    def _clear_status_view(self):
        frame, self._status_view = self._status_view, None
        if frame is not None:
            _quiet(frame.destroy)

    def show_status_view(self, icon, title, sub="", actions=()):
        """Expose the same recovery actions as the wall; never leave old art interactive."""
        if self._items:
            self.set_items([])
        self._clear_status_view()
        if self._stage is None or not _quiet(self._stage.winfo_exists):
            return
        from wp_grid_helpers import render_empty_state
        frame = tk.Frame(self._stage, bg=_wp_theme.current_palette().win_bg)
        self._status_view = frame
        frame.place(x=0, y=0, relwidth=1, relheight=1)
        frame.lift()
        render_empty_state(frame, icon, title, sub, actions)

    def set_items(self, items):
        """更新展厅壁纸列表，立即清理旧批次 _film_raw 内存并刷新主展画与胶片带。"""
        self._items = list(items or [])
        keep_keys = {film_identity(it) for it in self._items if it and it.get("sid")}
        for stale in set(self._film_raw) - keep_keys:
            self._film_raw.pop(stale, None)
        self._cancel_film_jobs(keep_keys)
        if not self._items:
            self._cancel_main_work()
            self._film_gen += 1
            self._idx = 0
            self._film_photos.clear()
            self._film_raw.clear()
            self._cancel_film_jobs()
            self._update_meta(None)
            self._transition_ambient(_wp_theme.current_palette().win_bg)
            self._redraw_filmstrip()
            self._draw_empty_main()
            return
        self._clear_status_view()
        if self._idx >= len(self._items):
            self._idx = 0
        self._film_scroll_x = 0
        self.select(self._idx)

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
        if self._display_identity != _artwork_identity(it, self._preview_cap_dims()):
            # Do not show a previous photo underneath the next photo's caption.
            self._cancel_main_work()
            self._draw_main_placeholder(t("画作加载中…", "Loading artwork…"))
        self._update_meta(it)
        self.refresh_fav()
        self._ensure_film_visible(self._idx)
        self._redraw_filmstrip()
        self._prefetch_filmstrip()
        self._load_main_artwork(it)

    def _update_meta(self, item):
        if self._caption is not None: self._caption.set_item(item)
        n = len(self._items)
        if self._counter_lbl is not None:
            _quiet(self._counter_lbl.configure, text=f"{(f'{self._idx + 1:02d}' if n else '00')} / {n:02d}")
        if not item:
            if self._meta_tag is not None: _quiet(self._meta_tag.configure, text=t("UHD 4K  •  空", "UHD 4K  •  EMPTY"))
            if self._title_lbl is not None: _quiet(self._title_lbl.configure, text=_trui("暂无可展出的画作", 'No artwork yet'))
            if self._author_lbl is not None: _quiet(self._author_lbl.configure, text=_trui("点击右上角刷新或切换图源", 'Refresh or change the source'))
            return
        src, res = display_source_name(src_name_of(item) or t("精选", "CURATED")).upper(), (res_tag_of(item) or "UHD 4K")
        author, title = (item.get("author") or t("未知作者", "Unknown Artist")), (item.get("label") or t("无题", "Untitled Study"))
        if self._meta_tag is not None: _quiet(self._meta_tag.configure, text=f"{res}  •  {src}")
        if self._title_lbl is not None: _quiet(self._title_lbl.configure, text=title)
        if self._author_lbl is not None: _quiet(self._author_lbl.configure, text="  /  ".join(x for x in (author, res, verified_provenance(item).get("license_name")) if x))

    def _draw_main_placeholder(self, text):
        cv = self._main_cv
        self._display_sid = self._display_identity = None
        self._main_photo = self._main_photo_size = self._main_pil = self._main_img_id = None
        if cv is None:
            return
        _quiet(cv.delete, "all")
        rw, rh = _quiet(cv.winfo_width) or 0, _quiet(cv.winfo_height) or 0
        w, h = max(200, rw), max(160, rh)
        _quiet(cv.create_text, w // 2, h // 2, text=text, fill=_wp_theme.current_palette().muted, font=dyn_font(13))

    def _draw_empty_main(self):
        self._draw_main_placeholder(t("暂无画作", "NO ARTWORK"))

    def _target_main_size(self):
        cv = self._main_cv
        if cv is None:
            return (640, 400)
        rw, rh = _quiet(cv.winfo_width) or 0, _quiet(cv.winfo_height) or 0
        cw, ch = max(240, rw if rw > 10 else int(640 * CS)), max(180, rh if rh > 10 else int(400 * CS))
        tw, th = (int(ch * 1.6), ch) if (cw / ch > 1.6) else (cw, int(cw / 1.6))
        return max(160, tw), max(100, th)

    def _position_art_caption(self):
        if self._caption is not None and self._main_cv is not None and self._caption_spacer is not None:
            target = self._target_main_size()
            self._caption.place_below(self._main_cv, self._caption_spacer, target)

    def _on_main_resize(self, _e=None):
        self._position_art_caption()
        if not self._cur_item():
            return
        self._cancel_main_work()
        def reload_current():
            self._resize_job = None
            self._load_main_artwork(self._cur_item())
        self._resize_job = self.app.root.after(180, reload_current)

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
            else:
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
            self._display_sid = str((self._cur_item() or {}).get("sid") or "")
            self._display_identity = _artwork_identity(self._cur_item() or {}, self._preview_cap_dims())
            if self._caption is not None:
                self._caption.set_artwork(self._cur_item(), pil)
                self._caption.place_below(cv, self._caption_spacer, pil.size)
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
        """Prioritize the latest selection/resize; validate before publishing or caching."""
        if not item or self._artwork_paused:
            return
        app, pal = self.app, _wp_theme.current_palette()
        self._main_cancel_event.set()
        self._main_cancel_event = cancel_event = threading.Event()
        self._main_jobs.cancel(self)
        self._main_gen += 1
        gen = self._main_gen
        if self._load_job is not None:
            _quiet(app.root.after_cancel, self._load_job)
            self._load_job = None
        size, rad, sid = self._target_main_size(), max(6, int(10 * CS)), item.get("sid", "")
        cap_w, cap_h = self._preview_cap_dims()
        identity = _artwork_identity(item, (cap_w, cap_h))
        kind, _, source = identity
        if self._display_identity != identity and self._display_sid is not None:
            self._draw_main_placeholder(t("画作加载中…", "Loading artwork…"))
        cached_thumb, tcache, tint_ref = None, "", [None]
        if kind == "remote":
            try:
                tcache = thumb_path(sid)
                cached_thumb = read_active(tcache, cancel_event, 2 * 1024 * 1024)
            except RequestCancelled:
                return
            except (OSError, ValueError):
                cached_thumb = None
        def present(pil, tint, dissolve, transition=True):
            if cancel_event.is_set() or gen != self._main_gen:
                return
            if transition:
                self._transition_ambient(tint)
            self._present_main(pil, gen, dissolve=dissolve)
            if self._display_sid == str(sid or ""):
                self._display_identity = identity
        def picture(rgb):
            tint = tint_ref[0] or (
                self.extract_ambient_tint(rgb, base_hex=pal.win_bg) if pal.is_dark else pal.win_bg)
            return _fit_cover_rounded(rgb, size, rad, _hex2rgb(tint)), tint
        if cached_thumb:
            try:
                pil, tint = picture(decode_rgb(cached_thumb, cancel_event, 2_000_000))
                tint_ref[0] = tint
                present(pil, tint, True)
            except RequestCancelled:
                return
            except Exception:
                cached_thumb = None  # corrupt same-photo cache: try a fresh source once
        def fetch(url, timeout):
            with cancellable_slot(_PROXY_SEM, cancel_event):
                return interactive_download(http_get, _default_http_get, url, cancel_event,
                                            timeout=timeout, retries=1)
        def cache(path, data, gc_cache):
            try:
                write_active(path, data, cancel_event, writer=atomic_write)
                check_cancelled(cancel_event)
                gc_cache()
            except RequestCancelled:
                raise
            except Exception:
                pass  # valid image display survives a non-writable cache
        def failed():
            if not cancel_event.is_set() and gen == self._main_gen and (kind != "remote" or self._display_identity != identity):
                note = (t("本地图像不存在或无法读取", "Local image missing or unreadable")
                        if kind in ("local", "missing_local") else t("画作加载失败，滚轮翻片或刷新重试", "Artwork failed to load. Scroll or refresh to retry."))
                self._draw_main_placeholder(note)
                if self._caption is not None:
                    self._caption.mark_unavailable(item)
        def work():
            finished = False
            try:
                check_cancelled(cancel_event)
                if kind != "remote":
                    if kind == "local" and os.path.isfile(source):
                        rgb = decode_rgb(read_active(source, cancel_event), cancel_event, orient=True)
                        pil, tint = picture(rgb)
                        check_cancelled(cancel_event)
                        app._ui(lambda p=pil, th=tint: present(p, th, False))
                        finished = True
                    return  # never treat an invalid/offline local mapping as a remote request
                if not cached_thumb:
                    try:
                        url = thumb_url(item)
                        data = fetch(url, 25) if classify_image_request(item, url) == "remote" else None
                        if data:
                            rgb = decode_rgb(data, cancel_event, 2_000_000)
                            pil, tint = picture(rgb)
                            check_cancelled(cancel_event)
                            tint_ref[0] = tint
                            if tcache and len(data) <= 2 * 1024 * 1024:
                                cache(tcache, data, _wp_sources._gc_thumb_cache)
                            check_cancelled(cancel_event)
                            app._ui(lambda p=pil, th=tint: present(p, th, True))
                    except RequestCancelled:
                        raise
                    except Exception as e:
                        if not cancel_event.is_set():
                            log(f"vinyl thumb stage fail {sid}: {e}")
                check_cancelled(cancel_event)
                pcache, rgb = "", None
                try:
                    pcache = _preview_cache_path(item, source, (cap_w, cap_h))
                    if pcache:
                        rgb = decode_rgb(read_active(pcache, cancel_event), cancel_event)
                except RequestCancelled:
                    raise
                except Exception:
                    pass  # bad same-photo preview cache must not mask source fallback
                if rgb is None:
                    from_source = False
                    try:
                        data = fetch(source, 30)
                        if not data:
                            raise OSError("empty source image")
                        rgb = decode_rgb(data, cancel_event)
                        from_source = True
                    except RequestCancelled:
                        raise
                    except Exception:
                        # Legacy SID-only preview is offline fallback, not an exact hit.
                        old = legacy_preview_path(item, source)
                        if not old:
                            return
                        rgb = decode_rgb(read_active(old, cancel_event), cancel_event)
                    if pcache and from_source:
                        if rgb.width > cap_w or rgb.height > cap_h:
                            capped = rgb.copy()
                            capped.thumbnail((cap_w, cap_h), Image.LANCZOS)
                            buf = io.BytesIO()
                            capped.save(buf, "JPEG", quality=90)
                            data = buf.getvalue()
                        cache(pcache, data, _wp_sources._gc_preview_cache)
                check_cancelled(cancel_event)
                need_tint = tint_ref[0] is None
                pil, tint = picture(rgb)
                check_cancelled(cancel_event)
                app._ui(lambda p=pil, th=tint, nt=need_tint: present(p, th, False, nt))
                finished = True
            except RequestCancelled:
                cancel_event.set()
            except Exception:
                pass
            finally:
                if not finished and not cancel_event.is_set():
                    app._ui(failed)
        def spawn():
            self._load_job = None
            if not cancel_event.is_set() and gen == self._main_gen:
                self._main_jobs.submit(self, work)
        try:
            self._load_job = app.root.after(70, spawn)
        except Exception:
            spawn()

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
                x, identity, is_cur = i * step - self._film_scroll_x + 2, film_identity(self._items[i]), (i == self._idx)
                raw = self._film_raw.get(identity)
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
