# -*- coding: utf-8 -*-
"""搜索框占位符、搜索历史浮层与无框微词筛选控制器。"""
import ctypes
import ctypes.wintypes
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from wp_const import CS, IS_WIN
from wp_i18n import t
from wp_render import draw_minimal_icon
import wp_theme as _wp_theme
from wp_theme import _hex2rgb, lerp_color
from wp_util import CARD_PAD, _toplevel_hwnd, current_win_scale, dyn_font
import wp_util as _wp_util

Q_PLACEHOLDER_ZH = Q_PLACEHOLDER_EN = "What light through yonder window breaks?"
_OLD_PLACEHOLDERS = ("此刻想看怎样的风景？", "What scenery calls to you today?",
                     "搜索风景、山川、星空…  ( / )", "Search landscapes, mountains, stars…  ( / )")


def q_placeholder():
    """返回当前语言对应的搜索框占位提示词。"""
    return t(Q_PLACEHOLDER_ZH, Q_PLACEHOLDER_EN)


def is_placeholder_text(text):
    """判断文本是否为任一语言版本的搜索框占位提示词。"""
    return str(text or "") in (Q_PLACEHOLDER_ZH, Q_PLACEHOLDER_EN, *_OLD_PLACEHOLDERS)


def _quiet(fn, *args, **kwargs):
    """安全调用 Tk 控件方法，忽略已销毁引发的 TclError。"""
    try:
        return fn(*args, **kwargs)
    except tk.TclError:
        return None


def _host_scheme(app):
    """安全读取当前双生界面方案（parchment / vinyl）。"""
    sc = getattr(app, "ui_scheme", None)
    if not sc and isinstance(getattr(app, "st", None), dict):
        sc = app.st.get("ui_scheme")
    return sc if sc in ("parchment", "vinyl") else "parchment"


class VinylSearchTrigger(tk.Frame):
    """黑胶展厅眉栏右侧清晰搜索入口：放大镜微图标 + 「搜索」轻标注 + 展开黄铜底线。"""

    def __init__(self, master, command, bg=None):
        pal = _wp_theme.current_palette()
        self._bg = pal.win_bg if bg is None else bg
        super().__init__(master, bg=self._bg, cursor="hand2")
        self._no_drag, self._cmd, self._active, self._hover = True, command, False, False
        self._base_px = max(14, int(15 * CS))
        self._px = max(12, int(round(self._base_px * current_win_scale())))
        self._photo = None
        self._row = tk.Frame(self, bg=self._bg, cursor="hand2")
        self._row.pack(side="top", padx=int(6 * CS), pady=(int(4 * CS), int(3 * CS)))
        self._icon = tk.Label(self._row, bg=self._bg, cursor="hand2")
        self._icon.pack(side="left", padx=(0, int(5 * CS)))
        self._lbl = tk.Label(self._row, text=t("搜索", "Search"), bg=self._bg, fg=pal.muted, font=dyn_font(12), cursor="hand2")
        self._lbl.pack(side="left")
        self._bar = tk.Frame(self, bg=self._bg, height=1)
        self._bar.pack(side="top", fill="x", padx=int(6 * CS))
        self._paint()
        for w in (self, self._row, self._icon, self._lbl, self._bar):
            w.bind("<Enter>", lambda _e: self._on_hover(True))
            w.bind("<Leave>", lambda _e: self._on_hover(False))
            w.bind("<Button-1>", lambda _e: self._cmd() if callable(self._cmd) else None)

    def _paint(self):
        pal = _wp_theme.current_palette()
        bg = self._bg or pal.win_bg
        fg = pal.brass if self._active else (pal.ink if self._hover else lerp_color(bg, pal.ink, 0.72))
        try:
            ic = draw_minimal_icon("search", self._px, _hex2rgb(fg) + (255,))
            im = Image.new("RGBA", (self._px, self._px), _hex2rgb(bg) + (255,))
            im.alpha_composite(ic, (0, 0))
            self._photo = ImageTk.PhotoImage(im.convert("RGB"))
            for w in (self, self._row, self._icon, self._lbl):
                w.configure(bg=bg)
            self._icon.configure(image=self._photo)
            self._icon.image = self._photo
            self._lbl.configure(fg=fg)
            self._bar.configure(bg=pal.brass if self._active else (pal.border_hl if self._hover else bg))
        except tk.TclError:
            pass

    def _on_hover(self, on):
        self._hover = bool(on)
        self._paint()

    def set_active(self, on):
        if bool(on) != self._active:
            self._active = bool(on)
            self._paint()

    def set_bg(self, col_hex):
        if col_hex and col_hex != self._bg:
            self._bg = col_hex
            self._paint()

    def rescale(self, scale=None):
        npx = max(12, int(round(self._base_px * (current_win_scale() if scale is None else float(scale)))))
        if npx != self._px:
            self._px = npx
            self._paint()


