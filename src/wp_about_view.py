# -*- coding: utf-8 -*-
"""关于页与快捷键说明。"""
import tkinter as tk
from PIL import ImageTk
from wp_const import APP_CREDIT, APP_DISPLAY, APP_VERSION, CS
from wp_render import make_app_icon
from wp_util import dyn_font
import wp_theme as _wp_theme
import wp_sources as _wp_sources
from wp_i18n import t as _trui, display_source_name

def _build_about_page(host, parent):
    """构建响应式流体留白 + 1px 发丝线的纯净关于页。"""
    pal = _wp_theme.current_palette()
    page = tk.Frame(parent, bg=pal.win_bg)
    box = tk.Frame(page, bg=pal.win_bg)
    box.pack(fill="x", padx=int(72 * CS), pady=int(28 * CS))

    host._about_icon = ImageTk.PhotoImage(make_app_icon(max(48, int(52 * CS))))
    tk.Label(box, image=host._about_icon, bg=pal.win_bg).pack(
        anchor="w", pady=(0, int(14 * CS)))
    title_lbl = tk.Label(box, text=APP_DISPLAY, bg=pal.win_bg, fg=pal.ink,
                         font=dyn_font(26))
    title_lbl.pack(anchor="w")
    tk.Label(box, text=f"{APP_CREDIT}  ·  {_trui('公开版', 'PUBLIC EDITION')}  ·  v{APP_VERSION}",
             bg=pal.win_bg, fg=pal.muted, font=dyn_font(12)).pack(
        anchor="w", pady=(int(5 * CS), int(16 * CS)))

    tk.Frame(box, bg=pal.hairline, height=1).pack(fill="x", pady=(0, int(16 * CS)))

    _src_list = " · ".join(display_source_name(s["name"]) for s in _wp_sources.SOURCES.values())
    desc_lbl = tk.Label(
        box,
        text=(_trui(f"多源融合（{_src_list}）｜ 全库搜索 ｜ 定时自动换壁纸\n"
              "自动适配屏幕分辨率（多屏各出各图）｜ 全部缩略图本地缓存\n在线图片请查看来源页的作者与许可。", f'Sources ({_src_list}) | Search | Scheduled wallpaper rotation\nPer-monitor fitting | Local thumbnail cache\nFor online images, consult the author and license on the source page.')),
        bg=pal.win_bg, fg=pal.muted, font=dyn_font(14), justify="left",
        wraplength=int(720 * CS),
    )
    desc_lbl.pack(anchor="w", pady=(0, int(20 * CS)))

    tk.Frame(box, bg=pal.hairline, height=1).pack(fill="x", pady=(0, int(16 * CS)))
    tk.Label(box, text=_trui("键盘快捷键", 'Keyboard shortcuts'), bg=pal.win_bg, fg=pal.ink,
             font=dyn_font(16)).pack(anchor="w", pady=(0, int(10 * CS)))

    def _kb_caps(p, keys):
        f = tk.Frame(p, bg=pal.win_bg)
        for k in keys:
            tk.Label(
                f, text=k, bg=pal.card_bg, fg=pal.ink, font=dyn_font(13),
                padx=int(9 * CS), pady=int(3 * CS),
                highlightbackground=pal.hairline, highlightcolor=pal.hairline,
                highlightthickness=1,
            ).pack(side="left", padx=(0, int(4 * CS)))
        return f

    kb_items = [
        (("/", "Ctrl K"), _trui("聚焦搜索框", 'Focus search')),
        (("G",), _trui("前往私藏图库", 'Open archive')),
        (("R",), _trui("换一批壁纸", 'Refresh wallpapers')),
        (("Ctrl", "←/→"), _trui("切换主导航页", 'Switch pages')),
        (("←", "→"), _trui("黑胶展厅 / 灯箱内翻片", 'Next / previous artwork')),
        (("Esc",), _trui("关下拉 · 退出搜索 · 关灯箱", 'Close dropdown, search or preview')),
    ]
    kb_grid = tk.Frame(box, bg=pal.win_bg)
    kb_grid.pack(anchor="w")
    for i, (caps, desc) in enumerate(kb_items):
        cell = tk.Frame(kb_grid, bg=pal.win_bg)
        cell.grid(row=i // 2, column=i % 2, sticky="w",
                  padx=(0, int(28 * CS)), pady=int(4 * CS))
        _kb_caps(cell, caps).pack(side="left")
        tk.Label(cell, text=desc, bg=pal.win_bg, fg=pal.muted,
                 font=dyn_font(13)).pack(side="left", padx=(int(6 * CS), 0))

    _last_w = [0]

    def _on_resize(e=None):
        avail_w = int(getattr(e, "width", 0) or page.winfo_width() or 0)
        if avail_w < 100 or abs(avail_w - _last_w[0]) < 24:
            return
        _last_w[0] = avail_w
        target_w = min(int(1420 * CS), max(int(580 * CS), int(avail_w * 0.76)))
        pad_x = max(int(36 * CS), (avail_w - target_w) // 2)
        try:
            box.pack_configure(padx=pad_x)
            desc_lbl.configure(wraplength=max(int(480 * CS), target_w - int(40 * CS)))
        except tk.TclError:
            pass

    page.bind("<Configure>", _on_resize)
    return page

