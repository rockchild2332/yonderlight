# -*- coding: utf-8 -*-
"""高定统一控件家族：Linear / Raycast 级 8px 圆角、32px 同高、PIL 4× 超采样抗锯齿控件库。"""
import inspect
from collections import OrderedDict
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

_ICON_CACHE = OrderedDict()
_SCALED_CONTROLS = weakref.WeakSet()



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
    """根据签名选择调用形式；业务异常直接传播，绝不重试已执行的回调。"""
    if not callable(cb):
        return None
    if not args:
        return cb()
    try:
        sig = inspect.signature(cb)
    except (TypeError, ValueError):
        return cb(*args)
    try:
        sig.bind(*args)
    except TypeError:
        sig.bind()
        return cb()
    return cb(*args)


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
        _ICON_CACHE.move_to_end(key)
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
    _ICON_CACHE[key] = out
    if len(_ICON_CACHE) > 256:
        _ICON_CACHE.popitem(last=False)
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