def build_search_input_row(parent, host, pal, font_px, icon_base_px, line_pady):
    """构建带左侧放大镜微图标、自动浮现 × 清除钮与 1px 呼吸底线的雅致搜索输入区。"""
    row = tk.Frame(parent, bg=pal.win_bg)
    row.pack(fill="x", pady=(0, int(6 * CS)))
    host._search_row = row

    st_ic = {"focused": False, "bg": pal.win_bg, "sc": current_win_scale(), "photo": None}
    icon_lbl = tk.Label(row, bg=pal.win_bg, cursor="hand2")
    icon_lbl.pack(side="left", padx=(0, int(10 * CS)))
    icon_lbl.bind("<Button-1>", lambda _e: host._focus_search())
    host._search_icon_lbl = icon_lbl

    def _paint_icon(focused=None, bg=None, scale=None):
        if focused is not None: st_ic["focused"] = bool(focused)
        if bg is not None: st_ic["bg"] = bg
        if scale is not None: st_ic["sc"] = float(scale)
        p = _wp_theme.current_palette()
        c_bg = st_ic["bg"] or p.win_bg
        c_fg = p.brass if st_ic["focused"] else lerp_color(c_bg, p.ink, 0.62)
        px = max(14, int(round(icon_base_px * st_ic["sc"])))
        try:
            if not icon_lbl.winfo_exists():
                return
            ic = draw_minimal_icon("search", px, _hex2rgb(c_fg) + (255,))
            im = Image.new("RGBA", (px, px), _hex2rgb(c_bg) + (255,))
            im.alpha_composite(ic, (0, 0))
            st_ic["photo"] = ImageTk.PhotoImage(im.convert("RGB"))
            icon_lbl.configure(bg=c_bg, image=st_ic["photo"])
            icon_lbl.image = st_ic["photo"]
            paint_author()
        except tk.TclError:
            pass

    host._paint_search_icon = _paint_icon

    entry = host.q_entry = tk.Entry(
        row, textvariable=host.q_var, bd=0, bg=pal.win_bg, fg=pal.ink,
        insertbackground=pal.brass, font=dyn_font(font_px), highlightthickness=0,
    )
    entry.pack(side="left", fill="x", expand=True)
    def hint_label(text, size, fade):
        lbl = tk.Label(row, text=text, bg=pal.win_bg, fg=lerp_color(pal.muted, pal.win_bg, fade),
                       font=dyn_font(size), bd=0, padx=0, pady=0, anchor="w", cursor="xterm")
        lbl.bind("<Button-1>", lambda _e: host._focus_search())
        return lbl
    ghost = host._search_quote_lbl = hint_label(q_placeholder(), font_px, 0.13)
    author = host._search_author_lbl = hint_label(t("— 莎士比亚", "— William Shakespeare"), 11, 0.16)
    def paint_author(_e=None):
        """空输入时用引文浮层（不写入 q_var）；窄窗保留光标及真实输入空间。"""
        try:
            raw, width = host.q_var.get(), entry.winfo_width()
            inset = max(4, int(6 * CS)) if not raw else 0
            quote_w = dyn_font(font_px).measure(q_placeholder())
            if not raw and width > inset:
                ghost.place(in_=entry, x=inset, rely=0.5, anchor="w", width=min(quote_w + 2, width - inset))
                ghost.lift()
            else:
                ghost.place_forget()
            x = inset + quote_w + int(12 * CS)
            if (not raw or (getattr(host, "_ph_active", False) and raw == q_placeholder())) and x + author.winfo_reqwidth() + int(4 * CS) <= width:
                author.place(in_=entry, x=x, rely=0.5, anchor="w")
                author.lift()
            else:
                author.place_forget()
        except tk.TclError:
            pass
    host._paint_search_author = paint_author
    entry.bind("<Configure>", paint_author, add="+")
    _paint_icon()

    st_cl = {"hover": False, "bg": pal.win_bg, "sc": current_win_scale(), "photo": None}
    clr_lbl = tk.Label(row, bg=pal.win_bg, cursor="hand2", padx=int(4 * CS), pady=int(2 * CS))
    host._search_clear_btn = clr_lbl

    def _paint_clr(hover=None, bg=None, scale=None):
        if hover is not None: st_cl["hover"] = bool(hover)
        if bg is not None: st_cl["bg"] = bg
        if scale is not None: st_cl["sc"] = float(scale)
        p = _wp_theme.current_palette()
        c_bg = st_cl["bg"] or p.win_bg
        c_fg = p.ink if st_cl["hover"] else lerp_color(c_bg, p.ink, 0.52)
        px = max(12, int(round(max(13, int(14 * CS)) * st_cl["sc"])))
        try:
            if not clr_lbl.winfo_exists():
                return
            ic = draw_minimal_icon("close", px, _hex2rgb(c_fg) + (255,))
            im = Image.new("RGBA", (px, px), _hex2rgb(c_bg) + (255,))
            im.alpha_composite(ic, (0, 0))
            st_cl["photo"] = ImageTk.PhotoImage(im.convert("RGB"))
            clr_lbl.configure(bg=c_bg, image=st_cl["photo"])
            clr_lbl.image = st_cl["photo"]
        except tk.TclError:
            pass

    host._paint_search_clear = _paint_clr
    _paint_clr()
    clr_lbl.bind("<Enter>", lambda _e: _paint_clr(hover=True))
    clr_lbl.bind("<Leave>", lambda _e: _paint_clr(hover=False))
    clr_lbl.bind("<Button-1>", lambda _e: host._search_ctrl.clear_search())

    underline = tk.Frame(parent, bg=pal.border_hl, height=1)
    underline.pack(fill="x", pady=(0, line_pady))
    host._search_underline = underline


