# -*- coding: utf-8 -*-
"""高定统一控件家族：Linear / Raycast 级 8px 圆角、32px 同高、PIL 4× 超采样抗锯齿控件库。"""
import inspect
import math
import tkinter as tk
import tkinter.font as tkfont
import weakref
from PIL import Image, ImageDraw, ImageFilter, ImageTk

from wp_const import CS
import wp_theme as _wp_theme
from wp_theme import _hex2rgb, _lerp, _valid_hex, lerp_color
import wp_util as _wp_util
from wp_util import current_win_scale, dyn_font

CTRL_R = 8
CTRL_H = 32
ICON_STROKE = 1.5

_ICON_CACHE = {}
_SCALED_CONTROLS = weakref.WeakSet()

__all__ = (
    "CTRL_R",
    "CTRL_H",
    "ICON_STROKE",
    "ctrl_radius",
    "ctrl_height",
    "draw_ctrl_icon",
    "RoundedButton",
    "SegmentedControl",
    "MiniStepper",
    "CompactSwitch",
    "ToggleSwitch",
)


def _pal():
    return _wp_theme.current_palette()


def _quiet(fn, *args, **kwargs):
    """安全调用 Tk 方法，忽略已销毁引发的 TclError。"""
    try:
        return fn(*args, **kwargs)
    except tk.TclError:
        return None


def ctrl_radius(sc=None):
    """返回统一 8px 基准圆角（按系统 DPI 与窗口缩放倍率自适应）。"""
    s = current_win_scale() if sc is None else float(sc)
    return max(6, int(round(CTRL_R * CS * s)))


def ctrl_height(sc=None):
    """返回统一 32px 基准行高（按系统 DPI 与窗口缩放倍率自适应）。"""
    s = current_win_scale() if sc is None else float(sc)
    return max(28, int(round(CTRL_H * CS * s)))


def _rgba(col, alpha=255):
    if isinstance(col, str):
        return _hex2rgb(col) + (int(alpha),)
    if len(col) == 3:
        return (int(col[0]), int(col[1]), int(col[2]), int(alpha))
    return (int(col[0]), int(col[1]), int(col[2]), int(col[3]))


def _parent_bg(parent, fallback=None):
    """读取父容器背景色（合法 #RRGGBB 时沿用，确保圆角无脏角）。"""
    fb = _pal().win_bg if fallback is None else fallback
    if parent is None:
        return fb
    try:
        c = str(parent.cget("bg") or "")
        if _valid_hex(c):
            return c
    except Exception:
        pass
    return fb


def _measure_text(widget, font, text):
    """测量单行文本像素宽高，兼容 tkfont.Font 与静态字体元组。"""
    s = str(text or "")
    if hasattr(font, "measure") and hasattr(font, "metrics"):
        return int(font.measure(s)), int(font.metrics("linespace"))
    try:
        root = widget.winfo_toplevel()
        f = tkfont.Font(root=root, font=font)
        return int(f.measure(s)), int(f.metrics("linespace"))
    except Exception:
        return max(12, len(s) * int(round(12 * CS))), max(16, int(round(18 * CS)))


def _call_cb(cb, *args):
    """兼容 0 参与带参回调（避免历史 command=lambda: ... 与 on_change=lambda v: ... 签名分歧）。"""
    if not callable(cb):
        return None
    if not args:
        return cb()
    try:
        sig = inspect.signature(cb)
        params = list(sig.parameters.values())
        accepts_pos = any(
            p.kind in (inspect.Parameter.POSITIONAL_ONLY,
                       inspect.Parameter.POSITIONAL_OR_KEYWORD,
                       inspect.Parameter.VAR_POSITIONAL)
            for p in params
        )
        return cb(*args) if accepts_pos else cb()
    except (ValueError, TypeError):
        try:
            return cb(*args)
        except TypeError:
            return cb()


def _dispatch_scale(sc):
    """模块级单一缩放分发器：仅向存活控件转发 rescale，销毁即零泄漏。"""
    for ctrl in list(_SCALED_CONTROLS):
        try:
            if ctrl.winfo_exists():
                ctrl.rescale(sc)
            else:
                _SCALED_CONTROLS.discard(ctrl)
        except tk.TclError:
            _SCALED_CONTROLS.discard(ctrl)


def _register_scaled(ctrl):
    _SCALED_CONTROLS.add(ctrl)
    _wp_util.register_scale_listener(_dispatch_scale)


def _unregister_scaled(ctrl):
    _SCALED_CONTROLS.discard(ctrl)


def _rline(d, p0, p1, col, w):
    """绘制带圆端笔触的线段。"""
    d.line([p0, p1], fill=col, width=w)
    r = w / 2.0
    for x, y in (p0, p1):
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)


def _rpoly(d, pts, col, w):
    """绘制带圆端与圆滑折点的折线。"""
    for i in range(len(pts) - 1):
        _rline(d, pts[i], pts[i + 1], col, w)


