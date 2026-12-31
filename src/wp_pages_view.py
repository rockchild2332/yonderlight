# -*- coding: utf-8 -*-
"""双生主壳装配（羊皮纸灵感墙 ⇄ 黑胶黄铜展厅）、换肤重建与无边框窗口控制器。"""
from wp_i18n import t as _trui
import tkinter as tk
import re
from tkinter import ttk
from PIL import ImageTk

from wp_const import APP_WORDMARK, APP_NAME_ZH, CS
from wp_net import log
from wp_render import make_app_icon
from wp_about_view import _build_about_page
from wp_caption_view import attach_parchment_caption
from wp_i18n import t, display_source_name
from wp_search_view import VinylSearchTrigger, build_search_input_row, is_placeholder_text
import wp_theme as _wp_theme
import wp_util as _wp_util
from wp_util import (
    CARD_PAD, RESIZE_BR, _win_minimize, _work_area,
    clear_scale_listeners, current_win_scale, dyn_font, register_scale_listener,
)
from wp_widgets import (
    FlatButton, FloatingToast, MinimalIconBtn, SlimScrollbar, _NavProxy,
)
import wp_gallery_view as _wp_gallery_view
import wp_hero_view as _wp_hero_view
import wp_sources as _wp_sources


def get_ui_scheme(host):
    """读取当前双生界面方案，由当前色板明暗派生：'vinyl'（暗黑）或 'parchment'（白色）。"""
    return "vinyl" if _wp_theme.current_palette().is_dark else "parchment"


def toggle_theme(host):
    """在白色（羊皮纸灵感墙）与暗黑（黑胶黄铜展厅）之间一键切换并持久化。"""
    pal = _wp_theme.current_palette()
    nxt = "light" if pal.is_dark else "dark"
    if hasattr(host, "set_theme_mode"):
        host.set_theme_mode(nxt)
    else:
        host.theme_mode = nxt
        host.ui_scheme = "vinyl" if nxt == "dark" else "parchment"
        if isinstance(getattr(host, "st", None), dict):
            host.st["theme_mode"] = nxt
            host.st["ui_scheme"] = host.ui_scheme
        rebuild_ui(host, nxt, force=True)
        if hasattr(host, "save"):
            host.save()


def set_ui_scheme(host, scheme, toggle_tone=False):
    """兼容旧接口：按 scheme 映射到黑白双模式（vinyl→dark, parchment→light）。"""
    target = "dark" if str(scheme or "").strip().lower() == "vinyl" else "light"
    if hasattr(host, "set_theme_mode"):
        host.set_theme_mode(target)
        return
    host.theme_mode = target
    host.ui_scheme = "vinyl" if target == "dark" else "parchment"
    if isinstance(getattr(host, "st", None), dict):
        host.st["theme_mode"] = target
        host.st["ui_scheme"] = host.ui_scheme
    rebuild_ui(host, target, force=True)
    if hasattr(host, "save"):
        host.save()


class _VinylNavTab(tk.Frame):
    """黑胶展厅眉栏宽字距纯文字导航项：激活态主墨色 + 底部 1px 黄铜细线，支持环境光同步。"""

    def __init__(self, master, text, command, active=False):
        pal = _wp_theme.current_palette()
        self._bg = pal.win_bg
        super().__init__(master, bg=self._bg, cursor="hand2")
        self._cmd, self._active, self._hover = command, bool(active), False
        self._lbl = tk.Label(
            self, text=text, bg=self._bg,
            fg=pal.ink if self._active else pal.muted,
            font=dyn_font(12), padx=int(4 * CS), pady=int(6 * CS), cursor="hand2",
        )
        self._lbl.pack(side="top")
        self._bar = tk.Frame(self, bg=pal.brass if self._active else self._bg, height=1)
        self._bar.pack(side="top", fill="x")
        for w in (self, self._lbl, self._bar):
            w.bind("<Enter>", lambda _e: self._on_hover(True))
            w.bind("<Leave>", lambda _e: self._on_hover(False))
            w.bind("<Button-1>", self._on_click)

    def _paint(self):
        pal = _wp_theme.current_palette()
        bg = self._bg or pal.win_bg
        try:
            self.configure(bg=bg)
            self._lbl.configure(bg=bg, fg=pal.ink if (self._active or self._hover) else pal.muted)
            self._bar.configure(bg=pal.brass if self._active else bg)
        except tk.TclError:
            pass

    def set_bg(self, col_hex):
        if col_hex and col_hex != self._bg:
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


def _configure_ttk_styles(host, pal):
    style = ttk.Style(host.root)
    style.theme_use("clam")
    style.configure("Vertical.TScrollbar", background=pal.card_bg, troughcolor=pal.win_bg,
                    bordercolor=pal.win_bg, arrowcolor=pal.muted)
    style.map("Vertical.TScrollbar", background=[("active", pal.border_hl)])
    style.configure("TSpinbox", fieldbackground=pal.card_bg, background=pal.card_bg,
                    foreground=pal.ink, arrowcolor=pal.muted, bordercolor=pal.hairline,
                    lightcolor=pal.card_bg, darkcolor=pal.card_bg)
    style.configure("TCombobox", fieldbackground=pal.card_bg, background=pal.card_bg,
                    foreground=pal.ink, arrowcolor=pal.muted, bordercolor=pal.hairline,
                    lightcolor=pal.card_bg, darkcolor=pal.card_bg)
    style.map("TCombobox", fieldbackground=[("readonly", pal.card_bg)],
              foreground=[("readonly", pal.ink)])