class _MicroChip(tk.Frame):
    """无框纯文字微词筛选控件：激活态文字转主墨色并亮起底部 3px 黄铜圆点。"""

    def __init__(self, master, text, command, active=False, bg=None):
        pal = _wp_theme.current_palette()
        self._bg = pal.win_bg if bg is None else bg
        super().__init__(master, bg=self._bg, cursor="hand2")
        self._cmd = command
        self._active = bool(active)
        self._hover = False
        self._lbl = tk.Label(
            self, text=text, bg=self._bg,
            fg=pal.ink if self._active else pal.muted,
            font=dyn_font(13), cursor="hand2",
        )
        self._lbl.pack(side="top", padx=int(2 * CS))
        dot_h = max(4, int(5 * CS))
        self._dot_cv = tk.Canvas(
            self, width=max(10, int(12 * CS)), height=dot_h,
            bg=self._bg, highlightthickness=0, bd=0, cursor="hand2",
        )
        self._dot_cv.pack(side="top")
        self._paint()
        for w in (self, self._lbl, self._dot_cv):
            w.bind("<Enter>", lambda _e: self._on_hover(True))
            w.bind("<Leave>", lambda _e: self._on_hover(False))
            w.bind("<Button-1>", self._on_click)

    def _paint(self):
        pal = _wp_theme.current_palette()
        bg = self._bg or pal.win_bg
        try:
            self.configure(bg=bg)
            fg = pal.ink if (self._active or self._hover) else pal.muted
            self._lbl.configure(bg=bg, fg=fg)
            self._dot_cv.configure(bg=bg)
            self._dot_cv.delete("all")
            if self._active:
                w = int(self._dot_cv.cget("width"))
                h = int(self._dot_cv.cget("height"))
                r = max(1.5, 1.5 * CS)
                cx, cy = w / 2.0, h / 2.0
                self._dot_cv.create_oval(
                    cx - r, cy - r, cx + r, cy + r,
                    fill=pal.brass, outline="",
                )
        except tk.TclError:
            pass

    def set_bg(self, col_hex):
        if not col_hex or col_hex == self._bg:
            return
        self._bg = col_hex
        self._paint()

    def _on_hover(self, on):
        self._hover = on
        self._paint()

    def _on_click(self, _e=None):
        if self._cmd:
            self._cmd()

    def set_active(self, on):
        on = bool(on)
        if on != self._active:
            self._active = on
            self._paint()