def draw_ctrl_icon(kind, px, col, stroke_px=ICON_STROKE):
    """4× 超采样绘制统一 1.5px 圆端笔触内联线性微图标，返回 RGBA Image。"""
    px = max(10, int(round(px)))
    rgba = _rgba(col)
    key = (str(kind), px, rgba, round(float(stroke_px), 2))
    hit = _ICON_CACHE.get(key)
    if hit is not None:
        return hit
    ss = 4
    s = float(px * ss)
    im = Image.new("RGBA", (px * ss, px * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(im, "RGBA")
    w = max(3, int(round(float(stroke_px) * ss * max(0.85, px / 16.0))))
    cx, cy = s * 0.5, s * 0.5
    m = s * 0.16

    if kind == "key":
        kx, ky, kr = s * 0.31, cy, s * 0.16
        d.ellipse([kx - kr, ky - kr, kx + kr, ky + kr], outline=rgba, width=w)
        _rline(d, (kx + kr - w * 0.25, cy), (s * 0.86, cy), rgba, w)
        _rline(d, (s * 0.68, cy), (s * 0.68, cy + s * 0.16), rgba, w)
        _rline(d, (s * 0.82, cy), (s * 0.82, cy + s * 0.13), rgba, w)
    elif kind == "refresh":
        rr = s * 0.31
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], 35, 315, fill=rgba, width=w)
        ar = math.radians(35)
        ax, ay = cx + rr * math.cos(ar), cy - rr * math.sin(ar)
        al = s * 0.16
        _rpoly(d, [(ax - al * 0.95, ay - al * 0.15), (ax, ay), (ax - al * 0.10, ay - al * 0.95)], rgba, w)
    elif kind == "download":
        _rline(d, (cx, s * 0.16), (cx, s * 0.64), rgba, w)
        _rpoly(d, [(s * 0.32, s * 0.46), (cx, s * 0.66), (s * 0.68, s * 0.46)], rgba, w)
        _rpoly(d, [(m, s * 0.66), (m, s * 0.82), (s - m, s * 0.82), (s - m, s * 0.66)], rgba, w)
    elif kind == "upload":
        _rline(d, (cx, s * 0.64), (cx, s * 0.18), rgba, w)
        _rpoly(d, [(s * 0.32, s * 0.36), (cx, s * 0.16), (s * 0.68, s * 0.36)], rgba, w)
        _rpoly(d, [(m, s * 0.66), (m, s * 0.82), (s - m, s * 0.82), (s - m, s * 0.66)], rgba, w)
    elif kind == "folder":
        x0, y0, x1, y1 = m, s * 0.34, s - m, s * 0.78
        d.rounded_rectangle([x0, y0, x1, y1], radius=s * 0.08, outline=rgba, width=w)
        _rpoly(d, [(x0 + s * 0.03, y0), (x0 + s * 0.14, y0 - s * 0.11),
                   (x0 + s * 0.42, y0 - s * 0.11), (x0 + s * 0.50, y0)], rgba, w)
    elif kind == "globe":
        rr = s * 0.34
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=rgba, width=w)
        d.ellipse([cx - rr * 0.48, cy - rr, cx + rr * 0.48, cy + rr], outline=rgba, width=max(2, w - 1))
        _rline(d, (cx - rr, cy), (cx + rr, cy), rgba, max(2, w - 1))
    elif kind in ("heart", "heart_fill"):
        pts = [(cx + 16 * math.sin(t) ** 3 * s * 0.0235,
                cy - (13 * math.cos(t) - 5 * math.cos(2 * t)
                      - 2 * math.cos(3 * t) - math.cos(4 * t)) * s * 0.0235 + s * 0.025)
               for t in (math.pi * 2 * i / 72 for i in range(72))]
        if kind == "heart_fill":
            d.polygon(pts, fill=rgba)
        else:
            d.polygon(pts, outline=rgba, width=w)
    elif kind == "check":
        _rpoly(d, [(s * 0.20, s * 0.52), (s * 0.42, s * 0.74), (s * 0.80, s * 0.28)], rgba, w)
    elif kind == "plus":
        _rline(d, (s * 0.22, cy), (s * 0.78, cy), rgba, w)
        _rline(d, (cx, s * 0.22), (cx, s * 0.78), rgba, w)
    elif kind == "minus":
        _rline(d, (s * 0.22, cy), (s * 0.78, cy), rgba, w)
    elif kind == "search":
        scx, scy, rr = s * 0.43, s * 0.43, s * 0.24
        d.ellipse([scx - rr, scy - rr, scx + rr, scy + rr], outline=rgba, width=w)
        _rline(d, (scx + rr * 0.70, scy + rr * 0.70), (s * 0.84, s * 0.84), rgba, w)
    elif kind == "close":
        _rline(d, (s * 0.24, s * 0.24), (s * 0.76, s * 0.76), rgba, w)
        _rline(d, (s * 0.76, s * 0.24), (s * 0.24, s * 0.76), rgba, w)
    elif kind in ("back", "arrow_left"):
        _rpoly(d, [(s * 0.62, s * 0.20), (s * 0.34, cy), (s * 0.62, s * 0.80)], rgba, w)
    elif kind == "copy":
        d.rounded_rectangle([s * 0.34, s * 0.34, s * 0.82, s * 0.82], radius=s * 0.08, outline=rgba, width=w)
        _rpoly(d, [(s * 0.66, s * 0.34), (s * 0.66, s * 0.18), (s * 0.18, s * 0.18),
                   (s * 0.18, s * 0.66), (s * 0.34, s * 0.66)], rgba, w)
    elif kind == "eye":
        d.arc([s * 0.12, s * 0.22, s * 0.88, s * 0.78], 195, 345, fill=rgba, width=w)
        d.arc([s * 0.12, s * 0.22, s * 0.88, s * 0.78], 15, 165, fill=rgba, width=w)
        rr = s * 0.11
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=rgba, width=w)
    elif kind == "external":
        _rpoly(d, [(s * 0.56, s * 0.20), (s * 0.80, s * 0.20), (s * 0.80, s * 0.44)], rgba, w)
        _rline(d, (s * 0.46, s * 0.54), (s * 0.78, s * 0.22), rgba, w)
        _rpoly(d, [(s * 0.46, s * 0.24), (s * 0.20, s * 0.24), (s * 0.20, s * 0.80),
                   (s * 0.76, s * 0.80), (s * 0.76, s * 0.54)], rgba, w)
    elif kind == "trash":
        _rline(d, (s * 0.18, s * 0.28), (s * 0.82, s * 0.28), rgba, w)
        _rpoly(d, [(s * 0.38, s * 0.28), (s * 0.38, s * 0.18), (s * 0.62, s * 0.18), (s * 0.62, s * 0.28)], rgba, w)
        d.rounded_rectangle([s * 0.26, s * 0.28, s * 0.74, s * 0.82], radius=s * 0.06, outline=rgba, width=w)
    elif kind == "history":
        rr = s * 0.32
        d.arc([cx - rr, cy - rr, cx + rr, cy + rr], -40, 250, fill=rgba, width=w)
        _rpoly(d, [(cx, s * 0.32), (cx, cy), (cx + s * 0.14, cy + s * 0.08)], rgba, w)
    else:
        rr = s * 0.26
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=rgba, width=w)

    out = im.resize((px, px), Image.LANCZOS)
    if len(_ICON_CACHE) >= 256:
        _ICON_CACHE.clear()
    _ICON_CACHE[key] = out
    return out