def _build_win_controls(parent, host, pal):
    """在顶栏右侧放置极细窗口三键（最小化、最大化/还原、关闭）。"""
    btn_close = MinimalIconBtn(parent, "close", host.on_close, size=int(15 * CS), bg=pal.win_bg)
    btn_close.pack(side="right", padx=(int(2 * CS), int(12 * CS)))
    maxed = bool(getattr(host, "_maxed", False))
    host.max_btn = MinimalIconBtn(
        parent, "restore" if maxed else "max", host.toggle_max,
        size=int(15 * CS), bg=pal.win_bg,
    )
    host.max_btn.pack(side="right", padx=int(2 * CS))
    btn_min = MinimalIconBtn(parent, "min", host.minimize_win, size=int(15 * CS), bg=pal.win_bg)
    btn_min.pack(side="right", padx=int(2 * CS))
    return [btn_close, host.max_btn, btn_min]


def _unbind_toast_trace(host):
    """安全解绑 status_var 上的旧 FloatingToast 写监听，防止换肤后重复触发或引用已销毁控件。"""
    tid = getattr(host, "_toast_trace_id", None)
    sv = getattr(host, "status_var", None)
    if tid and sv is not None:
        try:
            sv.trace_remove("write", tid)
        except Exception:
            pass
    host._toast_trace_id = None


def _unbind_q_trace(host):
    """安全解绑 q_var 上的清除按钮显隐监听，防止换肤重建泄漏 trace。"""
    tid = getattr(host, "_q_clear_trace_id", None)
    qv = getattr(host, "q_var", None)
    if tid and qv is not None:
        try:
            qv.trace_remove("write", tid)
        except Exception:
            pass
    host._q_clear_trace_id = None


def _bind_drag_bar(bar, host):
    def _bind_tree(w):
        if getattr(w, "_no_drag", False) or isinstance(
            w, (MinimalIconBtn, _VinylNavTab, VinylSearchTrigger, FlatButton, tk.Entry)
        ):
            return
        w.bind("<Button-1>", host._drag_start)
        w.bind("<B1-Motion>", host._drag_move)
        w.bind("<Double-Button-1>", lambda _e: host.toggle_max())
        for c in w.winfo_children():
            _bind_tree(c)

    _bind_tree(bar)


def _build_parchment_search_status(host, pal):
    """常规图源计数/加载状态内联展示，重要通知仍走原 Toast。"""
    row, entry = host._search_row, host.q_entry
    label = tk.Label(row, bg=pal.win_bg, fg=_wp_theme.lerp_color(pal.muted, pal.win_bg, 0.12),
                     font=dyn_font(12), bd=0, padx=0, pady=0)
    host._parchment_search_status = label
    state = ["", ""]

    def paint(_e=None):
        width = int(row.winfo_width())
        font = dyn_font(12)
        limit = int(width * 0.36) - int(16 * CS)
        text = next((v for v in state if v and font.measure(v) <= limit), "")
        if text:
            label.configure(text=text)
            if label.winfo_manager() != "pack":
                label.pack(side="right", padx=(int(12 * CS), 0), before=entry)
        else:
            label.pack_forget()
            label.configure(text="")

    def update(message=None):
        if message is None:
            paint()
            return False
        state[:] = ["", ""]
        if getattr(host, "_tab", "mix") == "mix":
            key = getattr(host, "_src_filter", "all")
            raw = _wp_sources.SRC_NAMES.get(key, "")
            source = display_source_name(raw)
            names = {"多源融合", "Multi-source", "Curated mix"} if key == "all" else ({raw, source, "维基共享资源"} if key == "w" else ({raw, source} if key == "l" else set()))
            match = re.fullmatch(r"(.+) · ([0-9]+) (?:张|items|images)", message)
            if not getattr(host, "_searching", False) and match and match[1] in names:
                name = t("多源融合", "Curated mix") if key == "all" else source
                count = t("{n} 张", "{n} items", n=match[2])
                state[:] = [f"·  {name} · {count}", f"·  {count}"]
            elif (not getattr(host, "_searching", False) and
                  message in ({t("正在加载多源融合…", "Loading curated mix…")} if key == "all" else
                              {t("正在加载 {s}…", "Loading {s}…", s=raw)} if raw else set())):
                state[:] = [f"·  {message}", t("·  加载中…", "·  Loading…")]
            elif getattr(host, "_searching", False):
                src, n, page = getattr(host, "_search_src", ""), len(getattr(host, "_last_items", ())), getattr(host, "_search_page", 1)
                summary = t("{src} · {n} 张 · 第 {p} 页", "{src} · {n} items · Page {p}", src=src, n=n, p=page)
                if src and message == summary:
                    short = t("{n} 张 · 第 {p} 页", "{n} items · Page {p}", n=n, p=page)
                    state[:] = [f"·  {message}", f"·  {short}"]
        paint()
        return bool(state[0])

    host._set_parchment_search_status = update
    row.bind("<Configure>", paint, add="+")