class SearchController:
    """管理无框微词筛选、搜索框占位符、搜索历史浮层与快捷键路由。"""

    MOOD_CHIPS = (("all", "全部"), ("山岳", "山川"), ("海洋", "暮海"), ("雾林", "雾林"), ("夜空", "星河"))
    SOURCE_CHIPS = (("b", "Bing"), ("p", "Picsum"), ("k", "SkyPixel"), ("l", "本地"), ("x", "Pexels"), ("n", "Unsplash"))
    CHIP_DEFS = MOOD_CHIPS + SOURCE_CHIPS
    CHIP_QUERY = {
        "山岳": "山", "山川": "山", "海洋": "海", "暮海": "海",
        "雾林": "森林", "极简": "极简", "夜空": "星空", "星河": "星空",
    }
    _CHIP_EN = {"all": "All", "山岳": "Mountains", "海洋": "Ocean", "雾林": "Forest", "夜空": "Night Sky", "l": "Local"}
    Q_PLACEHOLDER = Q_PLACEHOLDER_ZH
    SEARCH_HIST_MAX = 10

    def __init__(self, app):
        self.app = app
        self._chip_widgets = {}
        self._ph_active = self._search_focused = False
        self._q_hist_win = self._search_back_lbl = self._sep_lbl = self._ambient_bg = None

    def reset_ui_refs(self):
        """换肤或界面重建时清理旧控件引用并关闭历史浮层。"""
        self.q_hist_hide()
        self._chip_widgets = {}
        self._ph_active = self._search_focused = False
        self._search_back_lbl = self._sep_lbl = self._ambient_bg = None

    def build_chips(self):
        """构建无框纯文字微词筛选行（意境词 · 图源词）。"""
        app = self.app
        pal = _wp_theme.current_palette()
        bg = self._ambient_bg if (pal.is_dark and self._ambient_bg) else pal.win_bg
        for w in app.chips_row.winfo_children():
            w.destroy()
        self._chip_widgets = {}
        self._search_back_lbl = None
        cur_filter = getattr(app, "_src_filter", "all")

        def _add_group(defs):
            for key, text in defs:
                cmd = (lambda k=key: self.chip_search(k)) if key in self.CHIP_QUERY else (lambda k=key: app._set_src_filter(k))
                chip = _MicroChip(app.chips_row, t(text, self._CHIP_EN.get(key, text)), cmd, active=(key == cur_filter), bg=bg)
                chip.pack(side="left", padx=(0, int(14 * CS)))
                self._chip_widgets[key] = chip

        _add_group(self.MOOD_CHIPS)
        self._sep_lbl = tk.Label(app.chips_row, text="·", bg=bg, fg=pal.faint, font=dyn_font(13))
        self._sep_lbl.pack(side="left", padx=(0, int(14 * CS)), pady=(0, int(5 * CS)))
        _add_group(self.SOURCE_CHIPS)

        back = tk.Label(app.chips_row, text=t("← 返回全部", "← Back to All"), bg=bg, fg=pal.muted, font=dyn_font(13), cursor="hand2")
        back.bind("<Enter>", lambda _e: back.configure(fg=_wp_theme.current_palette().ink))
        back.bind("<Leave>", lambda _e: back.configure(fg=_wp_theme.current_palette().muted))
        back.bind("<Button-1>", lambda _e: app._exit_search_mode())
        self._search_back_lbl = back
        if getattr(app, "_searching", False):
            back.pack(side="right", pady=(0, int(5 * CS)))

        app._chip_widgets = self._chip_widgets

    def paint_chips(self):
        app = self.app
        reset_status = getattr(app, "_set_parchment_search_status", None)
        if callable(reset_status):
            reset_status("")
        cur_filter = getattr(app, "_src_filter", "all")
        for key, chip in self._chip_widgets.items():
            chip.set_active(key == cur_filter)
        back = self._search_back_lbl
        if back is not None:
            try:
                if back.winfo_exists():
                    if getattr(app, "_searching", False):
                        back.pack(side="right", pady=(0, int(5 * CS)))
                    else:
                        back.pack_forget()
            except tk.TclError:
                pass

    def chip_search(self, chip_key):
        app = self.app
        self.ph_off()
        app.q_var.set(self.CHIP_QUERY.get(chip_key, chip_key))
        app.do_search(chip_key)

    def _set_search_focus_style(self, focused):
        """同步搜索栏 1px 呼吸底线与左侧放大镜微图标焦点高亮色（黄铜 ⇄ 柔和边界）。"""
        self._search_focused = bool(focused)
        app = self.app
        pal = _wp_theme.current_palette()
        line = getattr(app, "_search_underline", None)
        if line is not None:
            try:
                if line.winfo_exists():
                    c_tgt = pal.brass if self._search_focused else pal.border_hl
                    c_cur = str(line.cget("bg") or pal.border_hl)
                    anim = _wp_util.ANIM
                    if anim is None or c_cur.lower() == c_tgt.lower():
                        line.configure(bg=c_tgt)
                    else:
                        anim.to(
                            ("search_line", id(line)), 0.16,
                            lambda e, _l=line, _a=c_cur, _b=c_tgt: _l.configure(bg=lerp_color(_a, _b, e)),
                            ease="out_cubic",
                        )
            except tk.TclError:
                pass
        paint_icon = getattr(app, "_paint_search_icon", None)
        if callable(paint_icon):
            paint_icon(focused=self._search_focused)

    def sync_clear_btn(self):
        """根据输入框是否存在真实内容自动浮现或隐藏右侧轻巧 × 清除按钮。"""
        app = self.app
        btn = getattr(app, "_search_clear_btn", None)
        if btn is None:
            return
        try:
            if not btn.winfo_exists():
                return
            raw = str(app.q_var.get() or "") if getattr(app, "q_var", None) is not None else ""
            has_text = (not self._ph_active) and bool(raw.strip()) and (not is_placeholder_text(raw)) and (raw != self.Q_PLACEHOLDER)
            if has_text:
                if btn.winfo_manager() != "pack":
                    btn.pack(side="right", padx=(int(6 * CS), 0))
            elif btn.winfo_manager():
                btn.pack_forget()
            paint_author = getattr(app, "_paint_search_author", None)
            if callable(paint_author):
                paint_author()
        except tk.TclError:
            pass

    def clear_search(self):
        """点击右侧 × 清除输入；若正处于搜索结果态则退出搜索并恢复融合列表。"""
        app = self.app
        self.q_hist_hide()
        if getattr(app, "_searching", False):
            app._exit_search_mode()
            self.sync_clear_btn()
            return
        self._ph_active = False
        app._ph_active = False
        if getattr(app, "q_var", None) is not None:
            app.q_var.set("")
        try:
            app.q_entry.configure(fg=_wp_theme.current_palette().ink)
            app.q_entry.focus_set()
        except tk.TclError:
            pass
        self.sync_clear_btn()

    def set_search_ambient_bg(self, col_hex):
        """将黑胶展开搜索栏及微词行背景色与当前微环境呼吸底光无缝对齐。"""
        if not col_hex:
            return
        self._ambient_bg = col_hex
        app = self.app
        sbar = getattr(app, "_vinyl_search_bar", None)
        if sbar is None:
            return
        for w in (
            sbar,
            getattr(app, "_search_row", None),
            getattr(app, "q_entry", None),
            getattr(app, "_search_quote_lbl", None), getattr(app, "_search_author_lbl", None),
            getattr(app, "chips_row", None),
            self._sep_lbl,
            self._search_back_lbl,
        ):
            if w is not None:
                try:
                    if w.winfo_exists():
                        w.configure(bg=col_hex)
                except tk.TclError:
                    pass
        for chip in self._chip_widgets.values():
            chip.set_bg(col_hex)
        for fn_name in ("_paint_search_icon", "_paint_search_clear"):
            fn = getattr(app, fn_name, None)
            if callable(fn):
                fn(bg=col_hex)

    def _release_entry_focus(self):
        """搜索框持焦时将焦点归还主窗，防止退出/隐藏搜索后键入拼入占位符或阻塞全局快捷键。"""
        app = self.app
        try:
            qe = getattr(app, "q_entry", None)
            if qe is None:
                return
            cur = app.root.focus_get()
            if cur is qe or (cur is None and app.root.focus_lastfor() is qe):
                app.root.focus_set()
        except Exception:
            pass

    def ph_on(self):
        app = self.app
        self._release_entry_focus()
        ph = q_placeholder()
        if self._ph_active:
            qv = getattr(app, "q_var", None)
            if qv is not None and qv.get() != ph:
                qv.set(ph)
            self.sync_clear_btn()
            return
        self._ph_active = True
        app._ph_active = True
        qv = getattr(app, "q_var", None)
        if qv is not None:
            qv.set(ph)
        qe = getattr(app, "q_entry", None)
        if qe is not None:
            pal = _wp_theme.current_palette()
            _quiet(qe.configure, fg=lerp_color(pal.muted, pal.win_bg, 0.13))
        self.sync_clear_btn()

    def ph_off(self):
        app = self.app
        qv = getattr(app, "q_var", None)
        if (not self._ph_active and not getattr(app, "_ph_active", False)
                and not is_placeholder_text(_quiet(qv.get) if qv is not None else None)):
            self.sync_clear_btn()
            return
        self._ph_active = False
        app._ph_active = False
        if qv is not None:
            qv.set("")
        qe = getattr(app, "q_entry", None)
        if qe is not None:
            _quiet(qe.configure, fg=_wp_theme.current_palette().ink)
        self.sync_clear_btn()

    def q_focus_in(self, _e=None):
        self.ph_off()
        self._set_search_focus_style(True)
        if not self.app.q_var.get().strip():
            self.q_hist_show()

    def q_focus_out(self, _e=None):
        app = self.app
        self._set_search_focus_style(False)
        if not app.q_var.get().strip():
            self.ph_on()
        else:
            self.sync_clear_btn()

        def _maybe_close():
            try:
                win = self._q_hist_win
                if win is None or not win.winfo_exists():
                    return
                focus_widget = app.root.focus_displayof()
                if focus_widget is app.q_entry or self.hist_widget_inside(focus_widget):
                    return
            except Exception:
                pass
            self.q_hist_hide()

        try:
            app.root.after(140, _maybe_close)
        except tk.TclError:
            pass

    def hist_widget_inside(self, widget):
        win = self._q_hist_win
        if win is None:
            return False
        w = widget
        while w is not None:
            if w is win:
                return True
            try:
                w = w.master
            except Exception:
                return False
        return False

    def record_search_history(self, q):
        if not q or not str(q).strip() or is_placeholder_text(str(q).strip()):
            return
        q = str(q).strip()
        hist = self.app.st.setdefault("search_history", [])
        if not isinstance(hist, list):
            self.app.st["search_history"] = hist = []
        while q in hist:
            hist.remove(q)
        hist.insert(0, q)
        del hist[self.SEARCH_HIST_MAX:]

    def q_hist_show(self):
        app = self.app
        pal = _wp_theme.current_palette()
        self.q_hist_hide()
        hist = app.st.get("search_history") or []
        if not hist:
            return
        try:
            app.q_entry.update_idletasks()
        except tk.TclError:
            pass
        x = app.q_entry.winfo_rootx()
        y = app.q_entry.winfo_rooty() + app.q_entry.winfo_height() + 2
        win = tk.Toplevel(app.root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.update_idletasks()
        if IS_WIN:
            try:
                hwnd, u = _toplevel_hwnd(win), ctypes.windll.user32
                u.GetWindowLongW.restype, u.GetWindowLongW.argtypes = ctypes.c_long, [ctypes.wintypes.HWND, ctypes.c_int]
                u.SetWindowLongW.restype, u.SetWindowLongW.argtypes = ctypes.c_long, [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
                u.SetWindowPos.restype = ctypes.wintypes.BOOL
                u.SetWindowPos.argtypes = [
                    ctypes.wintypes.HWND, ctypes.wintypes.HWND,
                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
                ]
                ex = u.GetWindowLongW(hwnd, -20)
                u.SetWindowLongW(hwnd, -20, (ex | 0x08000000 | 0x00000080) & ~0x00040000)
                u.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020)
            except Exception:
                pass
        w = max(app.q_entry.winfo_width(), 220)
        sc_now = current_win_scale()
        hdr_h = int(26 * CS * sc_now)
        row_h = int(30 * CS * sc_now)
        win.geometry(f"{w}x{hdr_h + row_h * min(len(hist), 8)}+{x}+{y}")
        win.configure(bg=pal.card_bg, highlightthickness=1,
                      highlightbackground=pal.hairline)
        self._q_hist_win = win
        app._q_hist_win = win
        # 顶栏采用非 Frame 的 Label，保持 history 行均为独立 tk.Frame（兼容 UF8 行数断言）
        hdr_lbl = tk.Label(
            win, text=t("最近搜索", "Recent Searches"), anchor="w",
            bg=pal.card_bg, fg=pal.muted, font=dyn_font(11), padx=12, pady=4,
        )
        hdr_lbl.pack(fill="x")

        def _clear_hist(_e=None):
            app.st["search_history"] = []
            if hasattr(app, "save"):
                app.save()
            self.q_hist_hide()

        clr_lbl = tk.Label(
            win, text=t("清除", "Clear"), bg=pal.card_bg, fg=pal.muted,
            font=dyn_font(11), padx=6, pady=3, cursor="hand2",
        )
        clr_lbl.place(relx=1.0, x=-int(8 * CS), y=int(1 * CS), anchor="ne")
        clr_lbl.bind("<Enter>", lambda _e: _quiet(clr_lbl.configure, fg=_wp_theme.current_palette().ink))
        clr_lbl.bind("<Leave>", lambda _e: _quiet(clr_lbl.configure, fg=_wp_theme.current_palette().muted))
        clr_lbl.bind("<ButtonPress-1>", _clear_hist)
        for q in hist[:8]:
            row = tk.Frame(win, bg=pal.card_bg, cursor="hand2")
            row.pack(fill="x")
            lbl = tk.Label(row, text=q, anchor="w", bg=pal.card_bg, fg=pal.ink,
                           font=dyn_font(13), padx=12, pady=5)
            lbl.pack(fill="x")

            def _hover(row=row, lbl=lbl, on=True):
                p = _wp_theme.current_palette()
                bg = p.elevated if on else p.card_bg
                row.configure(bg=bg)
                lbl.configure(bg=bg)

            def _pick(q=q):
                self.ph_off()
                self.q_hist_hide()
                app.q_var.set(q)
                app.do_search()

            lbl.bind("<Enter>", lambda _e, h=_hover: h(on=True))
            lbl.bind("<Leave>", lambda _e, h=_hover: h(on=False))
            lbl.bind("<ButtonPress-1>", lambda _e, p=_pick: p())
            row.bind("<ButtonPress-1>", lambda _e, p=_pick: p())
        win.bind("<Leave>", lambda _e: None)

    def q_hist_hide(self):
        app = self.app
        win = self._q_hist_win or getattr(app, "_q_hist_win", None)
        if win is not None and _quiet(win.winfo_exists):
            _quiet(win.destroy)
        self._q_hist_win = app._q_hist_win = None

    def focus_search(self):
        app = self.app
        if _host_scheme(app) == "vinyl":
            toggle = getattr(app, "_toggle_vinyl_search", None)
            if callable(toggle) and (not getattr(app, "_vinyl_search_open", False) or getattr(app, "_tab", "mix") != "mix"):
                toggle(force=True)
        elif getattr(app, "_tab", "mix") != "mix":
            app.switch_tab("mix")
            _quiet(app.root.update_idletasks)
        self.ph_off()
        _quiet(app.q_entry.focus_set)
        if not app.q_var.get().strip():
            self.q_hist_show()

    def apply_tab_chrome(self, key):
        """按当前双生方案与页签切换顶栏、搜索区、主舞台与功能子页可见性。"""
        app = self.app
        scheme = _host_scheme(app)
        for k, it in getattr(app, "nav_items", {}).items():
            try:
                it.set_active(k == key)
            except Exception:
                pass

        back_btn = getattr(app, "_back_wall_btn", None)
        if back_btn is not None:
            _quiet(back_btn.pack, side="left", padx=(int(18 * CS), 0)) if key != "mix" else _quiet(back_btn.pack_forget)

        pages = {k: getattr(app, f"page_{k}", None) for k in ("rotate", "settings", "about")}
        in_gallery = key in ("mix", "gallery")
        for p in pages.values():
            if p is not None:
                _quiet(p.pack_forget)

        if in_gallery:
            app.gallery.pack(fill="both", expand=True)
            app.func_wrap.pack_forget()
        else:
            app.gallery.pack_forget()
            app.func_wrap.pack(fill="both", expand=True)
            _quiet(app.func_canvas.yview_moveto, 0)
            app._func_scroll_target = None

        # 羊皮纸与黑胶方案均默认隐藏旧横幅与分页条
        for attr in ("hero_wrap", "pager_wrap", "search_hint_row"):
            w = getattr(app, attr, None)
            if w is not None:
                _quiet(w.pack_forget)

        vinyl_stage = getattr(app, "_vinyl_stage", None)
        grid_wrap = getattr(app, "_grid_wrap", None)
        main_padx = int(38 * CS) if scheme == "parchment" else int(42 * CS)
        _before = lambda w: ({"before": w} if (w is not None and _quiet(w.winfo_manager) == "pack") else {})

        if scheme == "vinyl":
            cap_bar = getattr(app, "_parchment_caption_bar", None)
            if cap_bar is not None:
                _quiet(cap_bar.pack_forget)
            if key != "mix" and getattr(app, "_vinyl_search_open", False):
                app._vinyl_search_open = False
            trig = getattr(app, "_vinyl_search_trigger", None)
            if trig is not None and hasattr(trig, "set_active"):
                _quiet(trig.set_active, bool(key == "mix" and getattr(app, "_vinyl_search_open", False)))
            if grid_wrap is not None:
                _quiet(grid_wrap.pack_forget)
            if vinyl_stage is not None and in_gallery:
                _quiet(vinyl_stage.pack, fill="both", expand=True)
            search_bar = getattr(app, "_vinyl_search_bar", None)
            if search_bar is not None:
                if key == "mix" and getattr(app, "_vinyl_search_open", False):
                    _quiet(search_bar.pack, side="top", fill="x", padx=main_padx,
                           pady=(int(6 * CS), int(10 * CS)), **_before(vinyl_stage))
                else:
                    _quiet(search_bar.pack_forget)
                    self.q_hist_hide()
                    self._release_entry_focus()
            tb = getattr(app, "_gallery_toolbar", None)
            if tb is not None:
                if key == "gallery" and vinyl_stage is not None:
                    _quiet(tb.pack, side="top", fill="x", padx=main_padx,
                           pady=(int(4 * CS), int(8 * CS)), **_before(vinyl_stage))
                    app._refresh_gallery_toolbar()
                else:
                    _quiet(tb.pack_forget)
            vctrl = getattr(app, "_vinyl_ctrl", None)
            if vctrl is not None and hasattr(vctrl, "sync_shell_ambient"):
                vctrl.sync_shell_ambient(tab=key)
        else:
            if vinyl_stage is not None:
                _quiet(vinyl_stage.pack_forget)
            gw = int(_quiet(app.gallery.winfo_width) or 0)
            cur_px = max(int(36 * CS), min(int(88 * CS), int(gw * 0.042))) if gw >= 200 else main_padx
            hdr_mix = getattr(app, "_parchment_search_box", None)
            hdr_gal = getattr(app, "_parchment_gallery_hdr", None)
            cap_bar = getattr(app, "_parchment_caption_bar", None)
            tb = getattr(app, "_gallery_toolbar", None)

            # 先挂载顶部固定栏，再挂载底部 expand 照片墙，175% DPI 切页永不丢搜索栏
            if hdr_mix is not None:
                if key == "mix":
                    _quiet(hdr_mix.pack, side="top", fill="x", padx=cur_px,
                           pady=(int(8 * CS), int(6 * CS)), **_before(grid_wrap))
                else:
                    _quiet(hdr_mix.pack_forget)
                    self.q_hist_hide()
                    self._release_entry_focus()
            if hdr_gal is not None:
                if key == "gallery":
                    _quiet(hdr_gal.pack, side="top", fill="x", padx=cur_px,
                           pady=(int(14 * CS), int(10 * CS)), **_before(grid_wrap))
                else:
                    _quiet(hdr_gal.pack_forget)
            if tb is not None:
                if key == "gallery":
                    _quiet(tb.pack, side="top", fill="x", padx=cur_px,
                           pady=(0, int(6 * CS)), **_before(grid_wrap))
                    app._refresh_gallery_toolbar()
                else:
                    _quiet(tb.pack_forget)
            if cap_bar is not None:
                if in_gallery:
                    _quiet(cap_bar.pack, side="top", fill="x", padx=cur_px,
                           pady=(0, int(8 * CS)), **_before(grid_wrap))
                else:
                    _quiet(cap_bar.pack_forget)
            if grid_wrap is not None and in_gallery:
                _quiet(grid_wrap.pack, side="top", fill="both", expand=True,
                       padx=(max(0, cur_px - CARD_PAD), max(0, int(10 * CS) - CARD_PAD)),
                       pady=(0, int(8 * CS)))
            # 双重兜底：确保 mix 页 _parchment_search_box 稳居 app.gallery 最顶部、短语条与照片墙正上方
            if key == "mix" and hdr_mix is not None and grid_wrap is not None:
                slaves = list(_quiet(app.gallery.pack_slaves) or ())
                if hdr_mix not in slaves or (grid_wrap in slaves and slaves.index(hdr_mix) > slaves.index(grid_wrap)):
                    _quiet(hdr_mix.pack_forget)
                    _quiet(hdr_mix.pack, side="top", fill="x", padx=cur_px,
                           pady=(int(8 * CS), int(6 * CS)), before=grid_wrap)
                if cap_bar is not None:
                    slaves = list(_quiet(app.gallery.pack_slaves) or ())
                    if cap_bar not in slaves or (grid_wrap in slaves and slaves.index(cap_bar) > slaves.index(grid_wrap)):
                        _quiet(cap_bar.pack_forget)
                        _quiet(cap_bar.pack, side="top", fill="x", padx=cur_px,
                               pady=(0, int(8 * CS)), before=grid_wrap)
            if app.page_title is not None:
                _quiet(app.page_title.configure,
                       text=(t("私藏灵感", "Archive") if key == "gallery" else t("全部壁纸", "All Wallpapers")))
        self.sync_clear_btn()

        self.paint_chips()
        if key in pages and pages[key] is not None:
            pages[key].pack(fill="both", expand=True)
        if hasattr(app, "_hero_timer_reset"):
            app._hero_timer_reset()

    def on_kb(self, e):
        app = self.app
        if app._lb_open:
            return "break"
        w = app.root.focus_get()
        if w is not None:
            try:
                if w.winfo_toplevel() is not app.root:
                    return None
            except Exception:
                pass
        in_entry = (w is not None and isinstance(w, (tk.Entry, tk.Text, tk.Spinbox, ttk.Entry, ttk.Combobox)))
        seq = e.keysym
        if seq == "Escape":
            win = self._q_hist_win
            if win is not None and _quiet(win.winfo_exists):
                app._q_hist_hide()
                _quiet(app.q_entry.focus_set)
                return "break"
            if app._searching:
                self._release_entry_focus()
                app._exit_search_mode()
                if getattr(app, "_vinyl_search_open", False):
                    toggle = getattr(app, "_toggle_vinyl_search", None)
                    if callable(toggle):
                        toggle(False)
                return "break"
            if getattr(app, "_vinyl_search_open", False):
                self._release_entry_focus()
                toggle = getattr(app, "_toggle_vinyl_search", None)
                if callable(toggle):
                    toggle(False)
            return "break"
        if in_entry:
            return None
        if seq == "slash" or (seq in ("k", "K") and (e.state & 0x4)):
            app._focus_search()
            return "break"
        if seq in ("r", "R"):
            if app._tab in ("mix", "gallery"):
                app.shuffle_batch()
                return "break"
            return None
        if seq in ("g", "G"):
            app.switch_tab("gallery")
            return "break"
        if seq in ("Left", "Right") and (e.state & 0x4):
            app._kb_nav_step(-1 if seq == "Left" else 1)
            return "break"
        if seq in ("Left", "Right") and _host_scheme(app) == "vinyl" and app._tab in ("mix", "gallery"):
            vctrl = getattr(app, "_vinyl_ctrl", None)
            if vctrl is not None:
                vctrl.step(-1 if seq == "Left" else 1)
                return "break"
        return None

    def kb_nav_step(self, d):
        app = self.app
        keys = list(app.nav_items.keys())
        if not keys:
            return
        try:
            i = keys.index(app._tab)
        except ValueError:
            i = 0
        app.switch_tab(keys[(i + d) % len(keys)])

    def switch_tab(self, key):
        app = self.app
        if key != app._tab:
            app._searching = False
        app._tab = key
        if key == "mix":
            app._searching = False
            app._theme_chip = None
            app._search_page = 1
            app._src_filter = "all"
            self.ph_on()
            app._paint_chips()
            app._apply_tab_chrome("mix")
            app._spawn_load_page()
            return
        app._apply_tab_chrome(key)
        if key == "gallery":
            app._src_filter = "all"
            app._theme_chip = None
            app._paint_chips()
            app._bump_load_req()
            app._show_gallery(rescan=True)
        elif key == "rotate" and app._pump_job is None and not app._quitting:
            try:
                app._pump_job = app.root.after(1000, app._pump_ui)
            except Exception:
                pass

    def do_search(self, theme_chip=None):
        app = self.app
        try:
            q = str(app.q_var.get() or "").strip()
        except Exception:
            q = ""
        if self._ph_active or not q or is_placeholder_text(q) or q == self.Q_PLACEHOLDER:
            return
        app._ph_off()
        app._theme_chip = theme_chip
        if theme_chip:
            app._src_filter = theme_chip
            app._paint_chips()
        else:
            app._record_search_history(q)
            if app._src_filter in self.CHIP_QUERY:
                app._src_filter = "all"
                app._paint_chips()
        app.st["last_query"] = q
        saved = app.save()
        app._search_q = q
        app._search_page = 1
        if app._tab != "mix":
            app._tab = "mix"
        app._searching = True
        app._apply_tab_chrome("mix")
        if saved is not False:
            app.status_var.set(t("搜索「{q}」…", 'Searching "{q}"…', q=q))
        app._spawn_load_page()
