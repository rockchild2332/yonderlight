# -*- coding: utf-8 -*-
"""统一模态对话框模块：全源体检、API KEY、壁纸历史、时段规则、标签与隐藏列表弹窗。"""
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk

import wp_const as _wp_const
from wp_const import APP_DISPLAY, CS
import wp_theme as _wp_theme
import wp_util as _wp_util
from wp_widgets import (
    FlatButton, SlimScrollbar, _close_existing_dialog, _register_dialog,
)


def _df(px, bold=False):
    """获取响应窗口缩放的动态字体元组。"""
    fn = getattr(_wp_util, "dyn_font", None)
    if callable(fn):
        return fn(px, bold=bold)
    sz = _wp_util._px(px)
    return (_wp_const.FONT_FAMILY, sz, "bold") if bold else (_wp_const.FONT_FAMILY, sz)


def _wscale():
    """读取当前主窗口视觉缩放倍率。"""
    fn = getattr(_wp_util, "current_win_scale", None)
    return float(fn()) if callable(fn) else 1.0


def _pal():
    return _wp_theme.current_palette()


def _alive(widget):
    try:
        return widget is not None and bool(widget.winfo_exists())
    except tk.TclError:
        return False


def _monitor_work_area_at(px, py):
    """查询离点 (px, py) 最近的物理显示器工作区 (left, top, right, bottom)，异常返回 None。"""
    if not _wp_const.IS_WIN:
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        class _MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wt.DWORD),
                ("rcMonitor", wt.RECT),
                ("rcWork", wt.RECT),
                ("dwFlags", wt.DWORD),
            ]

        u32 = ctypes.windll.user32
        u32.MonitorFromPoint.restype = wt.HMONITOR
        u32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
        hmon = u32.MonitorFromPoint(wt.POINT(int(px), int(py)), 2)
        if not hmon:
            return None
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        u32.GetMonitorInfoW.restype = wt.BOOL
        u32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MONITORINFO)]
        if u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r = mi.rcWork
            return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        pass
    return None