def build_chrome_and_gallery(host):
    """按当前 ui_scheme 构建羊皮纸灵感墙或黑胶黄铜展厅主壳，返回主内容容器。"""
    pal = _wp_theme.current_palette()
    scheme = get_ui_scheme(host)
    _configure_ttk_styles(host, pal)

    host.nav_items = {}
    host._tb_icon_btns = []
    host._back_wall_btn = None
    host._parchment_search_box = None
    host._parchment_search_status = host._set_parchment_search_status = None
    host._parchment_gallery_hdr = host._parchment_caption_bar = host._parchment_caption_lbl = None
    host._set_parchment_caption = None
    host._vinyl_search_bar = None
    host._vinyl_search_trigger = None
    host._vinyl_search_open = False
    host._vinyl_stage = None
    host._vinyl_ambient_bg_widgets = []
    host._vinyl_nav_tabs = []
    host._search_row = host._search_icon_lbl = host._search_clear_btn = host._search_underline = None
    host._paint_search_icon = host._paint_search_clear = host._paint_search_author = None
    host.sidebar = None
    sc0 = current_win_scale()

    if scheme == "vinyl":
        # ── 主题 B：黑胶展厅与黄铜刻度 ──────────────────────────────
        tb = tk.Frame(host.root, bg=pal.win_bg, height=int(58 * CS * sc0))
        tb.pack(fill="x", side="top")
        tb.pack_propagate(False)
        host.titlebar = tb

        # 左侧品牌铭牌：YONDERLIGHT · 彼方
        brand = tk.Frame(tb, bg=pal.win_bg)
        brand.pack(side="left", padx=(int(24 * CS), 0))
        b1 = tk.Label(brand, text=APP_WORDMARK, bg=pal.win_bg, fg=pal.ink, font=dyn_font(13))
        b1.pack(side="left")
        b2 = tk.Label(brand, text=" · ", bg=pal.win_bg, fg=pal.brass, font=dyn_font(13))
        b2.pack(side="left")
        b3 = tk.Label(brand, text=APP_NAME_ZH, bg=pal.win_bg, fg=pal.ink, font=dyn_font(13))
        b3.pack(side="left")
        tk.Label(brand, text=t("公开版", "PUBLIC"), bg=pal.win_bg, fg=pal.muted, font=dyn_font(9)).pack(side="left", padx=(int(8 * CS), 0))

        # 右侧窗口三键 + 动作微图标 + 清晰「搜索」触发态
        host._tb_icon_btns.extend(_build_win_controls(tb, host, pal))
        tb_gap = tk.Frame(tb, bg=pal.win_bg, width=int(10 * CS))
        tb_gap.pack(side="right")
        btn_ref = MinimalIconBtn(tb, "refresh", host.shuffle_batch, bg=pal.win_bg)
        btn_ref.pack(side="right", padx=int(3 * CS))
        btn_sun = MinimalIconBtn(tb, "sun", lambda: toggle_theme(host), bg=pal.win_bg)
        btn_sun.pack(side="right", padx=int(3 * CS))

        def _toggle_vinyl_search(force=None):
            nxt = (not host._vinyl_search_open) if force is None else bool(force)
            if nxt:
                host._vinyl_search_open = True
                if getattr(host, "_tab", "mix") != "mix":
                    host.switch_tab("mix")
                else:
                    host._apply_tab_chrome(host._tab)
                try:
                    host.root.update_idletasks()
                    host._ph_off()
                    host.q_entry.focus_set()
                except Exception:
                    pass
            else:
                host._vinyl_search_open = False
                if hasattr(host, "_q_hist_hide"):
                    host._q_hist_hide()
                try:
                    qe = getattr(host, "q_entry", None)
                    cur = host.root.focus_get()
                    if qe is not None and (cur is qe or (cur is None and host.root.focus_lastfor() is qe)):
                        host.root.focus_set()
                except Exception:
                    pass
                host._apply_tab_chrome(host._tab)

        host._toggle_vinyl_search = _toggle_vinyl_search
        trig_search = VinylSearchTrigger(tb, _toggle_vinyl_search, bg=pal.win_bg)
        trig_search.pack(side="right", padx=(int(4 * CS), int(6 * CS)))
        host._vinyl_search_trigger = trig_search
        host._tb_icon_btns.extend([btn_ref, btn_sun])

        # 居中四大展厅导航
        nav_center = tk.Frame(tb, bg=pal.win_bg)
        nav_center.place(relx=0.5, rely=0.5, anchor="center")
        for key, label in (
            ("mix", t("展厅", "EXHIBITION")), ("gallery", t("馆藏", "ARCHIVE")),
            ("rotate", t("轮换", "PLAYBACK")), ("settings", t("系统", "SYSTEM")),
        ):
            it = _VinylNavTab(
                nav_center, label,
                command=(lambda k=key: host.switch_tab(k)),
                active=(getattr(host, "_tab", "mix") == key),
            )
            it.pack(side="left", padx=int(12 * CS))
            host.nav_items[key] = it
            host._vinyl_nav_tabs.append(it)
        host._vinyl_ambient_bg_widgets = [host.root, tb, brand, b1, b2, b3, tb_gap, nav_center]
        _bind_drag_bar(tb, host)
    else:
        # ── 主题 A：羊皮纸灵感墙 ───────────────────────────────────
        tb = tk.Frame(host.root, bg=pal.win_bg, height=int(50 * CS * sc0))
        tb.pack(fill="x", side="top")
        tb.pack_propagate(False)
        host.titlebar = tb

        # 羊皮纸保持安静的品牌铭牌；非 mix 页的返回按钮独立呈现。
        tk.Label(tb, text=f"{APP_WORDMARK} · {APP_NAME_ZH}  |  {t('公开版', 'PUBLIC')}", bg=pal.win_bg,
                 fg=pal.muted, font=dyn_font(11)).pack(side="left", padx=(int(24 * CS), 0))

        # 左侧轻巧返回按钮（非 mix 页显示），显式标记 _no_drag 防止被顶栏拖拽覆盖
        back_btn = tk.Label(
            tb, text=_trui("← 返回灵感墙", '← Back to Wall'), bg=pal.win_bg, fg=pal.muted,
            font=dyn_font(14), padx=int(12 * CS), pady=int(6 * CS),
            cursor="hand2",
        )
        back_btn._no_drag = True
        back_btn.bind(
            "<Enter>",
            lambda _e: back_btn.configure(
                bg=_wp_theme.current_palette().elevated,
                fg=_wp_theme.current_palette().ink,
            ),
        )
        back_btn.bind(
            "<Leave>",
            lambda _e: back_btn.configure(
                bg=_wp_theme.current_palette().win_bg,
                fg=_wp_theme.current_palette().muted,
            ),
        )
        back_btn.bind("<Button-1>", lambda _e: host.switch_tab("mix"))
        host._back_wall_btn = back_btn

        # 右侧窗口三键
        host._tb_icon_btns.extend(_build_win_controls(tb, host, pal))
        tk.Frame(tb, bg=pal.win_bg, width=int(12 * CS)).pack(side="right")

        # 右侧微图标功能组
        cur_tab = getattr(host, "_tab", "mix")
        btn_set = MinimalIconBtn(
            tb, "sliders",
            lambda: host.switch_tab("settings" if host._tab != "settings" else "mix"),
            bg=pal.win_bg, active=(cur_tab == "settings"),
        )
        btn_set.pack(side="right", padx=int(3 * CS))
        btn_rot = MinimalIconBtn(
            tb, "play_circle",
            lambda: host.switch_tab("rotate" if host._tab != "rotate" else "mix"),
            bg=pal.win_bg, active=(cur_tab == "rotate"),
        )
        btn_rot.pack(side="right", padx=int(3 * CS))
        btn_gal = MinimalIconBtn(
            tb, "heart_fill" if cur_tab == "gallery" else "heart",
            lambda: host.switch_tab("gallery" if host._tab != "gallery" else "mix"),
            bg=pal.win_bg, active=(cur_tab == "gallery"),
        )
        btn_gal.pack(side="right", padx=int(3 * CS))
        btn_ref = MinimalIconBtn(tb, "refresh", host.shuffle_batch, bg=pal.win_bg)
        btn_ref.pack(side="right", padx=int(3 * CS))
        btn_moon = MinimalIconBtn(
            tb, "moon",
            lambda: toggle_theme(host), bg=pal.win_bg,
        )
        btn_moon.pack(side="right", padx=int(3 * CS))
        host._tb_icon_btns.extend([btn_set, btn_rot, btn_gal, btn_ref, btn_moon])

        # 保持 nav_items 兼容键盘 Ctrl+←/→ 切页
        class _DummyMixNav:
            def set_active(self, _on):
                pass

        host.nav_items = {
            "mix": _DummyMixNav(),
            "gallery": btn_gal,
            "rotate": btn_rot,
            "settings": btn_set,
        }
        _bind_drag_bar(tb, host)

    host.seg = _NavProxy(host)

    main = tk.Frame(host.root, bg=pal.win_bg)
    main.pack(fill="both", expand=True)
    host.main = main

    host.gallery = tk.Frame(main, bg=pal.win_bg)
    host.gallery.pack(fill="both", expand=True)
    if scheme == "vinyl":
        host._vinyl_ambient_bg_widgets.extend([main, host.gallery])

    main_padx = int(38 * CS) if scheme == "parchment" else int(42 * CS)

    if scheme == "vinyl":
        # 黑胶眉栏下方可折叠搜索与微词条（带放大镜微图标 + × 清除钮 + 1px 黄铜呼吸底线）
        sbar = tk.Frame(host.gallery, bg=pal.win_bg)
        host._vinyl_search_bar = sbar
        build_search_input_row(sbar, host, pal, font_px=16,
                               icon_base_px=max(15, int(16 * CS)), line_pady=int(8 * CS))
        host.chips_row = tk.Frame(sbar, bg=pal.win_bg)
        host.chips_row.pack(fill="x")
        host.page_title = None
        host.undo_btn = None
    else:
        # 羊皮纸照片墙正上方雅致搜索与微词筛选区（放大镜 + 清除钮 + 1px 呼吸底线）
        sbox = tk.Frame(host.gallery, bg=pal.win_bg)
        sbox.pack(side="top", fill="x", padx=main_padx, pady=(int(8 * CS), int(10 * CS)))
        host._parchment_search_box = sbox
        build_search_input_row(sbox, host, pal, font_px=16,
                               icon_base_px=max(15, int(16 * CS)), line_pady=int(8 * CS))
        _build_parchment_search_status(host, pal)
        host.chips_row = tk.Frame(sbox, bg=pal.win_bg)
        host.chips_row.pack(fill="x")

        # 私藏灵感页头（仅 gallery 页显示）
        ghdr = tk.Frame(host.gallery, bg=pal.win_bg)
        host._parchment_gallery_hdr = ghdr
        host.page_title = tk.Label(
            ghdr, text=_trui("私藏灵感", 'Archive'), bg=pal.win_bg, fg=pal.ink, font=dyn_font(22),
        )
        host.page_title.pack(side="left")
        host.undo_btn = FlatButton(
            ghdr, text=_trui("上一张", 'Previous'), command=host.undo_wallpaper,
            bg=pal.win_bg, fg=pal.muted, hover_bg=pal.elevated,
            hover_fg=pal.ink, font=dyn_font(13), padx=10, pady=4,
        )
        host.undo_btn.pack(side="right")
        attach_parchment_caption(host)

    host.q_entry.bind("<Return>", lambda _e: host.do_search())
    host.q_entry.bind("<FocusIn>", host._q_focus_in)
    host.q_entry.bind("<FocusOut>", host._q_focus_out)
    _unbind_q_trace(host)
    qv = getattr(host, "q_var", None)
    if qv is not None and hasattr(qv, "trace_add"):
        def _on_q_write(*_args, _h=host):
            sc_ctrl = getattr(_h, "_search_ctrl", None)
            if sc_ctrl is not None and hasattr(sc_ctrl, "sync_clear_btn"):
                sc_ctrl.sync_clear_btn()

        try:
            host._q_clear_trace_id = qv.trace_add("write", _on_q_write)
        except Exception:
            host._q_clear_trace_id = None
    host._ph_active = False
    host._ph_on()
    host._build_chips()

    # 兼容外部测试访问的隐藏占位容器（不建 Canvas、不绑事件、不 pack，零开销）
    host.hero_wrap = tk.Frame(host.gallery, bg=pal.win_bg)
    host.search_hint_row = tk.Frame(host.gallery, bg=pal.win_bg)

    host._gallery_toolbar = _wp_gallery_view.GalleryToolbar(
        host.gallery,
        on_tag=host._on_gallery_tag,
        on_hidden=host._open_hidden_list,
        on_retry=host._retry_offline_pins,
    )

    # 黑胶展厅主舞台（仅暗黑黑胶方案构建，白色羊皮纸置 None 防后台预取偷跑）
    if scheme == "vinyl":
        if getattr(host, "_vinyl_ctrl", None) is None:
            host._vinyl_ctrl = _wp_hero_view.VinylShowcaseController(host)
        host._vinyl_stage = host._vinyl_ctrl.build_stage(host.gallery)
    else:
        host._vinyl_stage = None

    # 虚拟化照片墙容器
    wrap = tk.Frame(host.gallery, bg=pal.win_bg)
    host._grid_wrap = wrap
    host.canvas = tk.Canvas(wrap, bg=pal.win_bg, highlightthickness=0)
    host.vsb = SlimScrollbar(wrap, command=host.canvas.yview)
    host.canvas.configure(yscrollcommand=host.vsb.set)
    host.canvas.pack(side="left", fill="both", expand=True)
    host.vsb.pack(side="right", fill="y", padx=(2, 2))
    host.grid_frame = tk.Frame(host.canvas, bg=pal.win_bg)
    host.win = host.canvas.create_window((0, 0), window=host.grid_frame, anchor="n")
    host.grid_frame.bind("<Configure>", lambda _e: host._place_grid_window())
    host.canvas.bind("<Configure>", host._on_canvas_resize)
    host.canvas.bind("<Button-1>", host._on_canvas_jump, add="+")
    host.canvas.bind("<B1-Motion>", host._on_canvas_jump, add="+")
    host.canvas.bind_all("<MouseWheel>", host._on_wheel)

    if scheme == "vinyl" and host._vinyl_stage is not None:
        host._vinyl_stage.pack(fill="both", expand=True)
    else:
        wrap.pack(fill="both", expand=True,
                  padx=(max(0, main_padx - CARD_PAD), max(0, int(10 * CS) - CARD_PAD)),
                  pady=(0, int(8 * CS)))

        _last_parchment_w = [0]

        def _on_parchment_resize(e):
            w = int(getattr(e, "width", 0) or 0)
            if w < 100 or abs(w - _last_parchment_w[0]) < 24:
                return
            _last_parchment_w[0] = w
            px = max(int(36 * CS), min(int(88 * CS), int(w * 0.042)))
            try:
                if host._parchment_search_box is not None and host._parchment_search_box.winfo_manager():
                    host._parchment_search_box.pack_configure(padx=px)
                if host._parchment_gallery_hdr is not None and host._parchment_gallery_hdr.winfo_manager():
                    host._parchment_gallery_hdr.pack_configure(padx=px)
                if host._parchment_caption_bar is not None and host._parchment_caption_bar.winfo_manager():
                    host._parchment_caption_bar.pack_configure(padx=px)
                if wrap.winfo_manager():
                    wrap.pack_configure(padx=(max(0, px - CARD_PAD), max(0, int(10 * CS) - CARD_PAD)))
            except tk.TclError:
                pass

        host.gallery.bind("<Configure>", _on_parchment_resize, add="+")

    # ── 全窗口尺寸 / 最大化全局实时字体与顶栏图标缩放 ─────────────────
    _scale_job = [None]

    def _sync_win_scale():
        _scale_job[0] = None
        try:
            w = int(host.root.winfo_width() or 0)
            h = int(host.root.winfo_height() or 0)
            if w < 100 or h < 100:
                return
            maxed = bool(getattr(host, "_maxed", False))
            sc = _wp_util.compute_win_scale(w, h, maxed=maxed)
            _wp_util.set_window_scale(sc, host.root)
        except tk.TclError:
            pass

    def _on_main_configure(_e=None):
        if _scale_job[0] is not None:
            try:
                host.root.after_cancel(_scale_job[0])
            except Exception:
                pass
        try:
            _scale_job[0] = host.root.after(50, _sync_win_scale)
        except tk.TclError:
            _scale_job[0] = None

    def _on_ui_scale(sc):
        try:
            if tb.winfo_exists():
                tb.configure(height=int((58 if scheme == "vinyl" else 50) * CS * sc))
        except tk.TclError:
            pass
        for btn in list(getattr(host, "_tb_icon_btns", []) or []):
            try:
                if btn.winfo_exists():
                    btn.rescale(sc)
            except tk.TclError:
                pass
        trig = getattr(host, "_vinyl_search_trigger", None)
        if trig is not None:
            try:
                if trig.winfo_exists():
                    trig.rescale(sc)
            except tk.TclError:
                pass
        for fn_name in ("_paint_search_icon", "_paint_search_clear", "_paint_search_author"):
            fn = getattr(host, fn_name, None)
            if callable(fn):
                fn(scale=sc)
        inline_status = getattr(host, "_set_parchment_search_status", None)
        if callable(inline_status):
            inline_status()
        toast_w = getattr(host, "_toast", None)
        if toast_w is not None and hasattr(toast_w, "on_scale_change"):
            try:
                if toast_w.winfo_exists():
                    toast_w.on_scale_change(sc)
            except tk.TclError:
                pass

    # 独立无框真透明浮现式 Toast（顶栏正下方居中、零直角色块、启动告警自动补弹）
    _unbind_toast_trace(host)
    old_toast = getattr(host, "_toast", None)
    if old_toast is not None:
        try:
            if old_toast.winfo_exists():
                old_toast.destroy()
        except tk.TclError:
            pass
    toast = FloatingToast(main)
    host._toast = toast
    sv = getattr(host, "status_var", None)
    if sv is not None and hasattr(sv, "trace_add"):
        def _on_status_write(*_args, _t=toast, _sv=sv):
            try:
                if _t.winfo_exists():
                    message = _sv.get()
                    inline = getattr(host, "_set_parchment_search_status", None)
                    if not (callable(inline) and inline(message)):
                        _t.show(message)
            except tk.TclError:
                pass

        try:
            host._toast_trace_id = sv.trace_add("write", _on_status_write)
        except Exception:
            host._toast_trace_id = None

    host._sync_win_scale = _sync_win_scale
    main.bind("<Configure>", _on_main_configure, add="+")
    register_scale_listener(_on_ui_scale)
    return main


