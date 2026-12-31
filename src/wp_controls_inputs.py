# -*- coding: utf-8 -*-
"""统一步进器和开关；共用渲染、缩放和回调底座。"""
import tkinter as tk
from PIL import Image, ImageDraw, ImageFilter, ImageTk
from wp_const import CS
from wp_theme import _lerp, _valid_hex, lerp_color
from wp_util import current_win_scale, dyn_font
import wp_util as _wp_util
from wp_controls_base import (
    _call_cb, _pal, _parent_bg, _quiet, _register_scaled, _rgba,
    _unregister_scaled, ctrl_height, ctrl_radius, draw_ctrl_icon,
)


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
        self._strict = bool(kw.pop("strict", False))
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
        self._ctrl_w = self._ctrl_h = self._btn_w = 1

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
        self._ctrl_w, self._ctrl_h, self._btn_w = w, h, btn_w
        _quiet(super().configure, width=w, height=h)
        _quiet(self._cv.configure, width=w, height=h)
        pad_y = max(3, int(round(4 * CS * sc)))
        ew = max(20, w - btn_w * 2 - 2)
        eh = max(16, h - pad_y * 2)
        self.entry.place(x=btn_w + 1, y=pad_y, width=ew, height=eh)

    def _render_shell(self):
        pal, sc = _pal(), self._sc
        w, h, btn_w, ss = self._ctrl_w, self._ctrl_h, self._btn_w, 4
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
        if self._photo is not None and self._photo.width() == self._ctrl_w and self._photo.height() == self._ctrl_h:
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
        if x >= self._ctrl_w - self._btn_w:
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
        if not self._enabled or not self._focused:
            return None
        delta = getattr(e, "delta", 0)
        if delta:
            self._step_by(self._step if delta > 0 else -self._step)
        return "break"

    def _step_by(self, delta):
        if not self._enabled:
            return "break"
        before = self._last_valid
        self._commit_from_entry(notify=False)
        nxt = self._clamp(self._last_valid + int(delta))
        changed = (nxt != before)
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
            if not self._strict:
                self._entry_var.set(str(self._last_valid))
                self._sync_ext_var(self._last_valid)
            return self._last_valid
        if self._strict and not self._from <= parsed <= self._to:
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

    def set_on_commit(self, callback):
        self._on_commit = callback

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
            _call_cb(self._command)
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