def _render_rrect_rgba(w, h, r, host_bg, fill_col, border_col=None, border_px=1.0, ss=4):
    """PIL 4× 超采样渲染抗锯齿圆角矩形（返回 RGBA Image，四角无缝贴合 host_bg）。"""
    W, H = max(4, int(w) * ss), max(4, int(h) * ss)
    R = min(int(round(r * ss)), W // 2, H // 2)
    img = Image.new("RGBA", (W, H), _rgba(host_bg))
    if fill_col is not None or border_col is not None:
        d = ImageDraw.Draw(img, "RGBA")
        bw = max(ss, int(round(float(border_px) * ss))) if border_col else 0
        d.rounded_rectangle(
            [0, 0, W - 1, H - 1],
            radius=R,
            fill=(_rgba(fill_col) if fill_col is not None else None),
            outline=(_rgba(border_col) if border_col is not None else None),
            width=bw,
        )
    return img.resize((max(1, int(w)), max(1, int(h))), Image.LANCZOS)


class RoundedButton(tk.Canvas):
    """统一高定 8px 圆角 32px 基准高按钮（primary / secondary / ghost，100% 兼容 FlatButton）。"""

    _SWALLOW_CFG = frozenset((
        "highlightthickness", "highlightbackground", "highlightcolor",
        "bd", "borderwidth", "relief", "activebackground", "activeforeground",
        "disabledforeground",
    ))

    def __init__(
        self, parent, text="", command=None, primary=False, variant=None,
        bg=None, width=None, height=None, padx=None, pady=None,
        icon=None, font_size=13, **kw
    ):
        accent = bool(kw.pop("accent", False))
        explicit_host = kw.pop("host_bg", None)
        fg_kw = kw.pop("fg", None)
        hbg_kw = kw.pop("hover_bg", None)
        hfg_kw = kw.pop("hover_fg", None)
        bd_kw = kw.pop("border", None)
        hbd_kw = kw.pop("hover_border", None)
        font_kw = kw.pop("font", None)
        bold_kw = bool(kw.pop("bold", False))
        state_kw = kw.pop("state", "normal")
        for k in list(kw):
            if k in self._SWALLOW_CFG:
                kw.pop(k, None)

        pal = _pal()
        is_legacy = (variant is None and not primary and not accent
                     and (fg_kw is not None or hbg_kw is not None or hfg_kw is not None))
        if variant is not None:
            self._variant = str(variant)
        elif primary or accent:
            self._variant = "primary"
        elif is_legacy:
            self._variant = "custom"
        else:
            self._variant = "secondary"

        if explicit_host is not None and _valid_hex(explicit_host):
            self._host_bg = explicit_host
        elif not is_legacy and bg is not None and _valid_hex(bg):
            self._host_bg = bg
        else:
            self._host_bg = _parent_bg(parent, pal.win_bg)

        self._cmd = command
        self._text = str(text or "")
        self._icon = icon
        self._font_size = float(font_size)
        self._bold = bold_kw
        self._custom_font = font_kw
        self._sc = current_win_scale()
        self._fixed_base_w = (None if width is None else max(20.0, float(width) / max(0.5, self._sc)))
        self._fixed_base_h = (None if height is None else max(20.0, float(height) / max(0.5, self._sc)))
        self._custom_padx = None if padx is None else float(padx)
        self._custom_pady = None if pady is None else float(pady)
        self._enabled = (str(state_kw).lower() != "disabled")
        self._hover = False
        self._pressed = False
        self._overrides = {
            "bg": (bg if is_legacy and bg is not None else None),
            "fg": fg_kw,
            "hover_bg": hbg_kw,
            "hover_fg": hfg_kw,
            "border": bd_kw,
            "hover_border": hbd_kw,
        }
        self._photo = None
        self._photo_cache = {}
        self._bg_item = None
        self._text_item = None
        self._w = self._h = 1

        super().__init__(
            parent, width=1, height=1, bg=self._host_bg,
            highlightthickness=0, bd=0,
            cursor=("hand2" if self._enabled else ""),
            **kw,
        )
        self._resolve_colors()
        self._sync_geometry()
        self._redraw()

        self.bind("<Enter>", lambda _e: self._tint(True))
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        _register_scaled(self)

    @property
    def _command(self):
        return self._cmd

    @_command.setter
    def _command(self, fn):
        self._cmd = fn

    def _font_obj(self):
        if self._custom_font is not None:
            return self._custom_font
        return dyn_font(self._font_size, bold=self._bold, root=self.winfo_toplevel())

    def _resolve_colors(self):
        pal = _pal()
        v = self._variant
        if v == "primary":
            bg, hbg = pal.accent, pal.accent_hl
            fg, hfg = pal.accent_text, pal.accent_text
            bd, hbd = None, None
        elif v == "ghost":
            bg, hbg = self._host_bg, pal.elevated
            fg, hfg = pal.muted, pal.ink
            bd, hbd = None, None
        elif v == "custom":
            ov = self._overrides
            bg = ov["bg"] or pal.card_bg
            fg = ov["fg"] or pal.ink
            hbg = ov["hover_bg"] or pal.elevated
            hfg = ov["hover_fg"] or fg
            same_host = _valid_hex(bg) and bg.lower() == self._host_bg.lower()
            is_acc = _valid_hex(bg) and bg.lower() == pal.accent.lower()
            bd = ov["border"] if ov["border"] is not None else (None if (same_host or is_acc) else pal.border_hl)
            hbd = ov["hover_border"] if ov["hover_border"] is not None else (None if is_acc else (pal.brass if bd else None))
        else:
            bg, hbg = pal.card_bg, pal.elevated
            fg, hfg = pal.ink, pal.ink
            bd, hbd = pal.border_hl, pal.brass

        ov = self._overrides
        if v != "custom":
            if ov["fg"] is not None:
                fg = ov["fg"]
            if ov["hover_bg"] is not None:
                hbg = ov["hover_bg"]
            if ov["hover_fg"] is not None:
                hfg = ov["hover_fg"]
            if ov["border"] is not None:
                bd = ov["border"]
            if ov["hover_border"] is not None:
                hbd = ov["hover_border"]

        self._bg, self._hover_bg = bg, hbg
        self._fg, self._hover_fg = fg, hfg
        self._border, self._hover_border = bd, hbd
        self._cur_bg = self._hover_bg if (self._hover and self._enabled) else self._bg
        self._cur_fg = self._hover_fg if (self._hover and self._enabled) else self._fg
        self._cur_border = self._hover_border if (self._hover and self._enabled) else self._border

    def _sync_geometry(self):
        sc = self._sc
        font = self._font_obj()
        tw, lh = _measure_text(self, font, self._text) if self._text else (0, int(round(16 * CS * sc)))
        pad_x = (max(12, int(round(14 * CS * sc))) if self._custom_padx is None
                 else max(int(round(10 * CS * sc)), int(round(self._custom_padx * sc))))
        pad_y = (max(4, int(round(5 * CS * sc))) if self._custom_pady is None
                 else max(3, int(round(self._custom_pady * sc))))
        base_h = ctrl_height(sc) if self._fixed_base_h is None else max(24, int(round(self._fixed_base_h * sc)))
        h = max(base_h, lh + pad_y * 2) if self._text else base_h
        icon_px = max(12, int(round(14 * CS * sc))) if self._icon else 0
        gap = max(5, int(round(6 * CS * sc))) if (self._icon and self._text) else 0
        if self._fixed_base_w is not None:
            w = max(h, int(round(self._fixed_base_w * sc)))
        elif self._icon and not self._text:
            w = max(h, icon_px + max(10, int(round(12 * CS * sc))))
        else:
            w = max(h, icon_px + gap + tw + pad_x * 2)
        self._icon_px, self._gap, self._tw = icon_px, gap, tw
        if w != self._w or h != self._h:
            self._w, self._h = int(w), int(h)
            self._photo_cache.clear()
            _quiet(super().configure, width=self._w, height=self._h)

    def _paint_colors(self):
        if not self._enabled:
            fill = None if self._variant == "ghost" else lerp_color(self._host_bg, self._bg, 0.55)
            fg = lerp_color(self._host_bg, self._fg, 0.45)
            bd = lerp_color(self._host_bg, self._border, 0.45) if self._border else None
            return fill, fg, bd
        fill = self._cur_bg
        if self._pressed and fill:
            fill = lerp_color(fill, "#000000", 0.08 if not _pal().is_dark else 0.12)
        if self._variant == "ghost" and not self._hover and not self._pressed:
            fill = None
        return fill, self._cur_fg, self._cur_border

    def _redraw(self):
        if not _quiet(self.winfo_exists):
            return
        w, h, r = self._w, self._h, ctrl_radius(self._sc)
        fill, fg, bd = self._paint_colors()
        ic_x = None
        if self._icon:
            content_w = self._icon_px + (self._gap + self._tw if self._text else 0)
            ic_x = max(2, int(round((w - content_w) / 2.0)))
        cache_key = (w, h, r, self._host_bg, fill, bd, self._icon, ic_x, self._icon_px, fg if self._icon else None)
        photo = self._photo_cache.get(cache_key)
        if photo is None:
            surf = _render_rrect_rgba(w, h, r, self._host_bg, fill, bd)
            if self._icon and ic_x is not None:
                ic = draw_ctrl_icon(self._icon, self._icon_px, fg)
                iy = max(0, (h - self._icon_px) // 2)
                surf.alpha_composite(ic, (ic_x, iy))
            photo = ImageTk.PhotoImage(surf.convert("RGB"), master=self)
            if len(self._photo_cache) >= 8:
                self._photo_cache.clear()
            self._photo_cache[cache_key] = photo
        self._photo = photo
        if self._bg_item is None:
            self._bg_item = _quiet(self.create_image, 0, 0, anchor="nw", image=photo)
        else:
            _quiet(self.itemconfigure, self._bg_item, image=photo)

        font = self._font_obj()
        if self._text:
            if self._icon and ic_x is not None:
                tx, anchor = ic_x + self._icon_px + self._gap, "w"
            else:
                tx, anchor = w / 2.0, "center"
            ty = h / 2.0
            if self._text_item is None:
                self._text_item = _quiet(self.create_text, tx, ty, text=self._text, fill=fg, font=font, anchor=anchor)
            else:
                _quiet(self.coords, self._text_item, tx, ty)
                _quiet(self.itemconfigure, self._text_item, text=self._text, fill=fg, font=font, anchor=anchor)
            _quiet(self.tag_raise, self._text_item)
        elif self._text_item is not None:
            _quiet(self.itemconfigure, self._text_item, text="")

    def _tint(self, on):
        if not self._enabled:
            return
        self._hover = bool(on)
        self._cur_bg = self._hover_bg if self._hover else self._bg
        self._cur_fg = self._hover_fg if self._hover else self._fg
        self._cur_border = self._hover_border if self._hover else self._border
        self._redraw()

    def _on_leave(self, _e=None):
        self._pressed = False
        self._tint(False)

    def _on_press(self, _e=None):
        if not self._enabled:
            return
        self._pressed = True
        self._redraw()
        self.invoke()

    def _on_release(self, _e=None):
        if self._pressed:
            self._pressed = False
            self._redraw()

    def invoke(self):
        if self._enabled and callable(self._cmd):
            return self._cmd()
        return None

    def set_text(self, txt):
        txt = str(txt or "")
        if txt != self._text:
            self._text = txt
            self._sync_geometry()
            self._redraw()

    def set_icon(self, kind):
        if kind != self._icon:
            self._icon = kind
            self._photo_cache.clear()
            self._sync_geometry()
            self._redraw()

    def set_variant(self, variant):
        if variant != self._variant:
            self._variant = str(variant)
            self._photo_cache.clear()
            self._resolve_colors()
            self._redraw()

    def set_enabled(self, enabled):
        en = bool(enabled)
        if en != self._enabled:
            self._enabled = en
            if not en:
                self._hover = self._pressed = False
            self._cur_bg = self._bg
            self._cur_fg = self._fg
            self._cur_border = self._border
            _quiet(super().configure, cursor=("hand2" if en else ""))
            self._redraw()

    def set_host_bg(self, bg):
        if not bg or not _valid_hex(bg) or bg == self._host_bg:
            return
        self._host_bg = bg
        if self._variant == "ghost":
            self._bg = bg
            if not self._hover:
                self._cur_bg = bg
        self._photo_cache.clear()
        _quiet(super().configure, bg=bg)
        self._redraw()

    def set_state(self, bg=None, fg=None, hover_bg=None, hover_fg=None, border=None, hover_border=None):
        """兼容 FlatButton.set_state：显式覆盖按钮色彩并立即刷新。"""
        if bg is not None:
            self._bg = self._overrides["bg"] = bg
        if fg is not None:
            self._fg = self._overrides["fg"] = fg
        if hover_bg is not None:
            self._hover_bg = self._overrides["hover_bg"] = hover_bg
        if hover_fg is not None:
            self._hover_fg = self._overrides["hover_fg"] = hover_fg
        if border is not None:
            self._border = self._overrides["border"] = border
        if hover_border is not None:
            self._hover_border = self._overrides["hover_border"] = hover_border
        self._cur_bg = self._bg
        self._cur_fg = self._fg
        self._cur_border = self._border
        self._photo_cache.clear()
        self._redraw()

    def rescale(self, sc=None):
        new_sc = current_win_scale() if sc is None else float(sc)
        self._sc = new_sc
        self._photo_cache.clear()
        self._sync_geometry()
        self._redraw()

    def refresh_theme(self, host_bg=None):
        if host_bg is not None and _valid_hex(host_bg):
            self._host_bg = host_bg
            _quiet(super().configure, bg=host_bg)
        self._photo_cache.clear()
        self._resolve_colors()
        self._redraw()

    def configure(self, cnf=None, **kw):
        opts = dict(cnf or {})
        opts.update(kw)
        if not opts:
            return super().configure()
        dirty = False
        if "text" in opts:
            self.set_text(opts.pop("text"))
        if "state" in opts:
            self.set_enabled(str(opts.pop("state")).lower() != "disabled")
        if "command" in opts:
            self._cmd = opts.pop("command")
        if "icon" in opts:
            self.set_icon(opts.pop("icon"))
        if "variant" in opts:
            self.set_variant(opts.pop("variant"))
        if "host_bg" in opts:
            self.set_host_bg(opts.pop("host_bg"))
        if "font" in opts:
            self._custom_font = opts.pop("font")
            self._sync_geometry()
            dirty = True
        if "padx" in opts:
            self._custom_padx = float(opts.pop("padx"))
            self._sync_geometry()
            dirty = True
        if "pady" in opts:
            self._custom_pady = float(opts.pop("pady"))
            self._sync_geometry()
            dirty = True
        for k in ("fg", "foreground"):
            if k in opts:
                v = opts.pop(k)
                self._fg = self._cur_fg = self._overrides["fg"] = v
                dirty = True
        for k in ("bg", "background"):
            if k in opts:
                v = opts.pop(k)
                self._bg = self._cur_bg = self._overrides["bg"] = v
                dirty = True
        for k in list(opts):
            if k in self._SWALLOW_CFG:
                opts.pop(k, None)
        if "width" in opts:
            self._w = max(1, int(opts.pop("width")))
            _quiet(super().configure, width=self._w)
            dirty = True
        if "height" in opts:
            self._h = max(1, int(opts.pop("height")))
            _quiet(super().configure, height=self._h)
            dirty = True
        if opts:
            super().configure(**opts)
        if dirty:
            self._photo_cache.clear()
            self._redraw()
        return None

    config = configure

    def cget(self, key):
        k = str(key)
        if k == "text":
            return self._text
        if k == "state":
            return "normal" if self._enabled else "disabled"
        if k in ("fg", "foreground"):
            return self._cur_fg
        if k in ("bg", "background"):
            return self._cur_bg
        if k == "host_bg":
            return self._host_bg
        if k == "command":
            return self._cmd
        if k == "icon":
            return self._icon
        if k == "variant":
            return self._variant
        return super().cget(k)

    def __getitem__(self, key):
        return self.cget(key)

    def __setitem__(self, key, val):
        self.configure(**{key: val})

    def destroy(self):
        _unregister_scaled(self)
        self._photo = None
        self._photo_cache.clear()
        super().destroy()


class SegmentedControl(tk.Canvas):
    """Raycast / macOS 同款 8px 圆角分段胶囊，与 RoundedButton 精确同高 32px。"""

    DUR = 0.16

    def __init__(self, parent, options, value=None, on_change=None, bg=None, font_size=13, **kw):
        pal = _pal()
        explicit_host = kw.pop("host_bg", None)
        cmd_alias = kw.pop("command", None)
        self._host_bg = (explicit_host if (explicit_host and _valid_hex(explicit_host))
                         else (bg if (bg and _valid_hex(bg)) else _parent_bg(parent, pal.win_bg)))
        self._on_change = on_change if on_change is not None else cmd_alias
        self._font_size = float(font_size)
        self._sc = current_win_scale()
        self._enabled = True
        self._options = [(k, str(lbl)) for k, lbl in (options or ())]
        keys = [k for k, _ in self._options]
        self._value = value if value in keys else (keys[0] if keys else None)
        self._hover_idx = -1
        self._seg_boxes = []
        self._thumb_box = None
        self._anim_key = ("segctrl", id(self))
        self._photo = None
        self._bg_item = None
        self._text_items = []
        self._w = self._h = 1

        super().__init__(
            parent, width=1, height=1, bg=self._host_bg,
            highlightthickness=0, bd=0, cursor="hand2", **kw,
        )
        self._layout()
        self._snap_thumb()
        self._redraw()

        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        _register_scaled(self)

    def _palette_tokens(self):
        pal = _pal()
        if pal.is_dark:
            return {
                "track": "#1B1B1E", "track_bd": "#2B2B2F",
                "thumb": "#2C2C30", "thumb_bd": "#434349",
                "active_fg": pal.ink, "muted_fg": pal.muted, "hover_fg": pal.ink,
            }
        return {
            "track": "#ECE7DD", "track_bd": "#DED8CC",
            "thumb": "#FFFFFF", "thumb_bd": "#DDD7CB",
            "active_fg": pal.ink, "muted_fg": pal.muted, "hover_fg": pal.ink,
        }

    def _font_obj(self):
        return dyn_font(self._font_size, root=self.winfo_toplevel())

    def _sel_index(self):
        for i, (k, _lbl) in enumerate(self._options):
            if k == self._value:
                return i
        return 0 if self._options else -1

    def _layout(self):
        sc = self._sc
        font = self._font_obj()
        h = ctrl_height(sc)
        inset = max(2, int(round(3 * CS * sc)))
        pad_x = max(8, int(round((10 if len(self._options) >= 5 else 14) * CS * sc)))
        min_seg = max(36, int(round(44 * CS * sc)))
        raw_ws = []
        max_lh = 0
        for _k, lbl in self._options:
            tw, lh = _measure_text(self, font, lbl)
            max_lh = max(max_lh, lh)
            raw_ws.append(max(min_seg, tw + pad_x * 2))
        h = max(h, max_lh + inset * 2 + max(4, int(round(6 * CS * sc))))
        if raw_ws and min(raw_ws) > 0 and max(raw_ws) <= min(raw_ws) * 1.45:
            eq = max(raw_ws)
            seg_ws = [eq] * len(raw_ws)
        else:
            seg_ws = raw_ws
        boxes = []
        x = inset
        for sw in seg_ws:
            boxes.append((float(x), float(x + sw)))
            x += sw
        w = max(h, x + inset) if boxes else max(h * 2, int(round(80 * CS * sc)))
        self._inset = inset
        self._seg_boxes = boxes
        if w != self._w or h != self._h:
            self._w, self._h = int(w), int(h)
            _quiet(super().configure, width=self._w, height=self._h)

    def _snap_thumb(self):
        idx = self._sel_index()
        self._thumb_box = self._seg_boxes[idx] if 0 <= idx < len(self._seg_boxes) else None

    def _render_surface(self):
        w, h, sc = self._w, self._h, self._sc
        ss = 4
        W, H = w * ss, h * ss
        tok = self._palette_tokens()
        r_out = min(int(round(ctrl_radius(sc) * ss)), W // 2, H // 2)
        img = Image.new("RGBA", (W, H), _rgba(self._host_bg))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle(
            [0, 0, W - 1, H - 1], radius=r_out,
            fill=_rgba(tok["track"]), outline=_rgba(tok["track_bd"]), width=ss,
        )
        if self._thumb_box is not None:
            tx0, tx1 = self._thumb_box
            ins = self._inset * ss
            r_in = min(int(round(max(4, 6 * CS * sc) * ss)), int((H - 2 * ins) // 2))
            box = [int(round(tx0 * ss)), ins, int(round(tx1 * ss)) - 1, H - ins - 1]
            if box[2] > box[0] + 4 and box[3] > box[1] + 4:
                d.rounded_rectangle(
                    box, radius=r_in,
                    fill=_rgba(tok["thumb"]), outline=_rgba(tok["thumb_bd"]), width=ss,
                )
        return img.resize((w, h), Image.LANCZOS).convert("RGB")

    def _redraw(self):
        if not _quiet(self.winfo_exists):
            return
        rgb = self._render_surface()
        if self._photo is not None and self._photo.width() == self._w and self._photo.height() == self._h:
            _quiet(self._photo.paste, rgb)
        else:
            self._photo = ImageTk.PhotoImage(rgb, master=self)
            if self._bg_item is None:
                self._bg_item = _quiet(self.create_image, 0, 0, anchor="nw", image=self._photo)
            else:
                _quiet(self.itemconfigure, self._bg_item, image=self._photo)

        tok = self._palette_tokens()
        font = self._font_obj()
        sel = self._sel_index()
        cy = self._h / 2.0
        while len(self._text_items) > len(self._options):
            tid = self._text_items.pop()
            _quiet(self.delete, tid)
        for i, (_k, lbl) in enumerate(self._options):
            x0, x1 = self._seg_boxes[i]
            cx = (x0 + x1) / 2.0
            if not self._enabled:
                fg = lerp_color(self._host_bg, tok["muted_fg"], 0.45)
            elif i == sel:
                fg = tok["active_fg"]
            elif i == self._hover_idx:
                fg = tok["hover_fg"]
            else:
                fg = tok["muted_fg"]
            if i < len(self._text_items):
                _quiet(self.coords, self._text_items[i], cx, cy)
                _quiet(self.itemconfigure, self._text_items[i], text=lbl, fill=fg, font=font)
            else:
                tid = _quiet(self.create_text, cx, cy, text=lbl, fill=fg, font=font, anchor="center")
                self._text_items.append(tid)
            _quiet(self.tag_raise, self._text_items[i])

    def _hit_index(self, x):
        for i, (x0, x1) in enumerate(self._seg_boxes):
            if x0 <= x <= x1:
                return i
        return -1

    def _on_motion(self, e):
        if not self._enabled:
            return
        idx = self._hit_index(e.x)
        if idx != self._hover_idx:
            self._hover_idx = idx
            self._redraw()

    def _on_leave(self, _e=None):
        if self._hover_idx != -1:
            self._hover_idx = -1
            self._redraw()

    def _animate_to(self, target_box):
        if target_box is None:
            self._thumb_box = None
            self._redraw()
            return
        src = self._thumb_box
        if src is None or _wp_util.ANIM is None:
            self._thumb_box = target_box
            self._redraw()
            return
        a0, b0 = src
        a1, b1 = target_box
        if abs(a0 - a1) < 0.5 and abs(b0 - b1) < 0.5:
            self._thumb_box = target_box
            self._redraw()
            return

        def _step(e):
            self._thumb_box = (_lerp(a0, a1, e), _lerp(b0, b1, e))
            self._redraw()

        _wp_util.ANIM.to(self._anim_key, self.DUR, _step, ease="out_cubic")

    def _on_click(self, e):
        if not self._enabled:
            return
        idx = self._hit_index(e.x)
        if idx < 0 or idx >= len(self._options):
            return
        key = self._options[idx][0]
        if key != self._value:
            self._value = key
            self._animate_to(self._seg_boxes[idx])
            _call_cb(self._on_change, key)

    def get_value(self):
        return self._value

    get = get_value

    def set_value(self, key, notify=False):
        keys = [k for k, _ in self._options]
        if key not in keys:
            return
        changed = (key != self._value)
        self._value = key
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._anim_key)
        self._snap_thumb()
        self._redraw()
        if notify and changed:
            _call_cb(self._on_change, key)

    def set_options(self, options, value=None):
        self._options = [(k, str(lbl)) for k, lbl in (options or ())]
        keys = [k for k, _ in self._options]
        if value is not None and value in keys:
            self._value = value
        elif self._value not in keys:
            self._value = keys[0] if keys else None
        self._hover_idx = -1
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._anim_key)
        self._layout()
        self._snap_thumb()
        self._redraw()

    def set_enabled(self, enabled):
        self._enabled = bool(enabled)
        if not self._enabled:
            self._hover_idx = -1
        _quiet(super().configure, cursor=("hand2" if self._enabled else ""))
        self._redraw()

    def set_host_bg(self, bg):
        if not bg or not _valid_hex(bg) or bg == self._host_bg:
            return
        self._host_bg = bg
        _quiet(super().configure, bg=bg)
        self._redraw()

    def rescale(self, sc=None):
        self._sc = current_win_scale() if sc is None else float(sc)
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._anim_key)
        self._layout()
        self._snap_thumb()
        self._redraw()

    def refresh_theme(self, host_bg=None):
        if host_bg is not None and _valid_hex(host_bg):
            self._host_bg = host_bg
            _quiet(super().configure, bg=host_bg)
        self._redraw()

    def destroy(self):
        _unregister_scaled(self)
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._anim_key)
        self._photo = None
        super().destroy()


class MiniStepper(tk.Frame):
    """Apple / Linear 极简数字步进器（8px 圆角 32px 高，1.5px −/+ 按钮 + 居中编辑 + 滚轮微调）。"""

    def __init__(self, parent, variable=None, from_=0, to=60, step=1, on_commit=None, bg=None, **kw):
        pal = _pal()
        explicit_host = kw.pop("host_bg", None)
        var_alias = kw.pop("textvariable", None)
        step_alias = kw.pop("increment", None)
        cmd_alias = kw.pop("command", None)
        self._font_size = float(kw.pop("font_size", 13))
        self._base_w = float(kw.pop("width", 98))

        self._host_bg = (explicit_host if (explicit_host and _valid_hex(explicit_host))
                         else (bg if (bg and _valid_hex(bg)) else _parent_bg(parent, pal.win_bg)))
        self._from = int(from_)
        self._to = int(to)
        if self._to < self._from:
            self._from, self._to = self._to, self._from
        self._step = max(1, int(step_alias if step_alias is not None else step))
        self._on_commit = on_commit if on_commit is not None else cmd_alias
        self._ext_var = variable if variable is not None else var_alias
        self._trace_id = None
        self._syncing = False
        self._enabled = True
        self._focused = False
        self._hover_zone = None  # "minus" | "plus" | None
        self._sc = current_win_scale()
        self._photo = None
        self._bg_item = None
        self._w = self._h = self._btn_w = 1

        super().__init__(parent, bg=self._host_bg, highlightthickness=0, bd=0, **kw)
        self.pack_propagate(False)

        init_val = self._read_ext_var()
        self._last_valid = self._clamp(self._from if init_val is None else init_val)
        self._entry_var = tk.StringVar(master=self, value=str(self._last_valid))

        self._cv = tk.Canvas(self, width=1, height=1, bg=self._host_bg, highlightthickness=0, bd=0)
        self._cv.pack(fill="both", expand=True)

        self.entry = tk.Entry(
            self, textvariable=self._entry_var,
            font=self._font_obj(),
            bg=pal.card_bg, fg=pal.ink, insertbackground=pal.ink,
            disabledbackground=pal.card_bg, disabledforeground=pal.faint,
            selectbackground=pal.brass, selectforeground=pal.accent_text,
            bd=0, highlightthickness=0, relief="flat", justify="center",
        )

        self._sync_ext_var(self._last_valid)
        if self._ext_var is not None and hasattr(self._ext_var, "trace_add"):
            try:
                self._trace_id = self._ext_var.trace_add("write", self._on_ext_var_write)
            except Exception:
                self._trace_id = None

        self._sync_geometry()
        self._redraw()

        self._cv.bind("<Motion>", self._on_motion)
        self._cv.bind("<Leave>", self._on_leave)
        self._cv.bind("<Button-1>", self._on_click)
        self._cv.bind("<MouseWheel>", self._on_wheel)
        self.entry.bind("<FocusIn>", self._on_focus_in)
        self.entry.bind("<FocusOut>", self._on_focus_out)
        self.entry.bind("<Return>", self._on_return)
        self.entry.bind("<Escape>", self._on_escape)
        self.entry.bind("<Up>", lambda _e: self._step_by(self._step))
        self.entry.bind("<Down>", lambda _e: self._step_by(-self._step))
        self.entry.bind("<MouseWheel>", self._on_wheel)
        _register_scaled(self)

    def _font_obj(self):
        return dyn_font(self._font_size, root=self.winfo_toplevel())

    def _clamp(self, v):
        return max(self._from, min(self._to, int(v)))

    def _read_ext_var(self):
        if self._ext_var is None:
            return None
        try:
            raw = self._ext_var.get()
            return int(str(raw).strip())
        except (tk.TclError, ValueError, TypeError):
            return None

    def _sync_ext_var(self, val):
        if self._ext_var is None:
            return
        self._syncing = True
        try:
            if isinstance(self._ext_var, tk.IntVar):
                self._ext_var.set(int(val))
            else:
                self._ext_var.set(str(int(val)))
        except tk.TclError:
            pass
        finally:
            self._syncing = False

    def _on_ext_var_write(self, *_args):
        if self._syncing:
            return
        val = self._read_ext_var()
        if val is None:
            return
        clamped = self._clamp(val)
        self._last_valid = clamped
        self._entry_var.set(str(clamped))
        self._redraw()

    def _sync_geometry(self):
        sc = self._sc
        h = ctrl_height(sc)
        w = max(84, int(round(self._base_w * CS * sc)))
        btn_w = max(24, int(round(27 * CS * sc)))
        self._w, self._h, self._btn_w = w, h, btn_w
        _quiet(super().configure, width=w, height=h)
        _quiet(self._cv.configure, width=w, height=h)
        pad_y = max(3, int(round(4 * CS * sc)))
        ew = max(20, w - btn_w * 2 - 2)
        eh = max(16, h - pad_y * 2)
        self.entry.place(x=btn_w + 1, y=pad_y, width=ew, height=eh)

    def _render_shell(self):
        pal, sc = _pal(), self._sc
        w, h, btn_w, ss = self._w, self._h, self._btn_w, 4
        W, H = w * ss, h * ss
        R = min(int(round(ctrl_radius(sc) * ss)), W // 2, H // 2)
        fill = pal.card_bg if self._enabled else lerp_color(self._host_bg, pal.card_bg, 0.65)
        border = (pal.brass if (self._focused and self._enabled)
                  else (pal.border_hl if self._enabled else pal.hairline))
        img = Image.new("RGBA", (W, H), _rgba(self._host_bg))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=R, fill=_rgba(fill))

        # 悬停高亮区（裁切至圆角蒙版内，避免溢出圆角）
        if self._enabled and self._hover_zone in ("minus", "plus"):
            can_step = (self._last_valid > self._from) if self._hover_zone == "minus" else (self._last_valid < self._to)
            if can_step:
                hl = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                hx0, hx1 = (0, btn_w * ss) if self._hover_zone == "minus" else ((w - btn_w) * ss, W)
                ImageDraw.Draw(hl, "RGBA").rectangle([hx0, 0, hx1, H], fill=_rgba(pal.elevated))
                mask = Image.new("L", (W, H), 0)
                ImageDraw.Draw(mask).rounded_rectangle([ss, ss, W - ss - 1, H - ss - 1], radius=max(1, R - ss), fill=255)
                img.paste(hl, (0, 0), mask)

        # 内部微弱竖向分隔线 + 外描边
        div_y = max(ss * 4, int(round(7 * CS * sc * ss)))
        div_col = _rgba(pal.hairline)
        for dx in (btn_w * ss, (w - btn_w) * ss):
            d.line([(dx, div_y), (dx, H - div_y)], fill=div_col, width=ss)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=R, outline=_rgba(border), width=ss)

        surf = img.resize((w, h), Image.LANCZOS)
        ic_px = max(10, int(round(12 * CS * sc)))
        for zone, kind, cx in (("minus", "minus", btn_w // 2), ("plus", "plus", w - btn_w // 2)):
            active = self._enabled and (self._last_valid > self._from if zone == "minus" else self._last_valid < self._to)
            ic_col = (pal.ink if (active and self._hover_zone == zone)
                      else (pal.muted if active else pal.faint))
            ic = draw_ctrl_icon(kind, ic_px, ic_col)
            surf.alpha_composite(ic, (max(0, cx - ic_px // 2), max(0, (h - ic_px) // 2)))
        return surf.convert("RGB")

    def _redraw(self):
        if not _quiet(self.winfo_exists):
            return
        pal = _pal()
        rgb = self._render_shell()
        if self._photo is not None and self._photo.width() == self._w and self._photo.height() == self._h:
            _quiet(self._photo.paste, rgb)
        else:
            self._photo = ImageTk.PhotoImage(rgb, master=self._cv)
            if self._bg_item is None:
                self._bg_item = _quiet(self._cv.create_image, 0, 0, anchor="nw", image=self._photo)
            else:
                _quiet(self._cv.itemconfigure, self._bg_item, image=self._photo)
        ebg = pal.card_bg if self._enabled else lerp_color(self._host_bg, pal.card_bg, 0.65)
        _quiet(self.entry.configure, bg=ebg, fg=(pal.ink if self._enabled else pal.faint),
               insertbackground=pal.ink, disabledbackground=ebg, disabledforeground=pal.faint,
               font=self._font_obj())

    def _zone_at(self, x):
        if x < self._btn_w:
            return "minus"
        if x >= self._w - self._btn_w:
            return "plus"
        return None

    def _on_motion(self, e):
        if not self._enabled:
            return
        z = self._zone_at(e.x)
        if z != self._hover_zone:
            self._hover_zone = z
            _quiet(self._cv.configure, cursor=("hand2" if z else "xterm"))
            self._redraw()

    def _on_leave(self, _e=None):
        if self._hover_zone is not None:
            self._hover_zone = None
            _quiet(self._cv.configure, cursor="")
            self._redraw()

    def _on_click(self, e):
        if not self._enabled:
            return
        z = self._zone_at(e.x)
        if z == "minus":
            self._step_by(-self._step)
        elif z == "plus":
            self._step_by(self._step)
        else:
            _quiet(self.entry.focus_set)

    def _on_focus_in(self, _e=None):
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _e=None):
        self._focused = False
        self._commit_from_entry()
        self._redraw()

    def _on_return(self, _e=None):
        self._commit_from_entry()
        return "break"

    def _on_escape(self, _e=None):
        self._entry_var.set(str(self._last_valid))
        return "break"

    def _on_wheel(self, e):
        if not self._enabled:
            return "break"
        delta = getattr(e, "delta", 0)
        if delta:
            self._step_by(self._step if delta > 0 else -self._step)
        return "break"

    def _step_by(self, delta):
        if not self._enabled:
            return "break"
        self._commit_from_entry(notify=False)
        nxt = self._clamp(self._last_valid + int(delta))
        changed = (nxt != self._last_valid)
        self._last_valid = nxt
        self._entry_var.set(str(nxt))
        self._sync_ext_var(nxt)
        self._redraw()
        if changed:
            _call_cb(self._on_commit, nxt)
        return "break"

    def _commit_from_entry(self, notify=True):
        raw = str(self._entry_var.get() or "").strip()
        try:
            parsed = int(raw)
        except ValueError:
            self._entry_var.set(str(self._last_valid))
            self._sync_ext_var(self._last_valid)
            return self._last_valid
        clamped = self._clamp(parsed)
        changed = (clamped != self._last_valid)
        self._last_valid = clamped
        self._entry_var.set(str(clamped))
        self._sync_ext_var(clamped)
        self._redraw()
        if notify and changed:
            _call_cb(self._on_commit, clamped)
        return clamped

    def get(self):
        """返回当前合法整数值（若输入框中暂存合法整数则返回钳位后整数，否则返回最后合法值）。"""
        raw = str(self._entry_var.get() or "").strip()
        try:
            return self._clamp(int(raw))
        except ValueError:
            return self._last_valid

    def set(self, v):
        try:
            clamped = self._clamp(int(str(v).strip()))
        except (ValueError, TypeError):
            clamped = self._last_valid
        self._last_valid = clamped
        self._entry_var.set(str(clamped))
        self._sync_ext_var(clamped)
        self._redraw()

    def set_state(self, enabled):
        en = (str(enabled).lower() != "disabled") if isinstance(enabled, str) else bool(enabled)
        self._enabled = en
        if not en:
            self._hover_zone = None
            self._focused = False
        _quiet(self.entry.configure, state=("normal" if en else "disabled"))
        _quiet(self._cv.configure, cursor="")
        self._redraw()

    set_enabled = set_state

    def set_host_bg(self, bg):
        if not bg or not _valid_hex(bg) or bg == self._host_bg:
            return
        self._host_bg = bg
        _quiet(super().configure, bg=bg)
        _quiet(self._cv.configure, bg=bg)
        self._redraw()

    def rescale(self, sc=None):
        self._sc = current_win_scale() if sc is None else float(sc)
        self._sync_geometry()
        self._redraw()

    def refresh_theme(self, host_bg=None):
        if host_bg is not None and _valid_hex(host_bg):
            self._host_bg = host_bg
            _quiet(super().configure, bg=host_bg)
            _quiet(self._cv.configure, bg=host_bg)
        self._redraw()

    def destroy(self):
        _unregister_scaled(self)
        if self._ext_var is not None and self._trace_id is not None:
            try:
                self._ext_var.trace_remove("write", self._trace_id)
            except Exception:
                pass
            self._trace_id = None
        self._photo = None
        super().destroy()


class CompactSwitch(tk.Canvas):
    """精致紧凑胶囊开关（36×20 黄金比例，4× 超采样抗锯齿，兼容 ToggleSwitch / TactileSwitch）。"""

    BASE_W = 36.0
    BASE_H = 20.0
    DUR = 0.16

    def __init__(
        self, parent, value=False, command=None, bg=None,
        var=None, on_change=None, w=None, h=None, host_bg=None, **kw
    ):
        pal = _pal()
        self._host_bg = (host_bg if (host_bg and _valid_hex(host_bg))
                         else (bg if (bg and _valid_hex(bg)) else _parent_bg(parent, pal.card_bg)))
        self._sc = current_win_scale()
        self._base_w = self.BASE_W if w is None else max(24.0, float(w) / max(1.0, CS * self._sc))
        self._base_h = self.BASE_H if h is None else max(14.0, float(h) / max(1.0, CS * self._sc))
        self._sw, self._sh = self._calc_size(self._sc)

        self._var = var
        self._trace_id = None
        self._syncing_var = False
        self._command = command
        self._on_change = on_change
        self._enabled = True

        init_on = bool(value)
        if self._var is not None:
            try:
                init_on = bool(self._var.get())
            except (tk.TclError, ValueError, TypeError):
                init_on = bool(value)
        self._on = init_on
        self._p = 1.0 if self._on else 0.0
        self._anim_key = ("cswitch", id(self))

        super().__init__(
            parent, width=self._sw, height=self._sh, bg=self._host_bg,
            highlightthickness=0, bd=0, cursor="hand2", **kw,
        )
        self._photo = ImageTk.PhotoImage(self._render_frame(self._p), master=self)
        self._img_item = self.create_image(0, 0, anchor="nw", image=self._photo)

        if self._var is not None and hasattr(self._var, "trace_add"):
            try:
                self._trace_id = self._var.trace_add("write", self._on_var_write)
            except Exception:
                self._trace_id = None

        self.bind("<Button-1>", self.toggle)
        _register_scaled(self)

    def _calc_size(self, sc):
        sw = max(32, int(round(self._base_w * CS * sc)))
        sh = max(18, int(round(self._base_h * CS * sc)))
        sh += sh % 2
        return sw, sh

    def _render_frame(self, p):
        pal, ss = _pal(), 4
        W, H = self._sw * ss, self._sh * ss
        p = max(0.0, min(1.0, float(p)))
        track_col = lerp_color(pal.switch_off, pal.switch_on, p)
        knob_col = lerp_color(pal.knob_off, pal.knob, p)
        if not self._enabled:
            track_col = lerp_color(self._host_bg, track_col, 0.5)
            knob_col = lerp_color(self._host_bg, knob_col, 0.5)

        img = Image.new("RGBA", (W, H), _rgba(self._host_bg))
        d = ImageDraw.Draw(img, "RGBA")
        pad = ss
        rad = (H - 2 * pad) // 2
        off_rim = lerp_color(pal.border_hl, track_col, p)
        d.rounded_rectangle(
            [pad, pad, W - pad - 1, H - pad - 1],
            radius=rad, fill=_rgba(track_col), outline=_rgba(off_rim), width=ss,
        )

        margin = max(2 * ss, int(round(H * 0.14)))
        dia = H - margin * 2
        x0 = margin + p * (W - margin * 2 - dia)
        y0 = margin
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh, "RGBA").ellipse([x0, y0 + ss, x0 + dia, y0 + dia + ss], fill=(0, 0, 0, 44))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(ss * 0.85)))

        kd = ImageDraw.Draw(img, "RGBA")
        kd.ellipse([x0, y0, x0 + dia, y0 + dia], fill=_rgba(knob_col))
        # 极克制顶部柔高光，增强滑球立体质感
        spec_a = int(round(_lerp(24, 52, p))) if self._enabled else 16
        kd.ellipse([x0 + dia * 0.18, y0 + dia * 0.08, x0 + dia * 0.82, y0 + dia * 0.44],
                   fill=(255, 255, 255, spec_a))
        return img.resize((self._sw, self._sh), Image.LANCZOS).convert("RGB")

    def _blit(self, p):
        self._p = p
        if not _quiet(self.winfo_exists):
            return
        rgb = self._render_frame(p)
        if self._photo is not None and self._photo.width() == self._sw and self._photo.height() == self._sh:
            _quiet(self._photo.paste, rgb)
        else:
            self._photo = ImageTk.PhotoImage(rgb, master=self)
            _quiet(self.itemconfigure, self._img_item, image=self._photo)

    def _paint(self, target, force=False):
        p0 = self._p
        if not force and abs(p0 - target) < 0.001:
            return
        if force or _wp_util.ANIM is None:
            self._blit(target)
        else:
            _wp_util.ANIM.to(self._anim_key, self.DUR,
                             lambda e: self._blit(_lerp(p0, target, e)), ease="out_cubic")

    def _sync_var(self, val):
        if self._var is None:
            return
        self._syncing_var = True
        try:
            self._var.set(bool(val))
        except tk.TclError:
            pass
        finally:
            self._syncing_var = False

    def _on_var_write(self, *_args):
        if self._syncing_var:
            return
        try:
            v = bool(self._var.get())
        except (tk.TclError, ValueError, TypeError):
            return
        if v != self._on:
            self._on = v
            self._paint(1.0 if v else 0.0)

    def toggle(self, _e=None):
        if not self._enabled:
            return
        self._on = not self._on
        self._sync_var(self._on)
        self._paint(1.0 if self._on else 0.0)
        if self._command is not None:
            _call_cb(self._command, self._on)
        if self._on_change is not None and self._on_change is not self._command:
            _call_cb(self._on_change, self._on)

    def get(self):
        return self._on

    def set(self, val):
        v = bool(val)
        self._sync_var(v)
        if v != self._on:
            self._on = v
            self._paint(1.0 if v else 0.0)

    def set_enabled(self, enabled):
        en = (str(enabled).lower() != "disabled") if isinstance(enabled, str) else bool(enabled)
        if en != self._enabled:
            self._enabled = en
            _quiet(super().configure, cursor=("hand2" if en else ""))
            self._blit(self._p)

    set_state = set_enabled

    def set_host_bg(self, bg):
        if not bg or not _valid_hex(bg) or bg == self._host_bg:
            return
        self._host_bg = bg
        _quiet(super().configure, bg=bg)
        self._blit(self._p)

    def rescale(self, sc=None):
        self._sc = current_win_scale() if sc is None else float(sc)
        sw, sh = self._calc_size(self._sc)
        if sw != self._sw or sh != self._sh:
            self._sw, self._sh = sw, sh
            _quiet(super().configure, width=sw, height=sh)
            self._photo = None
        self._blit(self._p)

    def refresh_theme(self, host_bg=None):
        if host_bg is not None and _valid_hex(host_bg):
            self._host_bg = host_bg
            _quiet(super().configure, bg=host_bg)
        self._blit(self._p)

    def destroy(self):
        _unregister_scaled(self)
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._anim_key)
        if self._var is not None and self._trace_id is not None:
            try:
                self._var.trace_remove("write", self._trace_id)
            except Exception:
                pass
            self._trace_id = None
        self._photo = None
        super().destroy()


ToggleSwitch = CompactSwitch
