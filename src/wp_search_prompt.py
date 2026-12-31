# -*- coding: utf-8 -*-
"""Search quote and attribution rendered as a genuine, non-interactive entry hint."""
import tkinter as tk

from wp_const import CS
from wp_i18n import t
import wp_theme as _wp_theme
from wp_util import current_win_scale, dyn_font, register_scale_listener


def attach_search_prompt(host, font_px, placeholder, _is_placeholder):
    qe = host.q_entry
    hint = host._search_hint_lbl = tk.Label(qe, text=placeholder(), font=dyn_font(font_px),
                                           bd=0, padx=0, pady=0, anchor="w", cursor="xterm")
    author = host._search_author_lbl = tk.Label(qe, text=t("— 莎士比亚", "— William Shakespeare"),
                                              font=dyn_font(11), bd=0, padx=0, pady=0, cursor="xterm")

    def focus(_event):
        try:
            qe.focus_set()
        except tk.TclError:
            pass
        return "break"

    def forward_mouse(event, sequence):
        """The quote/author must not swallow the search Entry's context click."""
        try:
            qe.focus_set()
            x = event.widget.winfo_x() + event.x
            y = event.widget.winfo_y() + event.y
            qe.event_generate(sequence, x=x, y=y, rootx=qe.winfo_rootx()+x,
                              rooty=qe.winfo_rooty()+y, state=event.state, when="now")
        except tk.TclError:
            pass
        return "break"

    def forward_paste(_event):
        try:
            qe.focus_set()
            qe.event_generate("<<Paste>>", when="now")
        except tk.TclError:
            pass
        return "break"

    # A right click anywhere in the input focuses it without inventing a menu.
    # Overlay children pass the original gesture through to existing Entry/menu
    # bindings so a context paste or Ctrl+V sees normal text insertion semantics.
    qe.bind("<Button-3>", lambda _e: qe.focus_set(), add="+")
    for label in (hint, author):
        label.bind("<Button-1>", focus)
        label.bind("<Double-Button-1>", focus)
        label.bind("<Button-3>", lambda e: forward_mouse(e, "<Button-3>"))
        label.bind("<ButtonRelease-3>", lambda e: forward_mouse(e, "<ButtonRelease-3>"))
        label.bind("<<Paste>>", forward_paste)

    def paint(**_kwargs):
        try:
            raw = str(host.q_var.get() or "")
            if raw:
                hint.place_forget(); author.place_forget()
                return
            p = _wp_theme.current_palette()
            bg = qe.cget("bg")
            q = placeholder()
            hint.configure(text=q, bg=bg, fg=p.muted)
            author_text = t("— 莎士比亚", "— William Shakespeare")
            author.configure(text=author_text, bg=bg, fg=p.muted)
            sc = current_win_scale()
            x0, gap = max(4, int(7 * CS * sc)), max(8, int(12 * CS * sc))
            width = qe.winfo_width()
            if width <= x0 + 5:
                hint.place_forget(); author.place_forget()
                return
            q_width = dyn_font(font_px).measure(q)
            hint.place(x=x0, rely=.5, anchor="w", width=min(q_width+2, max(0, width-x0-2)))
            x_author = x0 + q_width + gap
            if width >= x_author + dyn_font(11).measure(author_text) + 2:
                author.place(x=x_author, rely=.5, anchor="w")
            else:
                author.place_forget()
        except tk.TclError:
            pass

    host._paint_search_author = paint
    qe.bind("<Configure>", lambda _e: paint(), add="+")
    register_scale_listener(lambda _scale: paint())
    paint()
