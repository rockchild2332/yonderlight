# -*- coding: utf-8 -*-
"""高定自绘控件：物理拨动开关、黄铜刻度滑轨、细线微图标、无框微点与真透明浮现 Toast。"""
import ctypes
import ctypes.wintypes
import os
import time
import tkinter as tk
import tkinter.font as tkfont
from PIL import Image, ImageDraw, ImageFilter, ImageTk

from wp_const import CS
from wp_render import draw_minimal_icon
import wp_theme as _wp_theme
from wp_theme import _hex2rgb, _lerp, color_ramp, lerp_color
from wp_util import _toplevel_hwnd, current_win_scale, dyn_font
import wp_util as _wp_util


def _pal():
    return _wp_theme.current_palette()


def _quiet(fn, *args, **kwargs):
    """安全调用 Tk 控件方法，忽略已销毁引发的 TclError。"""
    try:
        return fn(*args, **kwargs)
    except tk.TclError:
        return None


class TactileSwitch(tk.Canvas):
    """物理感真圆头拨动开关：PIL 4x 超采样满圆角胶囊 + 带微投影纯圆滑块。"""

    DUR = 0.18

    def __init__(self, master, value=False, command=None, bg=None, w=None, h=None):
        pal = _pal()
        self._bg = pal.card_bg if bg is None else bg
        self._sw = max(34, int(round(36 * CS))) if w is None else int(w)
        self._sh = max(18, int(round(20 * CS))) if h is None else int(h)
        super().__init__(master, width=self._sw, height=self._sh, bg=self._bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._on, self._command = bool(value), command
        self._p = 1.0 if self._on else 0.0
        self._key = ("tswitch", id(self))
        self._photo = ImageTk.PhotoImage(self._render_frame(self._p))
        self._img_item = self.create_image(0, 0, anchor="nw", image=self._photo)
        self.bind("<Button-1>", self.toggle)

    def _render_frame(self, p):
        pal, ss = _pal(), 4
        W, H = self._sw * ss, self._sh * ss
        p = max(0.0, min(1.0, float(p)))
        track_col = lerp_color(pal.switch_off, pal.switch_on, p)
        knob_col = lerp_color(pal.knob_off, pal.knob, p)
        img = Image.new("RGBA", (W, H), _hex2rgb(self._bg) + (255,))
        d = ImageDraw.Draw(img, "RGBA")
        pad = ss
        d.rounded_rectangle([pad, pad, W - pad - 1, H - pad - 1],
                            radius=(H - 2 * pad) // 2, fill=_hex2rgb(track_col) + (255,))
        margin = max(2 * ss, int(round(H * 0.14)))
        dia = H - margin * 2
        x0, y0 = margin + p * (W - margin * 2 - dia), margin
        sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        ImageDraw.Draw(sh, "RGBA").ellipse([x0, y0 + ss, x0 + dia, y0 + dia + ss], fill=(0, 0, 0, 48))
        img = Image.alpha_composite(img, sh.filter(ImageFilter.GaussianBlur(ss * 0.9)))
        ImageDraw.Draw(img, "RGBA").ellipse([x0, y0, x0 + dia, y0 + dia], fill=_hex2rgb(knob_col) + (255,))
        return img.resize((self._sw, self._sh), Image.LANCZOS).convert("RGB")

    def _blit(self, p):
        self._p = p
        _quiet(self._photo.paste, self._render_frame(p))

    def _paint(self, target, force=False):
        p0 = self._p
        if not force and abs(p0 - target) < 0.001:
            return
        if force or _wp_util.ANIM is None:
            self._blit(target)
        else:
            _wp_util.ANIM.to(self._key, self.DUR, lambda e: self._blit(_lerp(p0, target, e)), ease="out_cubic")

    def toggle(self, _e=None):
        self._on = not self._on
        self._paint(1.0 if self._on else 0.0)
        if self._command:
            self._command()

    def get(self):
        return self._on

    def set(self, v):
        v = bool(v)
        if v != self._on:
            self._on = v
            self._paint(1.0 if v else 0.0)

    def destroy(self):
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._key)
        self._photo = None
        super().destroy()


SwitchPill = TactileSwitch


class BrassScaleSlider(tk.Canvas):
    """B&O 标志性 1px 极细水平黄铜刻度滑轨，支持点击与拖动吸附。"""

    DEFAULT_STEPS = [
        (10, "10m"), (15, "15m"), (30, "30m"), (45, "45m"),
        (60, "1h"), (120, "2h"), (240, "4h"), (720, "12h"),
    ]

    def __init__(self, master, steps=None, value=30, on_change=None,
                 bg=None, width=None, height=None):
        pal = _pal()
        self._bg = pal.card_bg if bg is None else bg
        self._steps = list(steps or self.DEFAULT_STEPS)
        self._on_change = on_change
        self._cw = int(width or (260 * CS))
        # height 明确表示未乘窗口缩放倍率 sc 的逻辑基准高，避免调用方乘 sc 造成 sc² 双重放大
        self._base_ch = max(24, int(round(44 * CS if height is None else height)))
        sc0 = current_win_scale()
        self._ch = max(24, int(round(self._base_ch * sc0)))
        super().__init__(master, width=self._cw, height=self._ch, bg=self._bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._pad_x = max(16, int(round(20 * CS * sc0)))
        self._track_y = max(14, int(self._ch * 0.36))
        try:
            self._minutes = max(1, int(value))
        except Exception:
            self._minutes = self._steps[0][0]
        self._dragging = False
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def rescale(self, scale=None):
        """按窗口缩放倍率统一重算逻辑高度并重绘。"""
        sc = current_win_scale() if scale is None else float(scale)
        target_h = max(24, int(round(self._base_ch * sc)))
        if target_h != self._ch:
            self._ch = target_h
            _quiet(self.configure, height=self._ch)
        self._redraw()

    def _eff_width(self):
        w = _quiet(self.winfo_width) or 0
        return max(80, w if w > 10 else self._cw)

    def _pos_frac_for_minutes(self, m):
        if not self._steps or m <= self._steps[0][0]:
            return 0.0
        if m >= self._steps[-1][0]:
            return float(len(self._steps) - 1)
        for i, (val, _lbl) in enumerate(self._steps):
            if m == val:
                return float(i)
            if i + 1 < len(self._steps) and val < m < self._steps[i + 1][0]:
                return i + (m - val) / float(self._steps[i + 1][0] - val)
        return float(len(self._steps) - 1)

    def _index_for_minutes(self, m):
        for i, (val, _lbl) in enumerate(self._steps):
            if val == m:
                return i
        return min(range(len(self._steps)), key=lambda i: abs(self._steps[i][0] - m))

    def _x_for_index(self, idx):
        w = self._eff_width()
        return self._pad_x + max(1, w - self._pad_x * 2) * (idx / max(1, len(self._steps) - 1))

    def _index_from_x(self, x):
        w = self._eff_width()
        frac = max(0.0, min(1.0, (x - self._pad_x) / max(1, w - self._pad_x * 2)))
        return int(round(frac * max(1, len(self._steps) - 1)))

    def _redraw(self):
        try:
            if not self.winfo_exists():
                return
            pal, sc = _pal(), current_win_scale()
            target_h = max(24, int(round(self._base_ch * sc)))
            if target_h != self._ch:
                self._ch = target_h
                self.configure(height=self._ch)
            self._pad_x = max(16, int(round(20 * CS * sc)))
            self._track_y = max(14, int(self._ch * 0.36))
            self.delete("all")
            w = self._eff_width()
            y, x0, x1 = self._track_y, self._pad_x, w - self._pad_x
            pos_idx = self._pos_frac_for_minutes(self._minutes)
            cx = self._x_for_index(pos_idx)
            self.create_line(x0, y, x1, y, fill=pal.hairline, width=1)
            self.create_line(x0, y, cx, y, fill=pal.brass, width=1)
            tick_font, dot_r = dyn_font(11), max(1.5, 1.5 * sc)
            for i, (_val, lbl) in enumerate(self._steps):
                tx = self._x_for_index(i)
                self.create_oval(tx - dot_r, y - dot_r, tx + dot_r, y + dot_r,
                                 fill=(pal.brass if i <= pos_idx + 1e-6 else pal.faint), outline="")
                self.create_text(tx, y + max(14, int(15 * CS * sc)), text=lbl,
                                 fill=(pal.ink if abs(i - pos_idx) < 1e-6 else pal.muted), font=tick_font)
            hr, kr = max(8.5, 9.0 * CS * sc), max(5.5, 5.5 * CS * sc)
            self.create_oval(cx - hr, y - hr, cx + hr, y + hr, fill=lerp_color(self._bg, pal.brass, 0.28), outline="")
            self.create_oval(cx - kr, y - kr, cx + kr, y + kr, fill=pal.brass, outline="")
        except tk.TclError:
            pass

    def _apply_x(self, x):
        new_m = self._steps[self._index_from_x(x)][0]
        if new_m != self._minutes:
            self._minutes = new_m
            self._redraw()
            if self._on_change:
                self._on_change(new_m)

    def _on_press(self, e):
        self._dragging = True
        self._apply_x(e.x)

    def _on_drag(self, e):
        if self._dragging:
            self._apply_x(e.x)

    def _on_release(self, _e):
        self._dragging = False

    def get_minutes(self):
        return self._minutes

    def set_minutes(self, m):
        try:
            self._minutes = max(1, int(m))
        except Exception:
            self._minutes = self._steps[0][0]
        self._redraw()


class MinimalIconBtn(tk.Label):
    """无框水滴细线微图标按钮：平时 55% 柔和态，悬停 0.15s 提亮，激活态带底部小圆点。"""

    N, DUR = 6, 0.15

    def __init__(self, master, kind, command=None, size=None, bg=None, active=False, pad=None):
        pal = _pal()
        self._kind, self._command = kind, command
        self._bg = pal.win_bg if bg is None else bg
        self._base_px = int(size or max(16, int(18 * CS)))
        self._base_pad = int(max(6, int(7 * CS)) if pad is None else pad)
        sc0 = current_win_scale()
        self._px = max(12, int(round(self._base_px * sc0)))
        self._pad = max(4, int(round(self._base_pad * sc0)))
        self._active, self._hover = bool(active), False
        self._frac, self._key = (1.0 if self._active else 0.0), ("minicon", id(self))
        self._frames = self._build_frames()
        img0 = self._frames[-1 if self._active else 0]
        super().__init__(master, image=img0, bg=self._bg, cursor="hand2",
                         width=self._px + self._pad * 2, height=self._px + self._pad * 2)
        self.image = img0
        self.bind("<Enter>", lambda _e: self._on_hover(True))
        self.bind("<Leave>", lambda _e: self._on_hover(False))
        self.bind("<Button-1>", self._on_click)

    def _compose_icon(self, col_hex, with_dot=False):
        w = h = self._px + self._pad * 2
        canvas = Image.new("RGBA", (w, h), _hex2rgb(self._bg) + (255,))
        ic = draw_minimal_icon(self._kind, self._px, _hex2rgb(col_hex) + (255,))
        canvas.alpha_composite(ic, (self._pad, max(0, self._pad - (1 if with_dot else 0))))
        if with_dot:
            r, cx, cy = max(1, int(round(1.5 * CS))), w // 2, h - max(2, int(2 * CS))
            ImageDraw.Draw(canvas, "RGBA").ellipse([cx - r, cy - r, cx + r, cy + r], fill=_hex2rgb(col_hex) + (255,))
        return ImageTk.PhotoImage(canvas.convert("RGB"))

    def _build_frames(self):
        pal = _pal()
        rest_col = lerp_color(self._bg, pal.ink, 0.55)
        end_col = pal.brass if self._active else pal.ink
        return [self._compose_icon(c, with_dot=self._active) for c in color_ramp(rest_col, end_col, self.N)]

    def _on_hover(self, on):
        self._hover = on
        if not self._active:
            self._animate(1.0 if on else 0.0)

    def _apply_cur_frame(self, **extra):
        idx = max(0, min(self.N - 1, int(round(self._frac * (self.N - 1)))))
        img = self._frames[idx]
        if _quiet(self.configure, image=img, **extra) is not None or self.winfo_exists():
            self.image = img

    def _animate(self, target):
        f0 = self._frac
        if abs(f0 - target) < 0.001:
            return
        def apply(e):
            self._frac = _lerp(f0, target, e)
            self._apply_cur_frame()
        if _wp_util.ANIM is None:
            apply(1.0)
        else:
            _wp_util.ANIM.to(self._key, self.DUR, apply)

    def _on_click(self, _e=None):
        if self._command:
            self._command()

    def set_active(self, on):
        on = bool(on)
        if on != self._active:
            self._active = on
            self._frames = self._build_frames()
            self._frac = 1.0 if (on or self._hover) else 0.0
            self._apply_cur_frame()

    def set_kind(self, kind):
        if kind != self._kind:
            self._kind = kind
            self._frames = self._build_frames()
            self._apply_cur_frame()

    def rescale(self, scale=None):
        """按窗口缩放倍率重新烘焙微图标帧表并更新控件尺寸。"""
        sc = current_win_scale() if scale is None else float(scale)
        new_px, new_pad = max(12, int(round(self._base_px * sc))), max(4, int(round(self._base_pad * sc)))
        if new_px != self._px or new_pad != self._pad:
            self._px, self._pad = new_px, new_pad
            self._frames = self._build_frames()
            self._apply_cur_frame(width=self._px + self._pad * 2, height=self._px + self._pad * 2)

    def refresh_theme(self, bg=None):
        if bg is not None:
            self._bg = bg
        self._frames = self._build_frames()
        self._apply_cur_frame(bg=self._bg)

    def set_ambient_bg(self, bg, rebuild_all=True):
        """黑胶微环境底光同步：过渡期仅重绘当前 1 帧，收尾时重建完整悬停梯度帧表。"""
        if not bg or (bg == self._bg and not rebuild_all):
            return
        self._bg = bg
        idx = max(0, min(self.N - 1, int(round(self._frac * (self.N - 1)))))
        if rebuild_all:
            self._frames = self._build_frames()
            img = self._frames[idx]
        else:
            pal = _pal()
            rest_col = lerp_color(self._bg, pal.ink, 0.55)
            end_col = pal.brass if self._active else pal.ink
            img = self._compose_icon(lerp_color(rest_col, end_col, idx / max(1, self.N - 1)), with_dot=self._active)
            self._frames[idx] = img
        _quiet(self.configure, bg=self._bg, image=img)
        self.image = img

    def destroy(self):
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._key)
        super().destroy()


class SlimScrollbar(tk.Canvas):
    """极细自绘滚动条。"""

    W, TH = 10, 4

    def __init__(self, master, command):
        pal = _pal()
        super().__init__(master, width=self.W, bg=pal.win_bg, highlightthickness=0, bd=0)
        self._command, self._lo, self._hi = command, 0.0, 0.0
        self._drag_off, self._hover, self._dragging = None, False, False
        self._col, self._key = pal.C_SCROLL, ("vbar", id(self))
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Enter>", lambda _e: self._sync(True))
        self.bind("<Leave>", lambda _e: self._sync(False))
        self.bind("<Button-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<ButtonRelease-1>", self._release)

    def _sync(self, hover):
        pal = _pal()
        self._hover = hover
        tgt = pal.C_SCROLL_HL if (hover or self._dragging) else pal.C_SCROLL
        c0 = self._col
        if c0 == tgt:
            return
        if _wp_util.ANIM is None:
            self._col = tgt
            self._redraw()
        else:
            _wp_util.ANIM.to(self._key, 0.16, lambda e: (setattr(self, "_col", lerp_color(c0, tgt, e)), self._redraw()))

    def set(self, lo, hi):
        self._lo, self._hi = float(lo), float(hi)
        self._redraw()

    def _thumb(self):
        h = max(self.winfo_height(), 1)
        y0 = int(self._lo * h)
        return min(y0, h - 36), min(max(int(self._hi * h), y0 + 36), h)

    def _redraw(self):
        try:
            if not self.winfo_exists():
                return
            self.delete("all")
            if self._hi - self._lo >= 0.999:
                return
            y0, y1 = self._thumb()
            cx = self.winfo_width() / 2
            self.create_line(cx, y0 + 2, cx, max(y1 - 2, y0 + 8), fill=self._col, width=self.TH, capstyle="round")
        except tk.TclError:
            pass

    def destroy(self):
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._key)
        super().destroy()

    def THUMB_HALF(self):
        y0, y1 = self._thumb()
        return (y1 - y0) / 2

    def _moveto_y(self, y):
        self._command("moveto", max(0.0, min(1.0, (y - self.THUMB_HALF()) / max(self.winfo_height(), 1))))

    def _press(self, e):
        y0, y1 = self._thumb()
        self._dragging = True
        self._drag_off = (e.y - (y0 + y1) / 2) if (y0 - 6 <= e.y <= y1 + 6) else 0
        if not (y0 - 6 <= e.y <= y1 + 6):
            self._moveto_y(e.y)
        self._sync(True)

    def _drag(self, e):
        if self._dragging:
            self._moveto_y(e.y - self._drag_off)

    def _release(self, _e):
        self._dragging = False
        self._sync(self._hover)