def _center_dialog(root, win, min_w=0, min_h=0):
    """将弹窗居中定位于父窗口，支持多屏负坐标并钳制右/下边界防飞出屏幕锁死。"""
    try:
        win.update_idletasks()
        ww = max(int(win.winfo_width() or 0), int(win.winfo_reqwidth() or 0))
        wh = max(int(win.winfo_height() or 0), int(win.winfo_reqheight() or 0))
        sx, sy, sw, sh = _wp_util._work_area()
        ar, ab = sx + sw, sy + sh
        rx, ry = int(root.winfo_rootx() or 0), int(root.winfo_rooty() or 0)
        rw = int(root.winfo_width() or 0)
        rh = int(root.winfo_height() or 0)
        if rw <= 1 or rh <= 1:
            rw = max(rw, int(root.winfo_reqwidth() or 0))
            rh = max(rh, int(root.winfo_reqheight() or 0))
        if min_w:
            rw = max(rw, min_w)
        if min_h:
            rh = max(rh, min_h)
        if rw <= 1 or rh <= 1:
            x = sx + max(0, (sw - ww) // 2)
            y = sy + max(0, (sh - wh) // 2)
            win.geometry(f"+{x}+{y}")
            return
        x = rx + (rw - ww) // 2
        y = ry + (rh - wh) // 2
        mon = _monitor_work_area_at(rx + rw // 2, ry + rh // 2)
        if mon is not None:
            bl, bt, br, bb = mon
            x = max(bl, min(x, max(bl, br - ww)))
            y = max(bt, min(y, max(bt, bb - wh)))
        else:
            if x + ww > ar:
                x = max(sx, ar - ww) if rx >= sx else (ar - ww)
            elif rx >= sx and x < sx:
                x = sx
            if y + wh > ab:
                y = max(sy, ab - wh) if ry >= sy else (ab - wh)
            elif ry >= sy and y < sy:
                y = sy
        win.geometry(f"+{x}+{y}")
    except tk.TclError:
        pass


def _close_modal(win, release_grab=True):
    """安全释放模态焦点并销毁弹窗。"""
    if release_grab:
        try:
            win.grab_release()
        except tk.TclError:
            pass
    try:
        win.destroy()
    except tk.TclError:
        pass
    return "break"


def show_diag_dialog(root, rows):
    """全源体检结果弹窗，支持一键复制。"""
    pal = _pal()
    _close_existing_dialog(root, "diag")
    win = tk.Toplevel(root)
    _register_dialog(root, "diag", win)
    win.title("全源体检结果")
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(18 * sc), _df(13)

    head = tk.Frame(win, bg=pal.card_bg)
    head.pack(fill="x", padx=pad, pady=(pad, int(8 * sc)))
    tk.Label(head, text=f"{APP_DISPLAY} · 全源体检", bg=pal.card_bg, fg=pal.ink,
             font=_df(16, bold=True)).pack(side="left")
    tk.Label(head, text=time.strftime("%H:%M:%S"), bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(side="right")

    body = tk.Frame(win, bg=pal.card_bg)
    body.pack(fill="both", expand=True, padx=pad, pady=int(4 * sc))
    copy_text = []
    for label, okz, detail in rows:
        mark, col = ("✓", pal.ok) if okz else ("✗", pal.warn)
        row = tk.Frame(body, bg=pal.card_bg)
        row.pack(fill="x", pady=int(4 * sc))
        tk.Label(row, text=mark, bg=pal.card_bg, fg=col,
                 font=_df(14, bold=True), width=2).pack(side="left")
        tk.Label(row, text=label, bg=pal.card_bg, fg=pal.ink,
                 font=ui, width=14, anchor="w").pack(
            side="left", padx=(int(6 * sc), int(8 * sc)))
        tk.Label(row, text=detail, bg=pal.card_bg, fg=pal.muted if okz else col,
                 font=ui, justify="left", wraplength=int(420 * sc)).pack(
            side="left", fill="x", expand=True, anchor="w")
        copy_text.append(f"{mark} {label}：{detail}")

    foot = tk.Frame(win, bg=pal.card_bg)
    foot.pack(fill="x", padx=pad, pady=(int(4 * sc), pad))
    summary = sum(1 for _, okz, _ in rows if okz)
    tk.Label(foot, text=f"{summary}/{len(rows)} 项通过", bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(side="left")

    def _copy():
        try:
            txt = f"{APP_DISPLAY} 全源体检 @ {time.strftime('%H:%M')}\n" + "\n".join(copy_text)
            win.clipboard_clear()
            win.clipboard_append(txt)
            cb_btn.configure(text="✓ 已复制")
        except tk.TclError:
            pass

    def _close(_e=None):
        return _close_modal(win, release_grab=False)

    cb_btn = FlatButton(foot, text="复制结果", command=_copy, bg=pal.elevated, fg=pal.ink,
                        hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=14, pady=5)
    cb_btn.pack(side="right")
    FlatButton(foot, text="关闭", command=_close, bg=pal.elevated, fg=pal.ink,
               hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=14, pady=5).pack(
        side="right", padx=(0, int(8 * sc)))
    win.bind("<Escape>", _close)
    win.protocol("WM_DELETE_WINDOW", _close)
    _center_dialog(root, win)
    try:
        win.focus_set()
    except tk.TclError:
        pass
    return win


def open_key_dialog(root, prefix=None, *, get_st, key_verified,
                    post_ui, commit_key, on_saved, sources, verify_key,
                    key_hint_fallback):
    """API KEY 配置弹窗：选源、填 KEY、测试连接通过后方可保存。"""
    key_srcs = [s for s in sources.values() if s.get("needs_key")]
    if not key_srcs:
        return
    pal = _pal()
    _close_existing_dialog(root, "api_key")
    win = tk.Toplevel(root)
    _register_dialog(root, "api_key", win)
    win.title("配置图源 API KEY")
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui, ui_b = int(20 * sc), _df(13), _df(16, bold=True)
    state = {"prefix": prefix or key_srcs[0]["prefix"],
             "verified": False, "busy": False,
             "req_id": 0, "tested_value": None}

    head = tk.Frame(win, bg=pal.card_bg)
    head.pack(fill="x", padx=pad, pady=(pad, int(10 * sc)))
    tk.Label(head, text="配置图源 API KEY", bg=pal.card_bg, fg=pal.ink,
             font=ui_b).pack(side="left")
    tk.Label(head, text="测试连接通过后才能保存", bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(side="right")

    body = tk.Frame(win, bg=pal.card_bg)
    body.pack(fill="both", expand=True, padx=pad)

    tk.Label(body, text="图源", bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(anchor="w", pady=(0, int(4 * sc)))
    names = [s["name"] for s in key_srcs]
    pref = [k for k in names
            if k == next((x["name"] for x in key_srcs
                          if x["prefix"] == state["prefix"]), None)]
    sel_name = tk.StringVar(value=pref[0] if pref else names[0])

    def _on_pick(_e=None):
        nm = sel_name.get()
        for s in key_srcs:
            if s["name"] == nm:
                state["prefix"] = s["prefix"]
                break
        state["req_id"] += 1
        state["busy"] = False
        try:
            test_btn.configure(text="测试连接", state="normal")
        except tk.TclError:
            pass
        _load_current()

    _combo = ttk.Combobox(body, textvariable=sel_name, values=names,
                          state="readonly", font=ui)
    _combo.pack(fill="x", ipady=int(2 * sc))
    _combo.bind("<<ComboboxSelected>>", _on_pick)

    hint_lbl = tk.Label(body, text="", bg=pal.card_bg, fg=pal.muted, font=ui,
                        justify="left", anchor="w", wraplength=int(460 * sc))
    hint_lbl.pack(fill="x", pady=(int(4 * sc), int(12 * sc)))

    tk.Label(body, text="API Key", bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(anchor="w", pady=(0, int(4 * sc)))
    key_row = tk.Frame(body, bg=pal.card_bg)
    key_row.pack(fill="x")
    ent = tk.Entry(key_row, show="*", font=ui,
                   bg=pal.side_bg, fg=pal.ink, insertbackground=pal.ink,
                   relief="flat", highlightthickness=1,
                   highlightbackground=pal.hairline, highlightcolor=pal.brass)
    ent.pack(side="left", fill="x", expand=True, ipady=int(5 * sc))
    eye = FlatButton(key_row, text="显示", command=lambda: None,
                     bg=pal.elevated, fg=pal.muted, hover_bg=pal.border_hl,
                     hover_fg=pal.ink, font=ui, padx=10, pady=6)
    eye._command = lambda: _toggle_eye()
    eye.pack(side="left", padx=(int(8 * sc), 0))

    def _toggle_eye():
        cur = ent.cget("show")
        ent.configure(show="" if cur else "*")
        eye.configure(text="隐藏" if cur else "显示")

    test_btn = FlatButton(body, text="测试连接", command=lambda: None,
                          bg=pal.elevated, fg=pal.ink,
                          hover_bg=pal.border_hl, hover_fg=pal.ink,
                          font=ui, padx=12, pady=6)
    test_btn.pack(anchor="e", pady=(int(10 * sc), 0))

    st_lbl = tk.Label(body, text="", bg=pal.card_bg, fg=pal.muted, font=ui,
                      justify="left", anchor="w", wraplength=int(460 * sc))
    st_lbl.pack(fill="x", pady=(int(8 * sc), 0))

    def _set_status(txt, color):
        try:
            st_lbl.configure(text=txt, fg=color)
        except tk.TclError:
            pass

    def _saved_key(p):
        cfg = (get_st().get("sources") or {}).get(p) or {}
        cur = cfg.get("key", "") if isinstance(cfg, dict) else str(cfg)
        return str(cur or "").strip()

    def _load_current():
        p = state["prefix"]
        cfg = (get_st().get("sources") or {}).get(p) or {}
        cur = cfg.get("key", "") if isinstance(cfg, dict) else str(cfg)
        ent.delete(0, "end")
        ent.insert(0, str(cur or ""))
        for s in key_srcs:
            if s["prefix"] == p:
                hint_lbl.configure(text=s.get("key_hint")
                                   or key_hint_fallback.format(s["name"]))
                break
        state["verified"] = bool(cur) and key_verified.get(p) == cur
        state["tested_value"] = str(cur) if state["verified"] else None
        _set_status("已保存的 KEY（可直接修改后重新测试）" if cur
                    else "还没有填 KEY，请粘贴你注册得到的密钥",
                    pal.muted if cur else pal.warn)

    def _on_test():
        if state["busy"]:
            return
        p, v = state["prefix"], ent.get().strip()
        if not v:
            _set_status("还没填 KEY", pal.warn)
            return
        state["req_id"] += 1
        req_id = state["req_id"]
        state["busy"] = True
        test_btn.configure(text="测试中…")
        _set_status("正在连接…", pal.muted)

        def _work():
            try:
                ok, msg = verify_key(p, v)
            except Exception as e:
                ok, msg = False, str(e)[:80] or "测试失败"
            post_ui(lambda: _done(ok, msg, v, req_id))

        def _done(ok, msg, val, req_id):
            if req_id != state["req_id"]:
                return
            state["busy"] = False
            try:
                if not win.winfo_exists():
                    return
                test_btn.configure(text="测试连接")
            except tk.TclError:
                return
            if state["prefix"] != p:
                return
            try:
                current = ent.get().strip()
            except tk.TclError:
                return
            if current != val:
                state["verified"] = False
                state["tested_value"] = None
                _set_status("KEY 已改动，请重新测试", pal.warn)
                return
            state["verified"] = bool(ok)
            state["tested_value"] = val if ok else None
            try:
                ent.delete(0, "end")
                ent.insert(0, val)
            except tk.TclError:
                return
            if ok:
                key_verified[p] = val
                _set_status("✓ " + msg + "，现在可以保存", pal.ok)
            else:
                _set_status("✗ " + msg, pal.warn)

        threading.Thread(target=_work, daemon=True).start()

    def _on_close(_e=None):
        return _close_modal(win)

    def _on_save():
        p = state["prefix"]
        try:
            v = ent.get().strip()
        except tk.TclError:
            return
        sname = next(s["name"] for s in key_srcs if s["prefix"] == p)
        if not v:
            if not _saved_key(p):
                _set_status("还没填 KEY，无法保存", pal.warn)
                return
            if not messagebox.askyesno(
                    "移除 API KEY",
                    f"确定移除 {sname} 已保存的 KEY 并停用该源？",
                    parent=win):
                return
            if not commit_key(p, ""):
                _set_status("保存失败，请检查磁盘/权限后重试", pal.warn)
                return
            key_verified.pop(p, None)
            on_saved(sname, True)
            _on_close()
            return
        if state.get("tested_value") is None or v != state["tested_value"]:
            state["verified"] = False
        if not state["verified"]:
            _set_status("请先点「测试连接」，验证通过后才能保存", pal.warn)
            return
        if not commit_key(p, v):
            _set_status("保存失败，请检查磁盘/权限后重试", pal.warn)
            return
        key_verified[p] = v
        on_saved(sname, False)
        _on_close()

    test_btn._command = _on_test
    ent.bind("<Return>", lambda _e: _on_test())

    def _verify_on_edit(_e=None):
        if state.get("tested_value") is not None and ent.get().strip() != state["tested_value"]:
            state["verified"] = False

    for ev in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<FocusOut>"):
        ent.bind(ev, _verify_on_edit)

    foot = tk.Frame(win, bg=pal.card_bg)
    foot.pack(fill="x", padx=pad, pady=(int(16 * sc), pad))
    FlatButton(foot, text="取消", command=_on_close, bg=pal.elevated, fg=pal.muted,
               hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=16, pady=7).pack(side="right")
    FlatButton(foot, text="保存", command=_on_save, bg=pal.accent, fg=pal.accent_text,
               hover_bg=pal.accent_hl, hover_fg=pal.accent_text, font=ui,
               padx=20, pady=7).pack(side="right", padx=(0, int(8 * sc)))

    _load_current()
    win.protocol("WM_DELETE_WINDOW", _on_close)
    win.bind("<Escape>", _on_close)
    try:
        win.grab_set()
    except tk.TclError:
        pass
    _center_dialog(root, win)
    try:
        ent.focus_set()
    except tk.TclError:
        pass
    return win


def show_history_dialog(root, items, on_restore, on_undo=None):
    """打开壁纸历史弹窗并相对父窗口居中定位。"""
    pal = _pal()
    _close_existing_dialog(root, "history")
    win = tk.Toplevel(root)
    _register_dialog(root, "history", win)
    win.title("壁纸历史")
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(16 * sc), _df(13)
    tk.Label(win, text="选择一组后回退到该组（含当时各屏成品）",
             bg=pal.card_bg, fg=pal.muted, font=ui).pack(
        anchor="w", padx=pad, pady=(int(12 * sc), int(6 * sc)))
    # 先固定底部按钮栏与提示栏，再挂载可滚动列表区，防止 175%/200% DPI 缩矮裁失按钮
    btns = tk.Frame(win, bg=pal.card_bg)
    btns.pack(side="bottom", fill="x", padx=pad, pady=(int(8 * sc), int(12 * sc)))
    hint = tk.Label(win, text="", bg=pal.card_bg, fg=pal.muted, font=ui,
                    justify="left", anchor="w", wraplength=int(500 * sc))
    hint.pack(side="bottom", fill="x", padx=pad, pady=(int(2 * sc), 0))

    list_box = tk.Frame(win, bg=pal.card_bg)
    list_box.pack(fill="both", expand=True, padx=pad, pady=int(4 * sc))
    lb = tk.Listbox(list_box, height=12, width=56, font=ui,
                    bg=pal.elevated, fg=pal.ink, bd=0, highlightthickness=1,
                    highlightbackground=pal.hairline, relief="flat",
                    selectbackground=pal.accent, selectforeground=pal.accent_text,
                    activestyle="none")
    vsb = SlimScrollbar(list_box, command=lb.yview)
    try:
        vsb.configure(bg=pal.card_bg)
    except tk.TclError:
        pass
    lb.configure(yscrollcommand=vsb.set)
    vsb.pack(side="right", fill="y", padx=(int(4 * sc), 0))
    lb.pack(side="left", fill="both", expand=True)

    display = list(reversed(list(items or [])))
    for e in display:
        try:
            stamp = time.strftime("%m-%d %H:%M", time.localtime(float(e.get("ts") or 0)))
        except Exception:
            stamp = "--"
        label = str(e.get("label") or e.get("path") or "")[:36]
        nscr = len(e.get("screens") or {})
        lb.insert("end", "%s  %s%s" % (stamp, label, " · %d 屏" % nscr if nscr else ""))

    def _on_wheel(e):
        try:
            lb.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except tk.TclError:
            pass
        return "break"

    def _close(_e=None):
        return _close_modal(win, release_grab=False)

    lb.bind("<MouseWheel>", _on_wheel)
    win.bind("<MouseWheel>", _on_wheel)
    win.bind("<Escape>", _close)
    lb.bind("<Escape>", _close)
    win.protocol("WM_DELETE_WINDOW", _close)

    def do_restore():
        if not display:
            hint.configure(text="当前暂无可回退的历史记录")
            return
        sel = list(lb.curselection())
        if not sel:
            hint.configure(text="先选中一组历史")
            return
        idx = sel[0]
        if 0 <= idx < len(display):
            on_restore(display[idx])
            _close()
        else:
            hint.configure(text="当前暂无可回退的历史记录")

    FlatButton(btns, text="回退到该组", command=do_restore, accent=True,
               font=ui, padx=14, pady=5).pack(side="left")
    if callable(on_undo):
        FlatButton(btns, text="上一张", command=lambda: (on_undo(), _close()),
                   bg=pal.elevated, fg=pal.ink, hover_bg=pal.border_hl, hover_fg=pal.ink,
                   font=ui, padx=12, pady=5).pack(side="left", padx=(int(8 * sc), 0))
    FlatButton(btns, text="关闭", command=_close, bg=pal.elevated, fg=pal.ink,
               hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=12, pady=5).pack(side="right")
    if not display:
        hint.configure(text="还没有历史记录。成功换过壁纸后，这里会列出最近几组。")
        lb.insert("end", "（暂无历史记录）")
    try:
        win.update_idletasks()
        _sx, _sy, work_w, work_h = _wp_util._work_area()
        work_w = max(320, int(work_w or 0))
        work_h = max(240, int(work_h or 0))
        req_w = int(win.winfo_reqwidth() or 0)
        req_h = int(win.winfo_reqheight() or 0)
        init_w = min(int(work_w * 0.9), max(int(560 * sc), req_w))
        init_h = min(int(work_h * 0.85), max(int(400 * sc), req_h))
        win.geometry(f"{init_w}x{init_h}")
    except tk.TclError:
        pass
    _center_dialog(root, win)
    try:
        win.focus_set()
        lb.focus_set()
    except tk.TclError:
        pass
    win._hist_list = lb
    win._hist_scroll = vsb
    win._hist_rows = display
    return win


def open_sched_rule_dialog(root, on_add):
    """打开添加时段规则弹窗；表单放独立子 Frame 严禁在 win 上混用 grid 与 pack。"""
    pal = _pal()
    _close_existing_dialog(root, "sched_add")
    win = tk.Toplevel(root)
    _register_dialog(root, "sched_add", win)
    win.title("添加时段规则")
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(18 * sc), _df(13)
    fv, tv, qv = tk.IntVar(value=21), tk.IntVar(value=24), tk.StringVar(value="夜空")

    form = tk.Frame(win, bg=pal.card_bg)
    form.pack(fill="x", padx=pad, pady=(pad, int(6 * sc)))
    for i, lab in enumerate(("开始（0-23）", "结束（0-23，24=次日）", "主题词（山/海/夜空/极简…）")):
        tk.Label(form, text=lab, bg=pal.card_bg, fg=pal.muted, font=ui).grid(
            row=i, column=0, sticky="w", padx=(0, int(10 * sc)), pady=int(6 * sc))
    ttk.Combobox(form, textvariable=fv, values=list(range(24)), width=5,
                 state="readonly", font=ui).grid(row=0, column=1, sticky="w", pady=int(6 * sc))
    ttk.Combobox(form, textvariable=tv, values=list(range(24)) + [24], width=5,
                 state="readonly", font=ui).grid(row=1, column=1, sticky="w", pady=int(6 * sc))
    q_entry = tk.Entry(form, textvariable=qv, width=18, font=ui,
                       bg=pal.side_bg, fg=pal.ink, insertbackground=pal.ink,
                       relief="flat", highlightthickness=1,
                       highlightbackground=pal.hairline, highlightcolor=pal.brass)
    q_entry.grid(row=2, column=1, sticky="ew", pady=int(6 * sc), ipady=int(3 * sc))
    form.grid_columnconfigure(1, weight=1)

    tk.Label(win, text="开始>结束 视为跨午夜（如 21→2 表示 21:00–02:00）",
             bg=pal.card_bg, fg=pal.muted, font=ui, anchor="w").pack(
        fill="x", padx=pad, pady=(int(4 * sc), int(12 * sc)))

    def _close(_e=None):
        return _close_modal(win)

    def _ok(_e=None):
        try:
            f, t = int(fv.get()), int(tv.get())
        except Exception:
            return "break"
        if on_add(f, t, qv.get().strip()):
            _close()
        return "break"

    btns = tk.Frame(win, bg=pal.card_bg)
    btns.pack(fill="x", padx=pad, pady=(0, pad))
    FlatButton(btns, text="取消", command=_close, bg=pal.elevated, fg=pal.muted,
               hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=14, pady=6).pack(side="right")
    FlatButton(btns, text="保存", command=_ok, bg=pal.accent, fg=pal.accent_text,
               hover_bg=pal.accent_hl, hover_fg=pal.accent_text, font=ui,
               padx=16, pady=6).pack(side="right", padx=(0, int(8 * sc)))

    win.protocol("WM_DELETE_WINDOW", _close)
    for w in (win, q_entry):
        w.bind("<Return>", _ok)
        w.bind("<Escape>", _close)
    try:
        win.grab_set()
    except tk.TclError:
        pass
    _center_dialog(root, win)
    try:
        q_entry.focus_set()
    except tk.TclError:
        pass
    return win


def _dialog_shell(root, title, width=420, height=280, slot=None):
    """通用轻弹窗外壳：单例槽位、色板同步、居中定位与 Esc 关闭。"""
    pal = _pal()
    if slot:
        _close_existing_dialog(root, slot)
    win = tk.Toplevel(root)
    if slot:
        _register_dialog(root, slot, win)
    win.title(title)
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    try:
        win.attributes("-topmost", True)
    except tk.TclError:
        pass
    sc = CS * _wscale()
    pad = int(16 * sc)
    body = tk.Frame(win, bg=pal.card_bg)
    body.pack(fill="both", expand=True, padx=pad, pady=pad)
    tk.Label(body, text=title, bg=pal.card_bg, fg=pal.ink,
             font=_df(16, bold=True)).pack(anchor="w")
    win.bind("<Escape>", lambda _e: win.destroy())
    win.geometry(f"{int(width * sc)}x{int(height * sc)}")
    _center_dialog(root, win, min_w=400, min_h=300)
    return win, body


def open_tag_dialog(root, sid, current_tags, on_save):
    """自定义多标签编辑弹窗。"""
    pal = _pal()
    win, body = _dialog_shell(root, "标签 / 分类", width=440, height=240, slot="tag")
    sc, ui = CS * _wscale(), _df(13)
    tk.Label(body, text="多个标签用逗号分隔，可当作分类筛选。",
             bg=pal.card_bg, fg=pal.muted, font=ui).pack(
        anchor="w", pady=(int(8 * sc), int(6 * sc)))
    var = tk.StringVar(value=", ".join(current_tags) if current_tags else "")
    ent = tk.Entry(body, textvariable=var, bd=0, bg=pal.side_bg, fg=pal.ink,
                   insertbackground=pal.ink, font=ui, highlightthickness=1,
                   highlightbackground=pal.hairline, highlightcolor=pal.brass)
    ent.pack(fill="x", ipady=int(6 * sc), pady=(0, int(12 * sc)))
    foot = tk.Frame(body, bg=pal.card_bg)
    foot.pack(fill="x")

    def _close(_e=None):
        return _close_modal(win)

    def _save(_e=None):
        raw = var.get().replace("，", ",")
        tags = [p.strip() for p in raw.split(",") if p.strip()]
        try:
            ok = on_save(sid, tags)
        except Exception:
            return "break"
        if ok is False:
            return "break"
        return _close()

    FlatButton(foot, text="取消", command=_close, bg=pal.elevated, fg=pal.ink,
               hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=14, pady=5).pack(side="right")
    FlatButton(foot, text="保存", command=_save, bg=pal.accent, fg=pal.accent_text,
               hover_bg=pal.accent_hl, hover_fg=pal.accent_text, font=ui,
               padx=14, pady=5).pack(side="right", padx=(0, int(8 * sc)))
    win.protocol("WM_DELETE_WINDOW", _close)
    win.bind("<Escape>", _close)
    win.bind("<Return>", _save)
    try:
        ent.focus_set()
        win.grab_set()
    except tk.TclError:
        pass
    return win


def _clip_hidden_label(text, limit=36):
    raw = str(text or "")
    return raw if len(raw) <= limit else raw[:max(1, limit - 1)] + "…"


def open_hidden_dialog(root, entries, on_restore):
    """隐藏列表与恢复弹窗。"""
    pal = _pal()
    win, body = _dialog_shell(root, "隐藏列表", width=460, height=360, slot="hidden")
    sc, ui = CS * _wscale(), _df(13)
    tk.Label(body, text="已隐藏的壁纸不会出现在网格里，收藏记录仍保留。点恢复即可回到图库。",
             bg=pal.card_bg, fg=pal.muted, font=ui,
             wraplength=int(400 * sc), justify="left").pack(
        anchor="w", pady=(int(8 * sc), int(8 * sc)))
    def _close(_e=None):
        return _close_modal(win)

    # 先固定底部关闭栏再挂载可滚动列表区，防止 175%/200% 高分屏下关闭按钮被裁出视口
    foot = tk.Frame(body, bg=pal.card_bg)
    foot.pack(side="bottom", fill="x", pady=(int(10 * sc), 0))
    FlatButton(foot, text="关闭", command=_close, bg=pal.elevated, fg=pal.ink,
               hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui, padx=14, pady=5).pack(side="right")

    box = tk.Frame(body, bg=pal.card_bg)
    box.pack(fill="both", expand=True)
    canvas = tk.Canvas(box, bg=pal.card_bg, highlightthickness=0, height=int(120 * sc))
    vsb = SlimScrollbar(box, command=canvas.yview)
    try:
        vsb.configure(bg=pal.card_bg)
    except tk.TclError:
        pass
    canvas.configure(yscrollcommand=vsb.set)
    vsb.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    inner = tk.Frame(canvas, bg=pal.card_bg)
    inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")
    remaining = [dict(e) if isinstance(e, dict) else {"sid": e, "label": str(e)}
                 for e in (entries or [])]

    def _sync(_e=None):
        try:
            canvas.configure(scrollregion=canvas.bbox("all") or (0, 0, 0, 0))
        except tk.TclError:
            pass

    def _fit_inner(e=None):
        try:
            width = int(getattr(e, "width", 0) or 0) or int(canvas.winfo_width() or 0)
            if width <= 1:
                width = max(int(win.winfo_width() or 0) - int(vsb.winfo_width() or 0) - 8, 0)
            if width > 1:
                canvas.itemconfigure(inner_id, width=width)
        except tk.TclError:
            pass
        _sync()

    def _on_wheel(e):
        try:
            bbox = canvas.bbox("all")
            if bbox and (bbox[3] - bbox[1]) > (canvas.winfo_height() + 1):
                canvas.yview_scroll(int(-1 * (e.delta / 120)), "units")
        except tk.TclError:
            pass
        return "break"

    def _bind_wheel(widget):
        try:
            widget.bind("<MouseWheel>", _on_wheel)
            for child in widget.winfo_children():
                _bind_wheel(child)
        except tk.TclError:
            pass

    inner.bind("<Configure>", _sync)
    canvas.bind("<Configure>", _fit_inner)

    def _fill():
        for child in inner.winfo_children():
            try:
                child.destroy()
            except tk.TclError:
                pass
        if not remaining:
            tk.Label(inner, text="当前没有隐藏的壁纸。", bg=pal.card_bg, fg=pal.muted,
                     font=ui).pack(anchor="w", pady=int(8 * sc))
        else:
            for ent in remaining:
                row = tk.Frame(inner, bg=pal.card_bg)
                row.pack(fill="x", pady=int(3 * sc))
                sid = ent.get("sid")
                raw = str(ent.get("label") or sid or "")

                def _restore(s=sid):
                    try:
                        if on_restore(s) is False:
                            return
                    except Exception:
                        return
                    remaining[:] = [e for e in remaining if e.get("sid") != s]
                    if _alive(win):
                        _fill()

                FlatButton(row, text="恢复", command=_restore, bg=pal.elevated, fg=pal.ink,
                           hover_bg=pal.border_hl, hover_fg=pal.ink, font=ui,
                           padx=10, pady=3).pack(side="right")
                tk.Label(row, text=_clip_hidden_label(raw), bg=pal.card_bg, fg=pal.ink,
                         font=ui, anchor="w").pack(side="left", fill="x", expand=True)
        _bind_wheel(win)
        try:
            win.update_idletasks()
        except tk.TclError:
            pass
        _fit_inner()

    _fill()
    win.protocol("WM_DELETE_WINDOW", _close)
    win.bind("<Escape>", _close)
    try:
        win.grab_set()
        win.focus_set()
    except tk.TclError:
        pass
    win._hidden_canvas = canvas
    win._hidden_inner = inner
    win._hidden_scroll = vsb
    win._hidden_remaining = remaining
    return win