def rebuild_ui(host, new_theme, force=False):
    """换肤或切换黑白双生方案重建主界面控件树，保留业务状态并恢复展示。"""
    pal = _wp_theme.resolve_palette(new_theme)
    target = pal.name
    if not force and target == getattr(host, "_cur_theme", None):
        return False
    prev_pal = _wp_theme.current_palette()
    _wp_theme.apply_palette(pal)
    host.ui_scheme = pal.scheme
    if isinstance(getattr(host, "st", None), dict):
        host.st["ui_scheme"] = pal.scheme

    keep_tab = getattr(host, "_tab", "mix")
    keep_q = host.q_var.get() if getattr(host, "q_var", None) else ""
    keep_ph = bool(getattr(host, "_ph_active", False)) or is_placeholder_text(keep_q)
    keep_seen = list(getattr(host, "_seen", []) or [])
    keep_last = list(getattr(host, "_last_items", []) or [])

    if hasattr(host, "_q_hist_hide"):
        host._q_hist_hide()
    if hasattr(host, "_stop_skeleton"):
        host._stop_skeleton()
    if hasattr(host, "_release_all_cards"):
        host._release_all_cards(destroy=True)
    if getattr(host, "_grid_ctrl", None) is not None:
        host._grid_ctrl.clear_card_pool()
    if getattr(host, "_hero_ctrl", None) is not None:
        host._hero_ctrl.reset_canvas_state()
    if getattr(host, "_vinyl_ctrl", None) is not None:
        host._vinyl_ctrl.reset_state()
    if getattr(host, "_search_ctrl", None) is not None and hasattr(host._search_ctrl, "reset_ui_refs"):
        host._search_ctrl.reset_ui_refs()
    _unbind_toast_trace(host)
    _unbind_q_trace(host)
    old_toast = getattr(host, "_toast", None)
    if old_toast is not None:
        try:
            if old_toast.winfo_exists():
                old_toast.hide()
                old_toast.destroy()
        except tk.TclError:
            pass
    host._toast = None
    clear_scale_listeners()
    host._card_gen = int(getattr(host, "_card_gen", 0) or 0) + 1
    host._vis_r0 = host._vis_r1 = 0
    host._content_w = host._content_h = 0
    host._last_place = None

    try:
        host._build_tree()
    except Exception:
        _wp_theme.apply_palette(prev_pal)
        log(f"rebuild_ui fail, rolled back palette to {prev_pal.name}")
        try:
            host._build_tree()
        except Exception as e2:
            log(f"rebuild_ui rollback rebuild fail {e2}")
        raise

    host._cur_theme = target
    host.seg.set_key(keep_tab)
    host._tab = keep_tab
    host._seen = keep_seen
    host._last_items = keep_last
    _has_real_q = bool(keep_q and not keep_ph and not is_placeholder_text(keep_q))
    if _has_real_q:
        host.q_var.set(keep_q)
        host._ph_active = False
        if getattr(host, "_search_ctrl", None) is not None:
            host._search_ctrl._ph_active = False
            host._search_ctrl.sync_clear_btn()
        try:
            host.q_entry.configure(fg=_wp_theme.current_palette().ink)
        except tk.TclError:
            pass
    if target == "dark" and keep_tab == "mix" and (getattr(host, "_searching", False) or _has_real_q):
        host._vinyl_search_open = True

    if keep_tab == "mix":
        if host._last_items:
            host._apply_tab_chrome(keep_tab)
            host._render_grid(host._last_items)
        else:
            host._apply_tab_chrome(keep_tab)
            host._spawn_load_page()
    elif keep_tab == "gallery":
        host._apply_tab_chrome(keep_tab)
        host._show_gallery(rescan=True)
    else:
        host._apply_tab_chrome(keep_tab)

    if getattr(host, "anim", None) is not None:
        host.anim.resume()
    if hasattr(host, "_hero_timer_reset"):
        host._hero_timer_reset()
    name = getattr(host, "theme_mode", target)
    label = _wp_theme.THEME_MODE_LABELS.get(name, name)
    en_label = {"light": "Light · Parchment", "dark": "Dark · Vinyl"}.get(name, name)
    if getattr(host, "status_var", None) is not None:
        host.status_var.set(_trui(f"外观已切到：{label}", f"Appearance: {en_label}"))
    return True


