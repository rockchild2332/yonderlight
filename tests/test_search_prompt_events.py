# -*- coding: utf-8 -*-
"""Actual Tk prompt overlays must forward context clicks/paste without fake text."""
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

with tempfile.TemporaryDirectory(prefix="search_prompt_events_") as td:
    os.environ.update(WP_DATA_DIR=td, APPDATA=td, WP_UI_LANG="en")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import tkinter as tk
    import wp_theme, wp_i18n
    from wp_search_prompt import attach_search_prompt
    from wp_search_view import q_placeholder, is_placeholder_text
    from wp_util import dyn_font, set_window_scale, clear_scale_listeners
    root=tk.Tk(); root.attributes("-alpha", 0.0); root.geometry("1200x210")
    errors=[]
    root.report_callback_exception=lambda typ,e,tb:errors.append(repr(e))
    try:
        for lang in ("zh","en"):
            wp_i18n.set_lang(lang)
            for mode in ("light","dark"):
                wp_theme.apply_palette(mode)
                pal=wp_theme.current_palette()
                qv=tk.StringVar(master=root,value="")
                qe=tk.Entry(root,textvariable=qv,bd=0,bg=pal.win_bg,fg=pal.ink,font=dyn_font(16))
                qe.pack(fill="x")
                app=SimpleNamespace(q_var=qv,q_entry=qe)
                attach_search_prompt(app,16,q_placeholder,is_placeholder_text)
                trace=qv.trace_add("write",lambda *_:app._paint_search_author())
                root.update(); app._paint_search_author(); root.update()
                hi,au=app._search_hint_lbl,app._search_author_lbl
                assert hi.master is qe and au.master is qe
                assert hi.winfo_manager()=="place" and au.winfo_manager()=="place"
                assert hi.cget("text")==q_placeholder()
                assert au.cget("text")==("— 莎士比亚" if lang=="zh" else "— William Shakespeare")
                assert hi.cget("bg")==au.cget("bg")==qe.cget("bg")
                before=[(w.place_info()["x"],w.place_info()["rely"]) for w in (hi,au)]
                focus_calls=[]; buttons=[]; pasted=[]
                # Spy on focus_set and simulated paste at the real Entry. Never
                # access or alter the user's clipboard or force OS window focus.
                qe.focus_set=lambda:focus_calls.append(True)
                qe.bind("<Button-3>",lambda e:buttons.append(("press",e.x,e.y)),add="+")
                qe.bind("<ButtonRelease-3>",lambda e:buttons.append(("release",e.x,e.y)),add="+")
                def paste(e):
                    pasted.append(e.widget)
                    qe.insert(0,"山川" if lang=="zh" else "mountains")
                    return "break"
                qe.bind("<<Paste>>",paste)
                hi.event_generate("<Button-1>",x=2,y=2)
                assert focus_calls and qv.get()==""
                assert before==[(w.place_info()["x"],w.place_info()["rely"]) for w in (hi,au)]
                for overlay in (hi,au):
                    buttons.clear(); focus_calls.clear()
                    x_expected=overlay.winfo_x()+3
                    overlay.event_generate("<Button-3>",x=3,y=2)
                    overlay.event_generate("<ButtonRelease-3>",x=3,y=2)
                    assert focus_calls and len(buttons)==2, (focus_calls,buttons)
                    assert buttons[0][:2]==("press",x_expected) and buttons[1][:2]==("release",x_expected)
                    assert qv.get()=="" and hi.winfo_manager()=="place"
                    overlay.event_generate("<<Paste>>")
                    assert pasted[-1] is qe
                    assert qv.get()==("山川" if lang=="zh" else "mountains")
                    assert hi.winfo_manager()==au.winfo_manager()==""
                    qe.delete(0,"end"); root.update()
                    assert qv.get()=="" and hi.winfo_manager()==au.winfo_manager()=="place"
                    assert before==[(w.place_info()["x"],w.place_info()["rely"]) for w in (hi,au)]
                focus_calls.clear(); qe.event_generate("<Button-3>",x=1,y=1)
                assert focus_calls and qv.get()==""
                set_window_scale(1.5,root,force=True); root.update()
                # Narrow scaled windows deliberately hide attribution rather than
                # overlap or clip it. Widen logically for the explicit alignment check.
                real_width=qe.winfo_width
                qe.winfo_width=lambda:4000
                app._paint_search_author()
                assert int(au.place_info()["x"]) > dyn_font(16).measure(q_placeholder())
                qe.winfo_width=real_width
                set_window_scale(1.0,root,force=True); root.update()
                qv.trace_remove("write",trace)
                qe.destroy(); clear_scale_listeners()
        assert not errors,errors
        print("PASS actual hidden Tk prompt across 2 languages × 2 themes: same ghost geometry, right click focus and relay, virtual paste to real Entry, scale alignment, no clipboard access.")
    finally:
        root.destroy()
