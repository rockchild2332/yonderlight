# -*- coding: utf-8 -*-
"""统一圆角按钮和分段控件；共用渲染、缩放和回调底座。"""
import tkinter as tk
from PIL import Image, ImageDraw, ImageTk
from wp_const import CS
from wp_theme import _lerp, _valid_hex, lerp_color
from wp_util import current_win_scale, dyn_font
import wp_util as _wp_util
from wp_controls_base import (
    _call_cb, _measure_text, _pal, _parent_bg, _quiet, _register_scaled,
    _render_rrect_rgba, _rgba, _unregister_scaled, ctrl_height, ctrl_radius, draw_ctrl_icon,
)


class RoundedButton(tk.Canvas):
    """统一高定 8px 圆角 32px 基准高按钮（primary / secondary / ghost，100% 兼容 FlatButton）。"""

    _no_drag = True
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
        self._takefocus = bool(kw.pop("takefocus", True))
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
        self._focused = False
        self._key_down = None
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
        self._ctrl_w = self._ctrl_h = 1

        super().__init__(
            parent, width=1, height=1, bg=self._host_bg,
            highlightthickness=0, bd=0,
            cursor=("hand2" if self._enabled else ""),
            takefocus=(self._takefocus and self._enabled), **kw,
        )
        self._resolve_colors()
        self._sync_geometry()
        self._redraw()

        self.bind("<Enter>", lambda _e: self._tint(True))
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<FocusIn>", self._on_focus_in)
        self.bind("<FocusOut>", self._on_focus_out)
        self.bind("<Unmap>", self._on_focus_out)
        for key in ("space", "Return"):
            self.bind(f"<KeyPress-{key}>", self._on_key_press)
            self.bind(f"<KeyRelease-{key}>", self._on_key_release)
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
        if w != self._ctrl_w or h != self._ctrl_h:
            self._ctrl_w, self._ctrl_h = int(w), int(h)
            self._photo_cache.clear()
            _quiet(super().configure, width=self._ctrl_w, height=self._ctrl_h)

    def _paint_colors(self):
        if not self._enabled:
            fill = None if self._variant == "ghost" else lerp_color(self._host_bg, self._bg, 0.55)
            fg = lerp_color(self._host_bg, self._fg, 0.45)
            bd = lerp_color(self._host_bg, self._border, 0.45) if self._border else None
            return fill, fg, bd
        fill = self._cur_bg
        if (self._pressed or self._key_down) and fill:
            fill = lerp_color(fill, "#000000", 0.08 if not _pal().is_dark else 0.12)
        if self._variant == "ghost" and not self._hover and not self._pressed:
            fill = None
        return fill, self._cur_fg, self._cur_border

    def _redraw(self):
        if not _quiet(self.winfo_exists):
            return
        w, h, r = self._ctrl_w, self._ctrl_h, ctrl_radius(self._sc)
        fill, fg, bd = self._paint_colors()
        focused = self._focused and self._enabled
        if focused:
            # An inset-strength rounded outline, not a rectangular Tk focus border.
            # Primary buttons may already be brass, so choose their contrasting ink.
            bd = (_pal().accent_text if self._variant == "primary" else _pal().brass)
        ic_x = None
        if self._icon:
            content_w = self._icon_px + (self._gap + self._tw if self._text else 0)
            ic_x = max(2, int(round((w - content_w) / 2.0)))
        cache_key = (w, h, r, self._host_bg, fill, bd, focused, self._icon, ic_x, self._icon_px, fg if self._icon else None)
        photo = self._photo_cache.get(cache_key)
        if photo is None:
            surf = _render_rrect_rgba(w, h, r, self._host_bg, fill, bd,
                                      border_px=2.0 if focused else 1.0)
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
            return "break"
        if self._takefocus:
            _quiet(self.focus_set)
        self._pressed = True
        self._redraw()
        return "break"

    def _on_release(self, e=None):
        pressed = self._pressed
        self._pressed = False
        if pressed:
            self._redraw()
            if (self._enabled and e is not None
                    and 0 <= e.x < self._ctrl_w and 0 <= e.y < self._ctrl_h):
                self.invoke()
        return "break"

    def _on_focus_in(self, _e=None):
        self._focused = True
        self._redraw()

    def _on_focus_out(self, _e=None):
        self._focused = self._pressed = False
        self._key_down = None
        self._redraw()

    def _on_key_press(self, e):
        if self._enabled and self._key_down is None:
            self._key_down = e.keysym
            self._redraw()
        return "break"

    def _on_key_release(self, e):
        if self._key_down == e.keysym:
            self._key_down = None
            self._redraw()
            if self._enabled:
                self.invoke()
        return "break"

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
                self._key_down = None
            self._cur_bg = self._bg
            self._cur_fg = self._fg
            self._cur_border = self._border
            _quiet(super().configure, cursor=("hand2" if en else ""),
                   takefocus=(self._takefocus and en))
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
            self._ctrl_w = max(1, int(opts.pop("width")))
            _quiet(super().configure, width=self._ctrl_w)
            dirty = True
        if "height" in opts:
            self._ctrl_h = max(1, int(opts.pop("height")))
            _quiet(super().configure, height=self._ctrl_h)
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
        if k == "font":
            return self._font_obj()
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
    _no_drag = True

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
        self._focused = False
        self._takefocus = bool(kw.pop("takefocus", True))
        self._seg_options = [(k, str(lbl)) for k, lbl in (options or ())]
        keys = [k for k, _ in self._seg_options]
        self._value = value if value in keys else (keys[0] if keys else None)
        self._hover_idx = -1
        self._seg_boxes = []
        self._thumb_box = None
        self._anim_key = ("segctrl", id(self))
        self._photo = None
        self._bg_item = None
        self._text_items = []
        self._ctrl_w = self._ctrl_h = 1

        super().__init__(
            parent, width=1, height=1, bg=self._host_bg,
            highlightthickness=0, bd=0, cursor="hand2",
            takefocus=self._takefocus, **kw,
        )
        self._layout()
        self._snap_thumb()
        self._redraw()

        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self.bind("<FocusIn>", lambda _e: self._set_focus(True))
        self.bind("<FocusOut>", lambda _e: self._set_focus(False))
        for key, step in (("Left", -1), ("Right", 1), ("Up", -1), ("Down", 1)):
            self.bind(f"<{key}>", lambda _e, delta=step: self._on_key_step(delta))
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
        for i, (k, _lbl) in enumerate(self._seg_options):
            if k == self._value:
                return i
        return 0 if self._seg_options else -1

    def _layout(self):
        sc = self._sc
        font = self._font_obj()
        h = ctrl_height(sc)
        inset = max(2, int(round(3 * CS * sc)))
        pad_x = max(8, int(round((10 if len(self._seg_options) >= 5 else 14) * CS * sc)))
        min_seg = max(36, int(round(44 * CS * sc)))
        raw_ws = []
        max_lh = 0
        for _k, lbl in self._seg_options:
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
        if w != self._ctrl_w or h != self._ctrl_h:
            self._ctrl_w, self._ctrl_h = int(w), int(h)
            _quiet(super().configure, width=self._ctrl_w, height=self._ctrl_h)

    def _snap_thumb(self):
        idx = self._sel_index()
        self._thumb_box = self._seg_boxes[idx] if 0 <= idx < len(self._seg_boxes) else None

    def _render_surface(self):
        w, h, sc = self._ctrl_w, self._ctrl_h, self._sc
        ss = 4
        W, H = w * ss, h * ss
        tok = self._palette_tokens()
        r_out = min(int(round(ctrl_radius(sc) * ss)), W // 2, H // 2)
        img = Image.new("RGBA", (W, H), _rgba(self._host_bg))
        d = ImageDraw.Draw(img, "RGBA")
        d.rounded_rectangle(
            [0, 0, W - 1, H - 1], radius=r_out,
            fill=_rgba(tok["track"]),
            outline=_rgba(_pal().brass if self._enabled and self._focused else tok["track_bd"]),
            width=2*ss if self._enabled and self._focused else ss,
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
        if self._photo is not None and self._photo.width() == self._ctrl_w and self._photo.height() == self._ctrl_h:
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
        cy = self._ctrl_h / 2.0
        while len(self._text_items) > len(self._seg_options):
            tid = self._text_items.pop()
            _quiet(self.delete, tid)
        for i, (_k, lbl) in enumerate(self._seg_options):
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

    def _set_focus(self, on):
        self._focused = bool(on)
        self._redraw()

    def _on_key_step(self, delta):
        if self._enabled and self._seg_options:
            idx = (self._sel_index() + delta) % len(self._seg_options)
            self.set_value(self._seg_options[idx][0], notify=True)
        return "break"

    def _on_click(self, e):
        if not self._enabled:
            return
        if self._takefocus:
            _quiet(self.focus_set)
        idx = self._hit_index(e.x)
        if idx < 0 or idx >= len(self._seg_options):
            return
        key = self._seg_options[idx][0]
        if key != self._value:
            self._value = key
            self._animate_to(self._seg_boxes[idx])
            _call_cb(self._on_change, key)

    def get_value(self):
        return self._value

    get = get_value

    def set_value(self, key, notify=False):
        keys = [k for k, _ in self._seg_options]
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
        self._seg_options = [(k, str(lbl)) for k, lbl in (options or ())]
        keys = [k for k, _ in self._seg_options]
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
        _quiet(super().configure, cursor=("hand2" if self._enabled else ""),
               takefocus=(self._takefocus and self._enabled))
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


