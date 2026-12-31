# -*- coding: utf-8 -*-
"""统一模态对话框模块：全源体检、API KEY、壁纸历史、时段规则、标签与隐藏列表弹窗。"""
from wp_i18n import t as _trui
import threading
import time
import tkinter as tk
from tkinter import messagebox

import wp_const as _wp_const
from wp_const import APP_DISPLAY, CS
import wp_theme as _wp_theme
import wp_util as _wp_util
from wp_controls import RoundedButton, SegmentedControl, MiniStepper, ctrl_height
from wp_widgets import (
    _canvas_round_rect,
    SlimScrollbar, _close_existing_dialog, _register_dialog,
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


def _dialog_button(parent, label, command, variant="secondary"):
    """Theme-aware shared dialog action; preserve keyboard activation."""
    pal = _pal()
    return RoundedButton(parent, text=label, command=command, variant=variant,
                         bg=pal.card_bg, takefocus=True)


def _dialog_entry(parent, *, variable=None, show="", height=None):
    """Float a native editable Entry inside a palette-aware rounded outline."""
    pal, sc = _pal(), CS * _wscale()
    field = tk.Canvas(parent, width=int(230 * sc),
                      height=ctrl_height(_wscale()) + 2 if height is None else height,
                      bg=pal.card_bg, bd=0, highlightthickness=0)
    ent = tk.Entry(field, textvariable=variable, show=show, font=_df(13),
                   bg=pal.side_bg, fg=pal.ink, insertbackground=pal.ink,
                   relief="flat", bd=0, highlightthickness=0,
                   selectbackground=pal.brass, selectforeground=pal.accent_text)
    slot = field.create_window(0, 0, window=ent, anchor="w")

    def _draw_entry(_event=None):
        w, h, r = field.winfo_width(), field.winfo_height(), max(2, int(8 * sc))
        if min(w, h) < 4:
            return
        field.delete("surface")
        border = pal.brass if ent.focus_get() == ent else pal.hairline
        _canvas_round_rect(field, 0, 0, w-1, h-1, r, border, ("surface",))
        _canvas_round_rect(field, 1, 1, w-2, h-2, r-1, pal.side_bg, ("surface",))
        field.tag_lower("surface")
        field.coords(slot, r+2, h/2)
        field.itemconfigure(slot, width=max(1, w-2*r-4))

    field.bind("<Configure>", _draw_entry)
    field.bind("<Button-1>", lambda _e: ent.focus_set())
    for ev in ("<FocusIn>", "<FocusOut>"):
        ent.bind(ev, _draw_entry, add="+")
    return field, ent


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


def _style_native_caption(win, pal):
    """Tint native chrome where supported; keep system move/resize/close behavior."""
    if not _wp_const.IS_WIN:
        return
    try:
        import ctypes
        import ctypes.wintypes as wt
        hwnd = _wp_util._toplevel_hwnd(win)
        if not hwnd:
            return
        fn = ctypes.windll.dwmapi.DwmSetWindowAttribute
        fn.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
        fn.restype = ctypes.c_long

        def attr(index, value):
            data = wt.DWORD(value)
            return fn(hwnd, index, ctypes.byref(data), ctypes.sizeof(data))

        if attr(20, int(pal.is_dark)) != 0:
            attr(19, int(pal.is_dark))
        for index, color in ((35, pal.card_bg), (36, pal.ink)):
            r, g, b = win.winfo_rgb(color)
            attr(index, (r >> 8) | ((g >> 8) << 8) | ((b >> 8) << 16))
        _wp_util._set_window_icon(hwnd, _wp_const.ICO_FILE)
    except (AttributeError, OSError, ValueError, tk.TclError):
        pass


def _center_dialog(root, win, min_w=0, min_h=0):
    """将弹窗居中定位于父窗口，支持多屏负坐标并钳制右/下边界防飞出屏幕锁死。"""
    try:
        win.update_idletasks()
        _style_native_caption(win, _pal())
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
    win.title(_trui("全源体检结果", 'Source check results'))
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(18 * sc), _df(13)

    head = tk.Frame(win, bg=pal.card_bg)
    head.pack(fill="x", padx=pad, pady=(pad, int(8 * sc)))
    tk.Label(head, text=_trui(f"{APP_DISPLAY} · 全源体检", f'{APP_DISPLAY} · Source check'), bg=pal.card_bg, fg=pal.ink,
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
    tk.Label(foot, text=_trui(f"{summary}/{len(rows)} 项通过", f'{summary}/{len(rows)} passed'), bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(side="left")

    def _copy():
        try:
            txt = _trui(f"{APP_DISPLAY} 全源体检 @ {time.strftime('%H:%M')}\n", f"{APP_DISPLAY} Source check @ {time.strftime('%H:%M')}\n") + "\n".join(copy_text)
            win.clipboard_clear()
            win.clipboard_append(txt)
            cb_btn.configure(text=_trui("✓ 已复制", '✓ Copied'))
        except tk.TclError:
            pass

    def _close(_e=None):
        return _close_modal(win, release_grab=False)

    cb_btn = _dialog_button(foot, _trui("复制结果", "Copy results"), _copy)
    cb_btn.pack(side="right")
    _dialog_button(foot, _trui("关闭", "Close"), _close, "ghost").pack(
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
    win.title(_trui("配置图源 API KEY", 'Source API keys'))
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(20 * sc), _df(13)
    options = [(item["prefix"], item["name"]) for item in key_srcs]
    keys = [key for key, _ in options]
    state = {"prefix": prefix if prefix in keys else keys[0],
             "verified": False, "busy": False,
             "req_id": 0, "tested_value": None}

    head = tk.Frame(win, bg=pal.card_bg)
    head.pack(fill="x", padx=pad, pady=(pad, int(10 * sc)))
    tk.Label(head, text=_trui("配置图源 API KEY", 'Source API keys'), bg=pal.card_bg, fg=pal.ink,
             font=_df(16, bold=True)).pack(anchor="w")
    tk.Label(head, text=_trui("测试连接通过后才能保存", 'Test connection before saving'), bg=pal.card_bg, fg=pal.muted,
             font=_df(12)).pack(anchor="w", pady=(int(3 * sc), 0))

    body = tk.Frame(win, bg=pal.card_bg)
    body.pack(fill="both", expand=True, padx=pad)

    tk.Label(body, text=_trui("图源", 'Source'), bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(anchor="w", pady=(0, int(4 * sc)))
    def _on_pick(key):
        state["prefix"] = key
        state["req_id"] += 1
        state["busy"] = False
        try:
            test_btn.configure(text=_trui("测试连接", 'Test connection'), state="normal")
        except tk.TclError:
            pass
        _load_current()

    selector = SegmentedControl(body, options, value=state["prefix"], on_change=_on_pick,
                                bg=pal.card_bg, takefocus=True)
    selector.pack(anchor="w")

    hint_lbl = tk.Label(body, text="", bg=pal.card_bg, fg=pal.muted, font=_df(12),
                        justify="left", anchor="w", wraplength=int(460 * sc))
    hint_lbl.pack(fill="x", pady=(int(4 * sc), int(12 * sc)))

    tk.Label(body, text="API Key", bg=pal.card_bg, fg=pal.muted,
             font=ui).pack(anchor="w", pady=(0, int(4 * sc)))
    key_row = tk.Frame(body, bg=pal.card_bg)
    key_row.pack(fill="x")
    eye = _dialog_button(key_row, _trui("显示", "Show"), lambda: _toggle_eye())
    eye.pack(side="right", padx=(int(8 * sc), 0))
    field, ent = _dialog_entry(key_row, show="*", height=eye.winfo_reqheight())
    field.pack(side="left", fill="x", expand=True)

    def _toggle_eye():
        cur = ent.cget("show")
        ent.configure(show="" if cur else "*")
        eye.configure(text=_trui("隐藏", 'Hide') if cur else _trui("显示", 'Show'))

    test_btn = _dialog_button(body, _trui("测试连接", 'Test connection'), lambda: _on_test())
    test_btn.pack(anchor="e", pady=(int(10 * sc), 0))

    st_lbl = tk.Label(body, text="", bg=pal.card_bg, fg=pal.muted, font=_df(12),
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
        ent.configure(show="*")
        eye.configure(text=_trui("显示", "Show"))
        ent.delete(0, "end")
        ent.insert(0, str(cur or ""))
        for s in key_srcs:
            if s["prefix"] == p:
                # Registered legacy hints may be Chinese-only; keep the English dialog monolingual.
                fallback = key_hint_fallback.format(s["name"])
                hint_lbl.configure(text=_trui(s.get("key_hint") or fallback,
                                              s.get("key_hint_en") or fallback))
                break
        state["verified"] = bool(cur) and key_verified.get(p) == cur
        state["tested_value"] = str(cur) if state["verified"] else None
        _set_status(_trui("已保存的 KEY（可直接修改后重新测试）", 'Saved key. Edit and retest if needed.') if cur
                    else _trui("还没有填 KEY，请粘贴你注册得到的密钥", 'Paste your API key'),
                    pal.muted if cur else pal.warn)

    def _on_test():
        if state["busy"]:
            return
        p, v = state["prefix"], ent.get().strip()
        if not v:
            _set_status(_trui("还没填 KEY", 'Enter a key'), pal.warn)
            return
        state["req_id"] += 1
        req_id = state["req_id"]
        state["busy"] = True
        # A pending re-test must not inherit an earlier success for this value.
        state["verified"] = False
        state["tested_value"] = None
        if key_verified.get(p) == v:
            key_verified.pop(p, None)
        test_btn.configure(text=_trui("测试中…", 'Testing…'), state="disabled")
        _set_status(_trui("正在连接…", 'Connecting…'), pal.muted)

        def _work():
            try:
                ok, msg = verify_key(p, v)
                msg = str(msg or "").replace(v, "***")[:180]
            except Exception:
                ok, msg = False, _trui("连接测试失败，请重试", "Connection test failed. Try again.")
            post_ui(lambda: _done(ok, msg, v, req_id))

        def _done(ok, msg, val, req_id):
            if req_id != state["req_id"]:
                return
            state["busy"] = False
            try:
                if not win.winfo_exists():
                    return
                test_btn.configure(text=_trui("测试连接", 'Test connection'), state="normal")
            except tk.TclError:
                return
            if state["prefix"] != p:
                return
            if not ok and key_verified.get(p) == val:
                key_verified.pop(p, None)
            try:
                current = ent.get().strip()
            except tk.TclError:
                return
            if current != val:
                state["verified"] = False
                state["tested_value"] = None
                _set_status(_trui("KEY 已改动，请重新测试", 'Key changed. Test again.'), pal.warn)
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
                _set_status("✓ " + msg + _trui("，现在可以保存", '; ready to save'), pal.ok)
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
                _set_status(_trui("还没填 KEY，无法保存", 'Enter a key before saving'), pal.warn)
                return
            if not messagebox.askyesno(
                    _trui("移除 API KEY", 'Remove API key'),
                    _trui(f"确定移除 {sname} 已保存的 KEY 并停用该源？", f'Remove the saved {sname} key and disable this source?'),
                    parent=win):
                return
            if not commit_key(p, ""):
                _set_status(_trui("保存失败，请检查磁盘/权限后重试", 'Save failed. Check disk and permissions.'), pal.warn)
                return
            key_verified.pop(p, None)
            on_saved(sname, True)
            _on_close()
            return
        if state["busy"]:
            _set_status(_trui("测试连接进行中，请等待结果", 'Connection test in progress. Please wait.'), pal.muted)
            return
        if state.get("tested_value") is None or v != state["tested_value"]:
            state["verified"] = False
        if not state["verified"]:
            _set_status(_trui("请先点「测试连接」，验证通过后才能保存", 'Test the connection before saving'), pal.warn)
            return
        if not commit_key(p, v):
            _set_status(_trui("保存失败，请检查磁盘/权限后重试", 'Save failed. Check disk and permissions.'), pal.warn)
            return
        key_verified[p] = v
        on_saved(sname, False)
        _on_close()

    ent.bind("<Return>", lambda _e: _on_test())

    def _verify_on_edit(_e=None):
        if state.get("tested_value") is not None and ent.get().strip() != state["tested_value"]:
            state["verified"] = False

    for ev in ("<KeyRelease>", "<<Paste>>", "<<Cut>>", "<FocusOut>"):
        ent.bind(ev, _verify_on_edit, add="+")

    foot = tk.Frame(win, bg=pal.card_bg)
    foot.pack(fill="x", padx=pad, pady=(int(16 * sc), pad))
    _dialog_button(foot, _trui("保存", "Save"), _on_save, "primary").pack(side="right")
    _dialog_button(foot, _trui("取消", "Cancel"), _on_close, "ghost").pack(side="right", padx=(0, int(8 * sc)))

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
    win.title(_trui("壁纸历史", 'Wallpaper history'))
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(16 * sc), _df(13)
    tk.Label(win, text=_trui("选择一组后回退到该组（含当时各屏成品）", 'Select a set to restore all available displays'),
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
        lb.insert("end", "%s  %s%s" % (stamp, label, _trui(" · %d 屏", ' · %d displays') % nscr if nscr else ""))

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
            hint.configure(text=_trui("当前暂无可回退的历史记录", 'No history to restore'))
            return
        sel = list(lb.curselection())
        if not sel:
            hint.configure(text=_trui("先选中一组历史", 'Select a history set'))
            return
        idx = sel[0]
        if 0 <= idx < len(display):
            on_restore(display[idx])
            _close()
        else:
            hint.configure(text=_trui("当前暂无可回退的历史记录", 'No history to restore'))

    _dialog_button(btns, _trui("回退到该组", "Restore set"), do_restore, "primary").pack(side="left")
    if callable(on_undo):
        _dialog_button(btns, _trui("上一张", "Previous"), lambda: (on_undo(), _close())).pack(
            side="left", padx=(int(8 * sc), 0))
    _dialog_button(btns, _trui("关闭", "Close"), _close, "ghost").pack(side="right")
    if not display:
        hint.configure(text=_trui("还没有历史记录。成功换过壁纸后，这里会列出最近几组。", 'No history yet. Successful wallpaper changes will appear here.'))
        lb.insert("end", _trui("（暂无历史记录）", '(No history)'))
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
    win.title(_trui("添加时段规则", 'Add time rule'))
    win.configure(bg=pal.card_bg)
    win.transient(root)
    win.resizable(True, True)
    sc = CS * _wscale()
    pad, ui = int(18 * sc), _df(13)
    fv, tv, qv = tk.IntVar(value=21), tk.IntVar(value=24), tk.StringVar(value=_trui("夜空", 'night sky'))

    form = tk.Frame(win, bg=pal.card_bg)
    form.pack(fill="x", padx=pad, pady=(pad, int(6 * sc)))
    for i, lab in enumerate((_trui("开始（0-23）", 'Start (0–23)'), _trui("结束（0-23，24=次日）", 'End (0–23, 24=next day)'), _trui("主题词（山/海/夜空/极简…）", 'Theme (mountains, sea, night sky…)'))):
        tk.Label(form, text=lab, bg=pal.card_bg, fg=pal.muted, font=ui).grid(
            row=i, column=0, sticky="w", padx=(0, int(10 * sc)), pady=int(6 * sc))
    start = MiniStepper(form, variable=fv, from_=0, to=23, bg=pal.card_bg, strict=True)
    end = MiniStepper(form, variable=tv, from_=0, to=24, bg=pal.card_bg, strict=True)
    start.grid(row=0, column=1, sticky="w", pady=int(6 * sc))
    end.grid(row=1, column=1, sticky="w", pady=int(6 * sc))
    q_field, q_entry = _dialog_entry(form, variable=qv)
    q_field.grid(row=2, column=1, sticky="ew", pady=int(6 * sc))
    form.grid_columnconfigure(1, weight=1)

    tk.Label(win, text=_trui("开始>结束 视为跨午夜（如 21→2 表示 21:00–02:00）", 'Start > end crosses midnight (e.g. 21→2 is 21:00–02:00)'),
             bg=pal.card_bg, fg=pal.muted, font=ui, anchor="w").pack(
        fill="x", padx=pad, pady=(int(4 * sc), int(12 * sc)))

    def _close(_e=None):
        return _close_modal(win)

    validation = tk.Label(win, text="", bg=pal.card_bg, fg=pal.warn, font=ui, anchor="w")
    validation.pack(fill="x", padx=pad, pady=(0, int(4 * sc)))

    def _ok(_e=None):
        try:
            f = int(start.entry.get().strip())
            t = int(end.entry.get().strip())
        except (ValueError, tk.TclError):
            validation.configure(text=_trui("请输入整数小时", "Enter whole-number hours"))
            return "break"
        if not (0 <= f <= 23 and 0 <= t <= 24):
            validation.configure(text=_trui("开始须在 0–23，结束须在 0–24", "Start must be 0–23, end 0–24"))
            return "break"
        validation.configure(text="")
        if on_add(f, t, qv.get().strip()):
            _close()
        return "break"

    btns = tk.Frame(win, bg=pal.card_bg)
    btns.pack(fill="x", padx=pad, pady=(0, pad))
    _dialog_button(btns, _trui("保存", "Save"), _ok, "primary").pack(side="right")
    _dialog_button(btns, _trui("取消", "Cancel"), _close, "ghost").pack(
        side="right", padx=(0, int(8 * sc)))

    win.protocol("WM_DELETE_WINDOW", _close)
    for w in (win, q_entry, start.entry, end.entry):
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
    win, body = _dialog_shell(root, _trui("标签 / 分类", 'Tags / categories'), width=440, height=240, slot="tag")
    sc, ui = CS * _wscale(), _df(13)
    tk.Label(body, text=_trui("多个标签用逗号分隔，可当作分类筛选。", 'Separate tags with commas to filter the archive.'),
             bg=pal.card_bg, fg=pal.muted, font=ui).pack(
        anchor="w", pady=(int(8 * sc), int(6 * sc)))
    var = tk.StringVar(value=", ".join(current_tags) if current_tags else "")
    field, ent = _dialog_entry(body, variable=var)
    field.pack(fill="x", pady=(0, int(12 * sc)))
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

    _dialog_button(foot, _trui("保存", "Save"), _save, "primary").pack(side="right")
    _dialog_button(foot, _trui("取消", "Cancel"), _close, "ghost").pack(
        side="right", padx=(0, int(8 * sc)))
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
    win, body = _dialog_shell(root, _trui("隐藏列表", 'Hidden items'), width=460, height=360, slot="hidden")
    sc, ui = CS * _wscale(), _df(13)
    tk.Label(body, text=_trui("已隐藏的壁纸不会出现在网格里，收藏记录仍保留。点恢复即可回到图库。", 'Hidden wallpapers stay in your favorites. Restore them to show in the grid.'),
             bg=pal.card_bg, fg=pal.muted, font=ui,
             wraplength=int(400 * sc), justify="left").pack(
        anchor="w", pady=(int(8 * sc), int(8 * sc)))
    def _close(_e=None):
        return _close_modal(win)

    # 先固定底部关闭栏再挂载可滚动列表区，防止 175%/200% 高分屏下关闭按钮被裁出视口
    foot = tk.Frame(body, bg=pal.card_bg)
    foot.pack(side="bottom", fill="x", pady=(int(10 * sc), 0))
    _dialog_button(foot, _trui("关闭", "Close"), _close, "ghost").pack(side="right")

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
            tk.Label(inner, text=_trui("当前没有隐藏的壁纸。", 'No hidden wallpapers.'), bg=pal.card_bg, fg=pal.muted,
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

                _dialog_button(row, _trui("恢复", "Restore"), _restore).pack(side="right")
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