def _canvas_round_rect(cv, x0, y0, x1, y1, r, fill, tags=()):
    """绘制 Canvas 圆角矩形，返回图元 ID 列表。"""
    r = max(0.0, min(float(r), (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    return [
        cv.create_arc(x0, y0, x0 + 2 * r, y0 + 2 * r, start=90, extent=90, style="pieslice", fill=fill, outline=fill, tags=tags),
        cv.create_arc(x1 - 2 * r, y0, x1, y0 + 2 * r, start=0, extent=90, style="pieslice", fill=fill, outline=fill, tags=tags),
        cv.create_arc(x1 - 2 * r, y1 - 2 * r, x1, y1, start=270, extent=90, style="pieslice", fill=fill, outline=fill, tags=tags),
        cv.create_arc(x0, y1 - 2 * r, x0 + 2 * r, y1, start=180, extent=90, style="pieslice", fill=fill, outline=fill, tags=tags),
        cv.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, outline=fill, tags=tags),
        cv.create_rectangle(x0, y0 + r, x1, y1 - r, fill=fill, outline=fill, tags=tags),
    ]


class DotChoice(tk.Frame):
    """通用无框微点选项控件：激活态主墨色文字 + 底部 3px 黄铜微圆点。"""

    def __init__(self, master, text, command, active=False, bg=None):
        pal = _pal()
        self._bg = pal.win_bg if bg is None else bg
        super().__init__(master, bg=self._bg, cursor="hand2")
        self._command, self._active, self._hover = command, bool(active), False
        self._lbl = tk.Label(self, text=text, bg=self._bg, fg=(pal.ink if self._active else pal.muted),
                             font=dyn_font(13), cursor="hand2", padx=int(4 * CS), pady=int(2 * CS))
        self._lbl.pack(anchor="center")
        self._dot = tk.Canvas(self, width=int(12 * CS), height=max(4, int(5 * CS)),
                              bg=self._bg, highlightthickness=0, bd=0, cursor="hand2")
        self._dot.pack(anchor="center")
        self._redraw_dot()
        for w in (self, self._lbl, self._dot):
            w.bind("<Button-1>", lambda _e: self._command() if callable(self._command) else None)
            w.bind("<Enter>", lambda _e: self._on_hover(True))
            w.bind("<Leave>", lambda _e: self._on_hover(False))

    def _on_hover(self, on):
        self._hover = bool(on)
        if not self._active:
            _quiet(self._lbl.configure, fg=(_pal().ink if self._hover else _pal().muted))

    def _redraw_dot(self):
        _quiet(self._dot.delete, "all")
        if self._active:
            r, cx, cy = max(1.5, 1.8 * CS), int(6 * CS), max(2, int(2.5 * CS))
            _quiet(self._dot.create_oval, cx - r, cy - r, cx + r, cy + r, fill=_pal().brass, outline="")

    def set_active(self, active):
        pal = _pal()
        self._active = bool(active)
        _quiet(self._lbl.configure, fg=(pal.ink if (self._active or self._hover) else pal.muted))
        self._redraw_dot()

    def set_bg(self, bg_hex):
        if bg_hex and bg_hex != self._bg:
            self._bg = bg_hex
            for w in (self, self._lbl, self._dot):
                _quiet(w.configure, bg=bg_hex)


class FlatButton(tk.Label):
    """扁平按钮，支持悬停补间与禁用态拦截。"""

    DUR = 0.14

    def __init__(self, master, text, command, bg=None, fg=None,
                 hover_bg=None, hover_fg=None, font=None, padx=10, pady=4, accent=False):
        pal = _pal()
        self._bg = pal.accent if accent else (pal.elevated if bg is None else bg)
        self._fg = pal.accent_text if accent else (pal.ink if fg is None else fg)
        self._hover_bg = pal.accent_hl if accent else (pal.hairline if hover_bg is None else hover_bg)
        self._hover_fg = hover_fg or self._fg
        self._command, self._cur_bg, self._cur_fg = command, self._bg, self._fg
        self._key = ("btn", id(self))
        super().__init__(master, text=text, bg=self._bg, fg=self._fg,
                         font=(dyn_font(13) if font is None else font), padx=padx, pady=pady, cursor="hand2")
        self.bind("<Enter>", lambda _e: self._tint(True))
        self.bind("<Leave>", lambda _e: self._tint(False))
        self.bind("<Button-1>", lambda _e: None if str(self["state"]) == "disabled" else self._command())

    def _tint(self, on):
        if str(self["state"]) == "disabled":
            return
        b1, f1 = (self._hover_bg, self._hover_fg) if on else (self._bg, self._fg)
        b0, f0 = self._cur_bg, self._cur_fg
        if b0 == b1 and f0 == f1:
            return
        if _wp_util.ANIM is None:
            self._set(b1, f1)
        else:
            _wp_util.ANIM.to(self._key, self.DUR, lambda e: self._set(lerp_color(b0, b1, e), lerp_color(f0, f1, e)))

    def _set(self, bg, fg):
        self._cur_bg, self._cur_fg = bg, fg
        _quiet(self.configure, bg=bg, fg=fg)

    def set_state(self, bg=None, fg=None, hover_bg=None, hover_fg=None):
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._key)
        if bg: self._bg = bg
        if fg: self._fg = fg
        if hover_bg: self._hover_bg = hover_bg
        if hover_fg: self._hover_fg = hover_fg
        self._set(self._bg, self._fg)

    def destroy(self):
        if _wp_util.ANIM is not None:
            _wp_util.ANIM.cancel(self._key)
        super().destroy()


class StatusDot(tk.Canvas):
    """圆形状态指示点。"""

    def __init__(self, master, color=None, bg=None, size=None):
        pal = _pal()
        d = int(size or (7 * CS))
        super().__init__(master, width=d + 4, height=d + 4, bg=(pal.card_bg if bg is None else bg),
                         highlightthickness=0, bd=0)
        self._item = self.create_oval(2, 2, d + 2, d + 2, fill=(pal.muted if color is None else color), outline="")

    def set_color(self, color):
        _quiet(self.itemconfigure, self._item, fill=color)


def _close_existing_dialog(root, key):
    """关闭同槽位旧弹窗，保持同类二级弹窗单例。"""
    dialogs = getattr(root, "_wp_open_dialogs", None)
    if not isinstance(dialogs, dict):
        dialogs = {}
        try:
            setattr(root, "_wp_open_dialogs", dialogs)
        except Exception:
            return dialogs
    old = dialogs.pop(key, None)
    if old is not None and _quiet(old.winfo_exists):
        _quiet(old.grab_release)
        _quiet(old.destroy)
    return dialogs


def _register_dialog(root, key, win):
    dialogs = getattr(root, "_wp_open_dialogs", None)
    if not isinstance(dialogs, dict):
        dialogs = {}
        try:
            setattr(root, "_wp_open_dialogs", dialogs)
        except Exception:
            return
    dialogs[key] = win


class _NavProxy:
    """导航激活态代理。"""

    def __init__(self, app):
        self._app = app

    def set_key(self, key):
        for k, it in self._app.nav_items.items():
            it.set_active(k == key)


_TOAST_GWL_EXSTYLE = -20
_TOAST_WS_EX_NOACTIVATE, _TOAST_WS_EX_TOOLWINDOW, _TOAST_WS_EX_APPWINDOW = 0x08000000, 0x00000080, 0x00040000
_SWP_STYLE_FLAGS = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020


def _ensure_root_toast_hooks(root):
    """在主窗口上仅挂一次生命周期事件分发器，避免换肤重建累积重复绑定。"""
    if getattr(root, "_wp_toast_hooks_installed", False):
        return
    setattr(root, "_wp_toast_hooks_installed", True)

    def _dispatch(ev_name):
        def _cb(e):
            if e.widget is not root:
                return
            t = getattr(root, "_wp_active_toast", None)
            if t is not None and _quiet(t.winfo_exists):
                getattr(t, ev_name)()
        return _cb

    for seq, fn in (("<Configure>", "_on_owner_configure"), ("<Unmap>", "_on_owner_unmap"), ("<Map>", "_on_owner_map")):
        root.bind(seq, _dispatch(fn), add="+")


class FloatingToast(tk.Frame):
    """独立无框真透明浮现式胶囊提示管理器：按需懒建/销毁 Toplevel、顶栏下居中、告警不丢。"""

    _WARN_KEYS = ("⚠", "失败", "错误", "损坏", "不可用", "拒绝")
    _STARTUP_WARN_KEYS = _WARN_KEYS + ("坏档", "已恢复", "备份")
    _OK_KEYS = ("已设", "✓", "已珍藏", "已收藏", "已开启", "已保存", "已导出", "已导入", "已切")
    _TRANSPARENT_KEY = "#010101"

    def __init__(self, master):
        self._owner = master
        self._host_root = master.winfo_toplevel()
        super().__init__(master, width=0, height=0, bd=0, highlightthickness=0, takefocus=0)
        self._win = self._cv = None
        self._transparent_ok, self._key_col = (os.name == "nt"), self._TRANSPARENT_KEY
        self._hide_job = self._coalesce_job = self._pending_job = None
        self._photo = self._photo_size = self._bg_id = self._text_id = None
        self._visible, self._last_text, self._raw_text = False, "", ""
        self._pending_text = self._pending_dur = self._queued_show = None
        self._last_render_ts = self._hide_deadline = 0.0
        self._pill_size, self._win32_styled = (0, 0), False
        _ensure_root_toast_hooks(self._host_root)
        setattr(self._host_root, "_wp_active_toast", self)

    @classmethod
    def _classify(cls, text, pal):
        """按语义关键字返回左侧微圆点色值与默认停留毫秒数。"""
        if any(k in text for k in cls._WARN_KEYS):
            return pal.warn, 3600
        if any(k in text for k in cls._OK_KEYS):
            return pal.ok, 2300
        return pal.brass, 2600

    @classmethod
    def _is_startup_warning(cls, text):
        return any(k in text for k in cls._STARTUP_WARN_KEYS)

    @staticmethod
    def _normalize_text(text):
        """将换行符折叠为空格，杜绝多行文本垂直溢出裁切。"""
        return " ".join(str(text or "").replace("\r", " ").replace("\n", " ").split())

    def _destroy_popup(self):
        win, self._win = self._win, None
        self._cv = self._photo = self._photo_size = self._bg_id = self._text_id = None
        self._win32_styled = False
        if win is not None and _quiet(win.winfo_exists):
            _quiet(win.destroy)

    def _ensure_popup(self, pal):
        """仅在展示期间按需创建无框真透明 Toplevel，隐藏态零 Toplevel 句柄残留。"""
        if self._win is not None and _quiet(self._win.winfo_exists):
            return self._win, self._cv
        self._destroy_popup()
        # 以 self 为 Tk master 创建独立顶层浮窗，避免污染 root.winfo_children() 中的业务弹窗枚举
        win = tk.Toplevel(self)
        win.withdraw()
        win.overrideredirect(True)
        _quiet(win.transient, self._host_root)
        self._transparent_ok = False
        if os.name == "nt":
            try:
                win.attributes("-transparentcolor", self._key_col)
                self._transparent_ok = True
            except tk.TclError:
                self._transparent_ok = False
        init_bg = self._key_col if self._transparent_ok else ("#232220" if pal.is_dark else "#1E1D1B")
        win.configure(bg=init_bg)
        cv = tk.Canvas(win, width=1, height=1, bg=init_bg,
                       highlightthickness=0, bd=0, cursor="hand2", takefocus=0)
        cv.pack(fill="both", expand=True)
        win.bind("<Button-1>", self.hide)
        cv.bind("<Button-1>", self.hide)
        self._win, self._cv = win, cv
        return win, cv

    def _apply_win32_noactivate(self, win):
        """在 Windows 下应用 WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW 防抢焦点且不进任务栏。"""
        if os.name != "nt" or self._win32_styled or win is None:
            return
        try:
            win.update_idletasks()
            hwnd, u = _toplevel_hwnd(win), ctypes.windll.user32
            u.GetWindowLongW.restype, u.GetWindowLongW.argtypes = ctypes.c_long, [ctypes.wintypes.HWND, ctypes.c_int]
            u.SetWindowLongW.restype, u.SetWindowLongW.argtypes = ctypes.c_long, [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
            ex = u.GetWindowLongW(hwnd, _TOAST_GWL_EXSTYLE)
            u.SetWindowLongW(hwnd, _TOAST_GWL_EXSTYLE, (ex | _TOAST_WS_EX_NOACTIVATE | _TOAST_WS_EX_TOOLWINDOW) & ~_TOAST_WS_EX_APPWINDOW)
            u.SetWindowPos(ctypes.wintypes.HWND(hwnd), None, 0, 0, 0, 0, _SWP_STYLE_FLAGS)
            self._win32_styled = True
        except Exception:
            pass

    def _cancel_job(self, attr):
        job = getattr(self, attr, None)
        setattr(self, attr, None)
        if job is not None:
            for target in (self, self._host_root):
                try:
                    target.after_cancel(job)
                    break
                except Exception:
                    continue

    def _cancel_timer(self):
        self._cancel_job("_hide_job")

    def _measure_font(self, font, text):
        f = font if (hasattr(font, "measure") and hasattr(font, "metrics")) else tkfont.Font(root=self._host_root, font=font)
        return int(f.measure(text)), int(f.metrics("linespace"))

    def _truncate_text(self, font, text, max_tw):
        """二分查找截断超长单行文本，保证 O(log N) 极速测量且不超出窗口宽度上限。"""
        tw, lh = self._measure_font(font, text)
        if tw <= max_tw or len(text) <= 2:
            return text, tw, lh
        lo, hi, best = 1, len(text) - 1, text[:1] + "…"
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = text[:mid].rstrip() + "…"
            if self._measure_font(font, cand)[0] <= max_tw:
                best, lo = cand, mid + 1
            else:
                hi = mid - 1
        return best, *self._measure_font(font, best)

    def _compute_anchor_pos(self, w, h, pal, sc):
        """计算主窗口顶部居中、紧贴顶栏正下方的绝对屏幕坐标，彻底避开底部胶片带。"""
        rx = _quiet(self._host_root.winfo_rootx) or 0
        ry = _quiet(self._host_root.winfo_rooty) or 0
        rw = _quiet(self._host_root.winfo_width) or 0
        if rw < 100:
            rw = int(round(1280 * CS * sc))
        base_x, base_w, base_y = rx, rw, ry + int(round((58 if pal.is_dark else 50) * CS * sc))
        if self._owner is not self._host_root and _quiet(self._owner.winfo_exists):
            mw = _quiet(self._owner.winfo_width) or 0
            my = _quiet(self._owner.winfo_rooty)
            mx = _quiet(self._owner.winfo_rootx)
            if mw > 100 and my is not None and mx is not None and my >= ry:
                base_x, base_w, base_y = mx, mw, my
        return int(base_x + (base_w - w) // 2), int(base_y + int(round(12 * CS * sc)))

    @classmethod
    def _render_pill(cls, w, h, pal, dot_hex, pad_x, dot_d, transparent_ok=True, key_col="#010101"):
        """渲染圆角胶囊与左侧语义圆点；透明抠图态用 1-bit 外缘遮罩消灭四角方块与杂边。"""
        ss = 4 if w <= 900 else 2
        W, H = w * ss, h * ss
        fill_rgb = _hex2rgb("#232220" if pal.is_dark else "#1E1D1B")
        rad = max(ss, (H - ss) // 2) if transparent_ok else max(ss, int(round(6 * ss)))
        pad = ss // 2
        box = [pad, pad, W - pad - 1, H - pad - 1]
        body = Image.new("RGBA", (W, H), fill_rgb + (255,))
        bd = ImageDraw.Draw(body, "RGBA")
        if pal.is_dark:
            bd.rounded_rectangle(box, radius=rad, fill=fill_rgb + (255,), outline=_hex2rgb(pal.brass) + (255,), width=ss)
        elif not transparent_ok:
            bd.rounded_rectangle(box, radius=rad, fill=fill_rgb + (255,), outline=_hex2rgb("#3A3835") + (255,), width=ss)
        dr = (dot_d * ss) / 2.0
        cx, cy = pad_x * ss + dr, H / 2.0
        bd.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=_hex2rgb(dot_hex) + (255,))
        body_1x = body.resize((w, h), Image.LANCZOS).convert("RGB")
        if not transparent_ok:
            return body_1x
        mask_hi = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask_hi).rounded_rectangle(box, radius=rad, fill=255)
        mask_1x = mask_hi.resize((w, h), Image.LANCZOS).point(lambda a: 255 if a >= 128 else 0)
        out = Image.new("RGB", (w, h), _hex2rgb(key_col))
        out.paste(body_1x, (0, 0), mask_1x)
        return out

    def _render_and_show(self, raw_msg, duration_ms=None, bypass_dedupe=False):
        pal, sc, font = _pal(), current_win_scale(), dyn_font(13)
        dot_hex, default_ms = self._classify(raw_msg, pal)
        dur = default_ms if duration_ms is None else max(1, int(duration_ms))
        if not bypass_dedupe and self._visible and raw_msg == self._raw_text and self._win is not None:
            self._cancel_timer()
            self._hide_deadline = time.monotonic() + dur / 1000.0
            self._hide_job = self.after(dur, self.hide)
            return True
        fg_hex = "#F2F0EB" if pal.is_dark else "#F7F4ED"
        pad_x, pad_y = max(14, int(round(16 * CS * sc))), max(7, int(round(8 * CS * sc)))
        dot_d, gap = max(5, int(round(6 * CS * sc))), max(7, int(round(8 * CS * sc)))
        mw = _quiet(self._owner.winfo_width) or 0
        if mw <= 320:
            mw = _quiet(self._host_root.winfo_width) or 0
        if mw <= 320:
            mw = int(round(1280 * CS * sc))
        max_tw = max(int(round(180 * CS)), int(mw * 0.72) - (pad_x * 2 + dot_d + gap))
        msg, tw, lh = self._truncate_text(font, raw_msg, max_tw)
        w = max(int(round(80 * CS)), pad_x * 2 + dot_d + gap + tw)
        h = max(int(round(32 * CS * sc)), lh + pad_y * 2)
        h += h % 2
        try:
            win, cv = self._ensure_popup(pal)
            pill = self._render_pill(w, h, pal, dot_hex, pad_x, dot_d,
                                     transparent_ok=self._transparent_ok, key_col=self._key_col)
            cv_bg = self._key_col if self._transparent_ok else ("#232220" if pal.is_dark else "#1E1D1B")
            win.configure(bg=cv_bg)
            cv.configure(width=w, height=h, bg=cv_bg)
            if self._photo is not None and self._photo_size == (w, h):
                self._photo.paste(pill)
            else:
                self._photo, self._photo_size = ImageTk.PhotoImage(pill), (w, h)
                if self._bg_id is None:
                    self._bg_id = cv.create_image(0, 0, anchor="nw", image=self._photo)
                else:
                    cv.itemconfigure(self._bg_id, image=self._photo)
            tx, ty = pad_x + dot_d + gap, h / 2.0
            if self._text_id is None:
                self._text_id = cv.create_text(tx, ty, text=msg, fill=fg_hex, font=font, anchor="w")
            else:
                cv.coords(self._text_id, tx, ty)
                cv.itemconfigure(self._text_id, text=msg, fill=fg_hex, font=font)
            cv.tag_raise(self._text_id)
            px, py = self._compute_anchor_pos(w, h, pal, sc)
            self._pill_size = (w, h)
            win.geometry(f"{w}x{h}+{px}+{py}")
            self._apply_win32_noactivate(win)
            win.deiconify()
            win.lift()
            self._visible, self._raw_text, self._last_text = True, raw_msg, msg
            self._last_render_ts = time.monotonic()
            self._cancel_timer()
            self._hide_deadline = self._last_render_ts + dur / 1000.0
            self._hide_job = self.after(dur, self.hide)
            return True
        except tk.TclError:
            self._destroy_popup()
            return False

    def _flush_queued(self):
        self._coalesce_job = None
        item, self._queued_show = self._queued_show, None
        if item and _quiet(self.winfo_exists) and (item[2] or _quiet(self._host_root.winfo_viewable)):
            self._render_and_show(item[0], item[1])

    def _flush_pending(self):
        self._pending_job = None
        txt, dur = self._pending_text, self._pending_dur
        if txt and _quiet(self.winfo_exists) and _quiet(self._host_root.winfo_viewable):
            self._pending_text = self._pending_dur = None
            self._render_and_show(txt, dur, bypass_dedupe=True)

    def _on_owner_map(self):
        if self._pending_text and self._pending_job is None:
            self._pending_job = _quiet(self._host_root.after, 180, self._flush_pending)

    def _on_owner_unmap(self):
        if self._visible:
            self.hide()

    def _on_owner_configure(self):
        if self._visible and self._win is not None and self._pill_size[0] and _quiet(self._win.winfo_exists):
            if _quiet(self._host_root.winfo_viewable):
                w, h = self._pill_size
                px, py = self._compute_anchor_pos(w, h, _pal(), current_win_scale())
                _quiet(self._win.geometry, f"{w}x{h}+{px}+{py}")

    def popup_rect(self):
        """返回当前显示中 Toast 独立子窗的屏幕矩形 (x, y, w, h)，隐藏态返回 None。"""
        if not self._visible or self._win is None or not _quiet(self._win.winfo_exists):
            return None
        w, h = self._pill_size
        return (_quiet(self._win.winfo_rootx) or 0, _quiet(self._win.winfo_rooty) or 0, w, h)

    def on_scale_change(self, _scale=None):
        """窗口缩放或最大化时按最新字号与窗口宽度立即重算胶囊宽高并重新顶置定位。"""
        if self._visible and self._raw_text and _quiet(self.winfo_exists):
            rem = max(400, int((self._hide_deadline - time.monotonic()) * 1000))
            self._render_and_show(self._raw_text, duration_ms=rem, bypass_dedupe=True)

    def show(self, text, duration_ms=None, force=False):
        """浮现轻声提示胶囊；过滤空文本/就绪，窗口未映射时暂存重要告警待首次 Map 补弹。"""
        msg = self._normalize_text(text)
        if not msg or msg == "就绪" or not _quiet(self.winfo_exists):
            return False
        if not force and not _quiet(self._host_root.winfo_viewable):
            if self._is_startup_warning(msg):
                self._pending_text, self._pending_dur = msg, duration_ms
            return False
        now = time.monotonic()
        if not force and self._visible and msg == self._raw_text and self._queued_show is None:
            return self._render_and_show(msg, duration_ms)
        if not force and (self._coalesce_job is not None or (now - self._last_render_ts) < 0.016):
            self._queued_show = (msg, duration_ms, False)
            if self._coalesce_job is None:
                self._coalesce_job = _quiet(self.after, 16, self._flush_queued)
                if self._coalesce_job is None:
                    return self._render_and_show(msg, duration_ms)
            return True
        self._cancel_job("_coalesce_job")
        self._queued_show = None
        return self._render_and_show(msg, duration_ms, bypass_dedupe=force)

    def hide(self, _e=None):
        """立即收起浮现提示、销毁独立子窗并清理定时器。"""
        self._cancel_timer()
        self._cancel_job("_coalesce_job")
        self._queued_show = None
        self._visible = False
        self._destroy_popup()

    def destroy(self):
        self._cancel_timer()
        self._cancel_job("_coalesce_job")
        self._cancel_job("_pending_job")
        self._queued_show = self._pending_text = self._pending_dur = None
        self._visible = False
        self._destroy_popup()
        if getattr(self._host_root, "_wp_active_toast", None) is self:
            try:
                setattr(self._host_root, "_wp_active_toast", None)
            except Exception:
                pass
        super().destroy()