class WindowChromeController:
    """无边框主窗口的拖拽、边缘缩放、最大化与最小化控制器（状态私有化）。"""

    def __init__(self, app):
        self.app = app
        self._drag_off = None
        self._resize_edge = ""
        self._resize_geom = None
        self._win_w0 = int(getattr(app, "_win_w0", 1180) or 1180)
        self._win_h0 = int(getattr(app, "_win_h0", 760) or 760)
        self._win_x0 = getattr(app, "_win_x0", None)
        self._win_y0 = getattr(app, "_win_y0", None)
        self._maxed = bool(getattr(app, "_maxed", False))

    def _is_maxed(self):
        return bool(self._maxed or getattr(self.app, "_maxed", False))

    def drag_start(self, e):
        app = self.app
        if self._is_maxed():
            return
        self._drag_off = (e.x_root - app.root.winfo_x(), e.y_root - app.root.winfo_y())

    def drag_move(self, e):
        app = self.app
        if self._drag_off is None or self._is_maxed():
            return
        dx, dy = self._drag_off
        app.root.geometry(f"+{e.x_root - dx}+{e.y_root - dy}")

    def on_root_motion(self, e):
        app = self.app
        if self._resize_geom is not None:
            return
        x, y = e.x_root - app.root.winfo_x(), e.y_root - app.root.winfo_y()
        w, h = app.root.winfo_width(), app.root.winfo_height()
        b = RESIZE_BR
        edge = ""
        if y < b:
            edge += "n"
        elif y > h - b:
            edge += "s"
        if x < b:
            edge += "w"
        elif x > w - b:
            edge += "e"
        self._resize_edge = edge
        cur = {"n": "size_ns", "s": "size_ns", "w": "size_ew", "e": "size_ew",
               "nw": "size_nw_se", "se": "size_nw_se",
               "ne": "size_ne_sw", "sw": "size_ne_sw"}.get(edge, "")
        try:
            app.root.configure(cursor=cur)
        except tk.TclError:
            pass

    def on_root_press(self, e):
        app = self.app
        if self._resize_edge and not self._is_maxed():
            self._resize_geom = (
                self._resize_edge, e.x_root, e.y_root,
                app.root.winfo_x(), app.root.winfo_y(),
                app.root.winfo_width(), app.root.winfo_height(),
            )

    def on_root_drag(self, e):
        app = self.app
        if self._resize_geom is None:
            return
        edge, sx, sy, ox, oy, ow, oh = self._resize_geom
        dx, dy = e.x_root - sx, e.y_root - sy
        minw, minh = app.root.minsize()
        x, y, w, h = ox, oy, ow, oh
        if "e" in edge:
            w = max(minw, ow + dx)
        if "s" in edge:
            h = max(minh, oh + dy)
        if "w" in edge:
            w = max(minw, ow - dx)
            x = ox + (ow - w)
        if "n" in edge:
            h = max(minh, oh - dy)
            y = oy + (oh - h)
        app.root.geometry(f"{w}x{h}+{x}+{y}")

    def on_root_release(self, _e=None):
        self._resize_geom = None

    def toggle_max(self):
        app = self.app
        sx, sy, sw, sh = _work_area()
        if self._is_maxed():
            w = max(320, min(sw, int(getattr(app, "_win_w0", self._win_w0) or self._win_w0)))
            h = max(240, min(sh, int(getattr(app, "_win_h0", self._win_h0) or self._win_h0)))
            self._win_w0, self._win_h0 = w, h
            raw_x = getattr(app, "_win_x0", self._win_x0)
            raw_y = getattr(app, "_win_y0", self._win_y0)
            rx = (sx + (sw - w) // 2) if raw_x is None else max(sx, min(sx + max(0, sw - w), int(raw_x)))
            ry = (sy + max(0, (sh - h) // 2)) if raw_y is None else max(sy, min(sy + max(0, sh - h), int(raw_y)))
            app.root.geometry(f"{w}x{h}+{rx}+{ry}")
            self._maxed = False
            app._maxed = False
            if hasattr(app, "max_btn") and hasattr(app.max_btn, "set_kind"):
                app.max_btn.set_kind("max")
        else:
            self._win_w0 = app.root.winfo_width()
            self._win_h0 = app.root.winfo_height()
            self._win_x0 = app.root.winfo_x()
            self._win_y0 = app.root.winfo_y()
            app._win_w0, app._win_h0 = self._win_w0, self._win_h0
            app._win_x0, app._win_y0 = self._win_x0, self._win_y0
            app.root.geometry(f"{sw}x{sh}+{sx}+{sy}")
            self._maxed = True
            app._maxed = True
            if hasattr(app, "max_btn") and hasattr(app.max_btn, "set_kind"):
                app.max_btn.set_kind("restore")
        try:
            w_now = sw if self._maxed else self._win_w0
            h_now = sh if self._maxed else self._win_h0
            sc = _wp_util.compute_win_scale(w_now, h_now, maxed=self._maxed)
            _wp_util.set_window_scale(sc, app.root)
        except Exception:
            pass
        app.root.after(60, app._place_grid_window)

    def minimize_win(self):
        app = self.app
        app.anim.pause()
        if not _win_minimize(app.hwnd):
            app.on_close()

    def theme_watch(self):
        self.app._rearm_theme_watch()

    def theme_watch_pause(self):
        app = self.app
        app._theme_watch_paused = True
        app._theme_watch_pending = False
        a = app._theme_watch_after
        if a is not None:
            try:
                app.root.after_cancel(a)
            except Exception:
                pass
            app._theme_watch_after = None




def build_functional_pages(host, main):
    """构建全窗同色滚动容器，并优先委托自治控制器构建自动轮换与设置页。"""
    pal = _wp_theme.current_palette()
    host.func_wrap = tk.Frame(main, bg=pal.win_bg)
    host.func_canvas = tk.Canvas(host.func_wrap, bg=pal.win_bg, highlightthickness=0)
    host.func_vsb = SlimScrollbar(host.func_wrap, command=host.func_canvas.yview)
    host.func_canvas.configure(yscrollcommand=host.func_vsb.set)
    host.func_canvas.pack(side="left", fill="both", expand=True)
    host.func_vsb.pack(side="right", fill="y", padx=(2, 2))
    host.func_inner = tk.Frame(host.func_canvas, bg=pal.win_bg)
    host.func_win = host.func_canvas.create_window(
        (0, 0), window=host.func_inner, anchor="nw")
    host.func_inner.bind("<Configure>", host._on_func_resize)
    host.func_canvas.bind("<Configure>", host._on_func_canvas_resize)
    host.func_wrap.pack_forget()

    # 自动轮换页：委托 _rotation_ctrl.build_page
    rot_ctrl = getattr(host, "_rotation_ctrl", None)
    if rot_ctrl is not None and hasattr(rot_ctrl, "build_page"):
        host.page_rotate = rot_ctrl.build_page(host.func_inner)
    else:
        host.page_rotate = tk.Frame(host.func_inner, bg=pal.win_bg)

    # 偏好设定页：委托 _settings_ctrl.build_page
    set_ctrl = getattr(host, "_settings_ctrl", None)
    if set_ctrl is not None and hasattr(set_ctrl, "build_page"):
        host.page_settings = set_ctrl.build_page(host.func_inner)
    else:
        host.page_settings = tk.Frame(host.func_inner, bg=pal.win_bg)

    host.page_about = _build_about_page(host, host.func_inner)
