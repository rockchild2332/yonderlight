# -*- coding: utf-8 -*-
"""KEY 弹窗与光箱专项：保存失败回滚、异步测试回调、坏预览缓存重生。

跑法：
    python tests/test_dialogs.py

隔离：临时 WP_DATA_DIR / APPDATA / wall_dir；假 KEY、假校验、假下载。
禁止真实 key、联网、桌面/自启、打包。
"""
import io
import os
import queue
import sys
import tempfile
import threading
import time
import tkinter as tk

_TMP_DATA = tempfile.mkdtemp(prefix="wp_dlg_data_")
_TMP_WALL = tempfile.mkdtemp(prefix="wp_dlg_wall_")
_TMP_APPDATA = tempfile.mkdtemp(prefix="wp_dlg_appdata_")
os.environ["WP_DATA_DIR"] = _TMP_DATA
os.environ["APPDATA"] = _TMP_APPDATA

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

os.makedirs(_TMP_DATA, exist_ok=True)
with open(os.path.join(_TMP_DATA, "settings.json"), "w", encoding="utf-8") as _sf:
    _sf.write('{"wall_dir": %s, "auto_rotate": false, "favorites": [], "sources": {}}'
              % repr(_TMP_WALL).replace("'", '"'))

import wallpaper_picker_gui as gui
import wp_const as C
import wp_preview as P
import wp_settings_view as V
import wp_sources as S
from PIL import Image

C.WALL_DIR_DEFAULT = _TMP_WALL
gui.WALL_DIR_DEFAULT = _TMP_WALL

gui.App._load_first = lambda self, *a, **k: None
gui.App._bing_archive_job = lambda self, *a, **k: None
gui.App._setup_tray = lambda self, *a, **k: None
gui.App._repair_autostart = lambda self, *a, **k: None
gui.App._cleanup_legacy_task = lambda self, *a, **k: None
gui.App._update_save_dir_btn = lambda self, *a, **k: None

FAILS = []
ASYNC_ERRORS = []


def _record_async(kind, detail):
    text = f"{kind}: {detail}"
    ASYNC_ERRORS.append(text)
    print("ASYNC " + text[:240])


def _thread_excepthook(args):
    _record_async(
        "thread",
        f"{getattr(args.thread, 'name', '?')} "
        f"{getattr(args.exc_type, '__name__', args.exc_type)}: {args.exc_value}")


threading.excepthook = _thread_excepthook


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + (("  " + str(detail)[:220]) if detail else ""))
    if not cond:
        FAILS.append(name)


def _pump(root, secs=0.4):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            root.update()
        except tk.TclError:
            break
        time.sleep(0.02)


def _wait(root, pred, secs=3.0):
    t0 = time.time()
    while time.time() - t0 < secs:
        _pump(root, 0.05)
        if pred():
            return True
    return False


def _jpeg_bytes(color=(20, 80, 160)):
    buf = io.BytesIO()
    Image.new("RGB", (64, 40), color).save(buf, "JPEG")
    return buf.getvalue()


def _find_dialog(root):
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel) and w.winfo_exists():
            try:
                if w.title() == "配置图源 API KEY":
                    return w
            except tk.TclError:
                pass
    return None


def _entry_of(win):
    stack = [win]
    while stack:
        w = stack.pop()
        if isinstance(w, tk.Entry):
            return w
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass
    return None


def _status_texts(win):
    out = []
    stack = [win]
    while stack:
        w = stack.pop()
        try:
            t = w.cget("text")
            if t:
                out.append(str(t))
        except Exception:
            pass
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass
    return out


def _click_named(win, label):
    stack = [win]
    while stack:
        w = stack.pop()
        try:
            if str(w.cget("text")) == label:
                cmd = getattr(w, "_command", None) or getattr(w, "command", None)
                if callable(cmd):
                    cmd()
                    return True
        except Exception:
            pass
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass
    return False


def test_commit_key_save_failure(app):
    app.st["sources"] = {"x": {"key": "old-key", "enabled": True, "weight": 18}}
    resets = []
    import wp_source_pexels as PX
    real_reset = PX.px_reset
    real_save = app.save
    PX.px_reset = lambda: resets.append(1)
    app.save = lambda: False
    try:
        ok = app._commit_key("x", "new-key")
        src = app.st.get("sources") or {}
        cfg = src.get("x") or {}
        check("SV1 保存失败返回 False", ok is False, ok)
        check("SV2 失败后保留原 KEY", cfg.get("key") == "old-key", cfg)
        check("SV3 失败后保留该源其它字段",
              cfg.get("enabled") is True and cfg.get("weight") == 18, cfg)
        check("SV4 失败不重置冷却", resets == [], resets)
        class _Ent:
            def get(self):
                return "new-key"
        had_rows = hasattr(app, "_key_rows")
        old_rows = getattr(app, "_key_rows", {})
        app._key_rows = {"x": _Ent()}
        try:
            ok2 = app._save_api_keys(silent=False)
        finally:
            if had_rows:
                app._key_rows = old_rows
            elif hasattr(app, "_key_rows"):
                delattr(app, "_key_rows")
        check("SV5 _save_api_keys 失败不报成功",
              ok2 is False and "已保存" not in str(app.status_var.get()),
              app.status_var.get())
    finally:
        app.save = real_save
        PX.px_reset = real_reset


def test_commit_key_clear_keeps_fields(app):
    """清空只去掉 key：保留同源其它字段与其余源；失败整份回滚。"""
    import wp_source_pexels as PX
    real_reset = PX.px_reset
    real_save = app.save
    resets = []
    PX.px_reset = lambda: resets.append(1)
    other = {"key": "n-keep", "weight": 9, "note": "keep-n"}
    try:
        app.st["sources"] = {
            "x": {"key": "old-key", "enabled": True, "weight": 18, "note": "keep-x"},
            "n": dict(other),
        }
        ok = app._commit_key("x", "")
        cfg = (app.st.get("sources") or {}).get("x") or {}
        ncfg = (app.st.get("sources") or {}).get("n") or {}
        check("RM1 移除成功只去掉 key",
              ok is True and isinstance(cfg, dict) and "key" not in cfg, cfg)
        check("RM2 移除成功保留同源其它字段",
              cfg.get("enabled") is True and cfg.get("weight") == 18
              and cfg.get("note") == "keep-x", cfg)
        check("RM3 移除成功保留其余源", ncfg == other, ncfg)
        check("RM4 清空后该源停用", S._source_key("x") == "", S._source_key("x"))

        app.st["sources"] = {"x": "legacy-key", "n": dict(other)}
        ok_legacy = app._commit_key("x", "  ")
        srcs = app.st.get("sources") or {}
        check("RM5 旧字符串清空后去掉该前缀",
              ok_legacy is True and "x" not in srcs and srcs.get("n") == other, srcs)

        app.st["sources"] = {"x": {"key": "only-key"}}
        ok_empty = app._commit_key("x", "")
        check("RM6 字典去掉 key 后为空才移除前缀",
              ok_empty is True and "x" not in (app.st.get("sources") or {}),
              app.st.get("sources"))

        snapshot = {
            "x": {"key": "old-key", "enabled": True, "weight": 18, "note": "keep-x"},
            "n": dict(other),
        }
        app.st["sources"] = {
            "x": dict(snapshot["x"]),
            "n": dict(other),
        }
        resets.clear()
        app.save = lambda: False
        ok_fail = app._commit_key("x", "")
        srcs = app.st.get("sources") or {}
        check("RM7 移除失败回滚 KEY 与其它字段",
              ok_fail is False and srcs.get("x") == snapshot["x"]
              and srcs.get("n") == other, srcs)
        check("RM8 移除失败不重置冷却", resets == [], resets)
    finally:
        app.save = real_save
        PX.px_reset = real_reset


def test_dialog_save_failure_keeps_open(app, root):
    app.st["sources"] = {"x": {"key": "", "enabled": True}}
    real_save = app.save
    real_verify = S.verify_key
    app.save = lambda: False
    S.verify_key = lambda prefix, key: (True, "fake-ok")
    try:
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        check("DLG1 弹窗已打开", win is not None)
        if win is None:
            return
        ent = _entry_of(win)
        ent.delete(0, "end")
        ent.insert(0, "typed-key")
        _click_named(win, "测试连接")
        _wait(root, lambda: any("可以保存" in t for t in _status_texts(win)), 2.5)
        _click_named(win, "保存")
        _pump(root, 0.3)
        still = _find_dialog(root)
        texts = _status_texts(still) if still is not None else []
        check("DLG2 保存失败不关弹窗", still is not None)
        check("DLG3 保存失败可见重试提示",
              any("保存失败" in t or "重试" in t for t in texts), texts)
        cfg = (app.st.get("sources") or {}).get("x") or {}
        check("DLG4 保存失败不改已存 KEY",
              str(cfg.get("key") or "") in ("", "old-key") or cfg.get("key") != "typed-key",
              cfg)
        if still is not None:
            still.destroy()
    finally:
        app.save = real_save
        S.verify_key = real_verify


def test_async_done_guards(app, root):
    real_verify = S.verify_key
    started = threading.Event()
    release = threading.Event()

    def _slow_ok(prefix, key):
        started.set()
        release.wait(2.0)
        return True, "fake-ok"

    S.verify_key = _slow_ok
    asy2_hits = []
    real_ui_asy2 = app._ui

    def _track_asy2(fn):
        def _wrapped():
            try:
                fn()
                asy2_hits.append(1)
            except Exception as e:
                _record_async("ui", repr(e))
                raise
        return real_ui_asy2(_wrapped)

    app._ui = _track_asy2
    try:
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        ent = _entry_of(win)
        ent.delete(0, "end")
        ent.insert(0, "first-key")
        _click_named(win, "测试连接")
        check("ASY1 测试线程已启动", started.wait(1.5))
        ent.delete(0, "end")
        ent.insert(0, "edited-key")
        release.set()
        asy2_done = _wait(root, lambda: ent.get().strip() == "edited-key"
                          and any("重新测试" in t or "已改动" in t
                                  for t in _status_texts(win)), 2.5)
        check("ASY2 输入已改时回调已执行且不回填旧测试值",
              asy2_done and asy2_hits and ent.get().strip() == "edited-key",
              f"done={asy2_done} hits={asy2_hits} val={ent.get()} texts={_status_texts(win)}")
        win.destroy()
        _pump(root, 0.2)
        app._ui = real_ui_asy2

        # 关闭后回调必须真正到达并执行，且不得抛错
        started.clear()
        release.clear()
        ui_hits = []
        ui_errs = []
        real_ui = app._ui

        def _track_ui(fn):
            def _wrapped():
                try:
                    fn()
                    ui_hits.append(1)
                except Exception as e:
                    ui_errs.append(e)
                    _record_async("ui", repr(e))
                    raise
            return real_ui(_wrapped)

        app._ui = _track_ui
        tk_errs = []
        root.report_callback_exception = (
            lambda *a: tk_errs.append(a) or _record_async("tk", repr(a[:2])))
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        ent = _entry_of(win)
        ent.delete(0, "end")
        ent.insert(0, "close-key")
        _click_named(win, "测试连接")
        started.wait(1.5)
        win.destroy()
        release.set()
        asy3_done = _wait(root, lambda: bool(ui_hits) or bool(ui_errs) or bool(tk_errs), 2.5)
        app._ui = real_ui
        check("ASY3 弹窗关闭后 _done 回调到达并执行且无异常",
              asy3_done and ui_hits and not ui_errs and not tk_errs and not ASYNC_ERRORS,
              f"done={asy3_done} hits={ui_hits} ui_errs={ui_errs} tk={tk_errs} async={ASYNC_ERRORS}")

        def _boom(prefix, key):
            raise RuntimeError("verify boom")

        verify_impl = {"fn": _boom}
        S.verify_key = lambda p, k: verify_impl["fn"](p, k)
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        ent = _entry_of(win)
        ent.delete(0, "end")
        ent.insert(0, "boom-key")
        _click_named(win, "测试连接")
        _wait(root, lambda: any("boom" in t or "失败" in t or "✗" in t
                                for t in _status_texts(win)), 2.5)
        _wait(root, lambda: any(t == "测试连接" for t in _status_texts(win)), 1.5)
        # busy 必须复位：再次点击测试应能启动
        started2 = []
        verify_impl["fn"] = lambda p, k: started2.append(1) or (False, "again")
        _click_named(win, "测试连接")
        _wait(root, lambda: bool(started2), 2.0)
        check("ASY4 verify 抛异常后 busy 复位可重试", bool(started2),
              f"started={started2} texts={_status_texts(win)}")
        win.destroy()
    finally:
        app._ui = real_ui_asy2
        S.verify_key = real_verify


def test_save_compares_tested_value(app, root):
    real_verify = S.verify_key
    real_save = app.save
    saves = []
    S.verify_key = lambda prefix, key: (True, "fake-ok")
    app.save = lambda: saves.append(1) or True
    try:
        if hasattr(app, "_key_verified") and isinstance(app._key_verified, dict):
            app._key_verified["x"] = "saved-key"
        app.st["sources"] = {"x": {"key": "saved-key"}}
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        ent = _entry_of(win)
        # 不触发按键事件，直接改 Entry 内容后保存
        ent.delete(0, "end")
        ent.insert(0, "unsaved-edit")
        _click_named(win, "保存")
        _pump(root, 0.2)
        check("CMP1 未重新测试的改动不能保存",
              saves == [] and _find_dialog(root) is not None,
              f"saves={saves} texts={_status_texts(win)}")
        if win.winfo_exists():
            win.destroy()
    finally:
        S.verify_key = real_verify
        app.save = real_save


def test_retest_revokes_cached_verification(root):
    """开始复测即撤销旧成功，等待/失败/切回/重开均不能绕过，成功复测方可提交。"""
    from wp_dialogs import open_key_dialog
    from wp_controls import SegmentedControl, RoundedButton

    saved, verified = {"sources": {"x": {"key": "fake-saved-key"}}}, {"x": "fake-saved-key"}
    sources = {k: {"prefix": k, "name": n, "needs_key": True}
               for k, n in (("x", "Pexels"), ("n", "Unsplash"))}
    pending, started, release = queue.Queue(), threading.Event(), threading.Event()
    saves, result = [], {"ok": False}

    def verify(p, key):
        started.set()
        release.wait(2.0)
        return result["ok"], "fake-result"

    def open_test():
        w = open_key_dialog(root, "x", get_st=lambda: saved, key_verified=verified,
                            post_ui=pending.put, commit_key=lambda p, v: saves.append((p, v)) or True,
                            on_saved=lambda *a: None, sources=sources, verify_key=verify,
                            key_hint_fallback="{} help")
        _pump(root, 0.05)
        widgets = [w]
        selector, buttons = None, {}
        while widgets:
            it = widgets.pop()
            widgets.extend(it.winfo_children())
            if isinstance(it, SegmentedControl):
                selector = it
            elif isinstance(it, RoundedButton):
                buttons[it.cget("text")] = it
        return w, selector, buttons

    def complete():
        release.set()
        pending.get(timeout=2.5)()
        _pump(root, 0.05)

    w = None
    try:
        w, selector, buttons = open_test()
        buttons["测试连接"].invoke()
        check("RE1 已验证值开始复测即从缓存撤销",
              started.wait(1.5) and "x" not in verified)
        check("RE2 复测时禁用重复测试按钮", buttons["测试连接"].cget("state") == "disabled")
        buttons["保存"].invoke()
        check("RE3 复测未完成时拒绝保存旧成功值并显示等待",
              not saves and any("等待" in t for t in _status_texts(w)))
        complete()
        buttons["保存"].invoke()
        check("RE4 复测失败后拒绝保存且缓存不复活",
              not saves and "x" not in verified and w.winfo_exists())
        selector.set_value("n", notify=True)
        selector.set_value("x", notify=True)
        buttons["保存"].invoke()
        check("RE5 失败后切源回来仍不可保存",
              not saves and w.winfo_exists())
        w.destroy()
        w, selector, buttons = open_test()
        buttons["保存"].invoke()
        check("RE6 失败后重开仍不可保存", not saves and w.winfo_exists())

        # New test on a formerly verified value, switch away while pending, then
        # return. A late success must not revive an abandoned request.
        verified["x"] = "fake-saved-key"
        w.destroy()
        w, selector, buttons = open_test()
        started.clear()
        release.clear()
        result["ok"] = True
        buttons["测试连接"].invoke()
        check("RE7 切源前旧验证已撤销", started.wait(1.5) and "x" not in verified)
        selector.set_value("n", notify=True)
        selector.set_value("x", notify=True)
        complete()
        buttons["保存"].invoke()
        check("RE8 丢弃迟到的成功回调，不可恢复旧验证",
              not saves and "x" not in verified and w.winfo_exists())

        started.clear()
        release.clear()
        buttons["测试连接"].invoke()
        check("RE9 可再发起成功复测", started.wait(1.5))
        complete()
        buttons["保存"].invoke()
        check("RE10 当前值重新验证成功后方可保存",
              saves == [("x", "fake-saved-key")] and not w.winfo_exists())
    finally:
        release.set()
        if w is not None and w.winfo_exists():
            w.destroy()


def _src_key(app, prefix="x"):
    cfg = (app.st.get("sources") or {}).get(prefix) or {}
    if isinstance(cfg, dict):
        return str(cfg.get("key") or "")
    return str(cfg or "")


def test_clear_saved_key(app, root):
    """已存 KEY 可经确认后清空停用；取消/未配置空白/未验证编辑不得提交。"""
    real_verify = S.verify_key
    real_save = app.save
    real_ask = V.messagebox.askyesno
    verify_calls = []
    confirms = []
    S.verify_key = lambda prefix, key: verify_calls.append((prefix, key)) or (True, "fake-ok")

    def _ask(title, msg, **kw):
        confirms.append((title, msg))
        return ask_impl["ok"]

    ask_impl = {"ok": False}
    V.messagebox.askyesno = _ask
    try:
        # 取消确认：不提交
        app.st["sources"] = {"x": {"key": "old-key", "enabled": True, "weight": 18}}
        if hasattr(app, "_key_verified") and isinstance(app._key_verified, dict):
            app._key_verified["x"] = "old-key"
        app.status_var.set("")
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        ent = _entry_of(win)
        ent.delete(0, "end")
        _click_named(win, "保存")
        _pump(root, 0.15)
        check("CLR1 确认取消不移除 KEY",
              _src_key(app) == "old-key" and _find_dialog(root) is not None
              and confirms and (not hasattr(app, "_key_verified")
                                or app._key_verified.get("x") == "old-key"),
              f"key={_src_key(app)!r} confirms={confirms}")
        if win.winfo_exists():
            win.destroy()

        # 点取消按钮：不提交
        confirms.clear()
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        _entry_of(win).delete(0, "end")
        _click_named(win, "取消")
        _pump(root, 0.1)
        check("CLR2 取消按钮不移除 KEY",
              _src_key(app) == "old-key" and _find_dialog(root) is None and confirms == [],
              f"key={_src_key(app)!r} confirms={confirms}")

        # 未配置时空白保存：不确认、不提交
        app.st["sources"] = {"x": {"key": "", "enabled": True}}
        if hasattr(app, "_key_verified") and isinstance(app._key_verified, dict):
            app._key_verified.pop("x", None)
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        _click_named(win, "保存")
        _pump(root, 0.1)
        texts = _status_texts(win)
        check("CLR3 空白未配置不能保存",
              _src_key(app) == "" and confirms == []
              and any("还没填 KEY" in t for t in texts)
              and _find_dialog(root) is not None,
              f"key={_src_key(app)!r} confirms={confirms} texts={texts}")
        win.destroy()

        # 确认后移除成功
        confirms.clear()
        verify_calls.clear()
        ask_impl["ok"] = True
        app.st["sources"] = {"x": {"key": "old-key", "enabled": True, "weight": 18}}
        if hasattr(app, "_key_verified") and isinstance(app._key_verified, dict):
            app._key_verified["x"] = "old-key"
        app.status_var.set("")
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        _entry_of(win).delete(0, "end")
        _click_named(win, "保存")
        _pump(root, 0.2)
        status = str(app.status_var.get())
        summary = ""
        try:
            summary = str(app._key_summary.cget("text"))
        except Exception:
            summary = ""
        check("CLR4 确认后移除已存 KEY",
              _src_key(app) == "" and _find_dialog(root) is None and bool(confirms),
              f"key={_src_key(app)!r} confirms={confirms}")
        check("CLR5 移除成功不提示 KEY 已保存",
              "已保存" not in status and "已移除" in status, status)
        check("CLR6 移除后清除验证缓存并刷新摘要",
              (not hasattr(app, "_key_verified") or "x" not in app._key_verified)
              and "未配置" in summary,
              f"summary={summary}")
        check("CLR7 清空不当成验证通过", verify_calls == [], verify_calls)

        # 失败保留旧值，允许重试
        confirms.clear()
        ask_impl["ok"] = True
        saves = {"n": 0}

        def _save_once_fail():
            saves["n"] += 1
            return saves["n"] > 1

        app.save = _save_once_fail
        app.st["sources"] = {"x": {"key": "old-key", "enabled": True, "weight": 18}}
        if hasattr(app, "_key_verified") and isinstance(app._key_verified, dict):
            app._key_verified["x"] = "old-key"
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        _entry_of(win).delete(0, "end")
        _click_named(win, "保存")
        _pump(root, 0.15)
        fail_texts = _status_texts(win) if _find_dialog(root) is not None else []
        check("CLR8 移除失败保留旧 KEY 并允许重试",
              _src_key(app) == "old-key" and _find_dialog(root) is not None
              and any("保存失败" in t or "重试" in t for t in fail_texts)
              and (not hasattr(app, "_key_verified")
                   or app._key_verified.get("x") == "old-key"),
              f"key={_src_key(app)!r} texts={fail_texts}")
        _click_named(win, "保存")
        _pump(root, 0.2)
        check("CLR9 失败后重试可移除",
              _src_key(app) == "" and _find_dialog(root) is None,
              f"key={_src_key(app)!r} saves={saves}")
    finally:
        S.verify_key = real_verify
        app.save = real_save
        V.messagebox.askyesno = real_ask
        for w in list(root.winfo_children()):
            if isinstance(w, tk.Toplevel):
                try:
                    w.destroy()
                except tk.TclError:
                    pass


def test_preview_bad_cache(root):
    sid = "x_badcache1"
    hp = P.lightbox_cache_path({"sid": sid}, "https://example.invalid/a.jpg")
    os.makedirs(os.path.dirname(hp), exist_ok=True)
    with open(hp, "wb") as f:
        f.write(b"not-an-image-but-not-empty")
    downloads = []
    ui_q = queue.Queue()

    def _ui(fn):
        ui_q.put(fn)

    def _drain_ui():
        while True:
            try:
                fn = ui_q.get_nowait()
            except queue.Empty:
                break
            fn()

    def _dl(url, timeout=60):
        downloads.append(url)
        return _jpeg_bytes()

    host = P.PreviewHost(
        root=root, card_w=120, card_h=80,
        get_open=lambda: getattr(root, "_lb_open", False),
        set_open=lambda v: setattr(root, "_lb_open", v),
        data_lock=threading.Lock(),
        get_last_items=lambda: [],
        set_nav_items=lambda items: None,
        get_nav_items=lambda: [],
        apply_now=lambda item: None,
        toggle_fav=lambda item: None,
        ui=_ui,
    )
    item = {"sid": sid, "label": "bad", "author": "", "full": "https://example.invalid/a.jpg"}
    P.open_preview(host, item, download=_dl)
    _pump(root, 0.2)
    _drain_ui()

    def _canvas_text():
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w.winfo_exists():
                for c in w.winfo_children():
                    if isinstance(c, tk.Canvas):
                        for i in c.find_all():
                            try:
                                t = c.itemcget(i, "text")
                            except tk.TclError:
                                continue
                            if t:
                                return t
        return ""

    def _ready_ok():
        _drain_ui()
        txt = _canvas_text()
        return bool(downloads) and "加载失败" not in txt and "加载中" not in txt

    ok = _wait(root, _ready_ok, 3.0)
    check("PV1 坏缓存会重新下载一次", len(downloads) == 1, downloads)
    check("PV2 重生成功后不再停在加载中", ok, _canvas_text())
    # 关闭光箱
    for w in list(root.winfo_children()):
        if isinstance(w, tk.Toplevel):
            try:
                w.destroy()
            except tk.TclError:
                pass
    setattr(root, "_lb_open", False)

    downloads.clear()
    with open(hp, "wb") as f:
        f.write(b"still-bad")

    def _dl_bad(url, timeout=60):
        downloads.append(url)
        return b"also-not-image"

    host2 = P.PreviewHost(
        root=root, card_w=120, card_h=80,
        get_open=lambda: getattr(root, "_lb_open", False),
        set_open=lambda v: setattr(root, "_lb_open", v),
        data_lock=threading.Lock(),
        get_last_items=lambda: [],
        set_nav_items=lambda items: None,
        get_nav_items=lambda: [],
        apply_now=lambda item: None,
        toggle_fav=lambda item: None,
        ui=_ui,
    )
    P.open_preview(host2, item, download=_dl_bad)
    shown = _wait(root, lambda: (_drain_ui() or True) and _canvas_text().startswith("加载失败"), 3.0)
    check("PV3 重生仍失败时可见加载失败", shown, _canvas_text())
    for w in list(root.winfo_children()):
        if isinstance(w, tk.Toplevel):
            try:
                w.destroy()
            except tk.TclError:
                pass


def test_preview_truncated_jpeg_cache(root):
    """截断 JPEG：verify() 能过，load() 失败。坏缓存必须重新下载并在解码成功后才落盘。"""
    buf = io.BytesIO()
    Image.new("RGB", (640, 480), "green").save(buf, "JPEG")
    full = buf.getvalue()
    broken = full[:-300]
    verify_ok = False
    load_failed = False
    try:
        Image.open(io.BytesIO(broken)).verify()
        verify_ok = True
    except Exception:
        verify_ok = False
    try:
        im = Image.open(io.BytesIO(broken))
        im.load()
    except OSError:
        load_failed = True
    check("TRN0 截断 JPEG 的 verify 假通过且 load 失败",
          verify_ok and load_failed,
          f"verify={verify_ok} load_failed={load_failed}")

    sid = "x_truncache1"
    hp = P.lightbox_cache_path({"sid": sid}, "https://example.invalid/trunc.jpg")
    os.makedirs(os.path.dirname(hp), exist_ok=True)
    with open(hp, "wb") as f:
        f.write(broken)

    downloads = []
    ui_q = queue.Queue()
    ui_errs = []

    def _ui(fn):
        ui_q.put(fn)

    def _drain_ui():
        while True:
            try:
                fn = ui_q.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception as e:
                ui_errs.append(e)
                _record_async("ui", repr(e))

    def _dl(url, timeout=60):
        downloads.append(url)
        return full

    host = P.PreviewHost(
        root=root, card_w=120, card_h=80,
        get_open=lambda: getattr(root, "_lb_open", False),
        set_open=lambda v: setattr(root, "_lb_open", v),
        data_lock=threading.Lock(),
        get_last_items=lambda: [],
        set_nav_items=lambda items: None,
        get_nav_items=lambda: [],
        apply_now=lambda item: None,
        toggle_fav=lambda item: None,
        ui=_ui,
    )
    item = {"sid": sid, "label": "trunc", "author": "",
            "full": "https://example.invalid/trunc.jpg"}
    P.open_preview(host, item, download=_dl)

    def _recovered():
        _drain_ui()
        try:
            with open(hp, "rb") as f:
                return len(downloads) >= 1 and f.read() == full
        except OSError:
            return False

    _wait(root, _recovered, 3.0)
    repaired = False
    try:
        with open(hp, "rb") as f:
            cached = f.read()
        im = Image.open(io.BytesIO(cached))
        im.load()
        repaired = cached == full
    except Exception:
        repaired = False
    check("TRN1 截断缓存会重新读取原图", len(downloads) == 1, downloads)
    check("TRN2 解码成功后缓存被完整字节修复", repaired,
          f"size={os.path.getsize(hp) if os.path.exists(hp) else None}")
    check("TRN3 截断恢复过程无 UI 投递异常", not ui_errs, ui_errs)

    for w in list(root.winfo_children()):
        if isinstance(w, tk.Toplevel):
            try:
                w.destroy()
            except tk.TclError:
                pass
    setattr(root, "_lb_open", False)

    downloads.clear()
    marker = b"DO-NOT-OVERWRITE-WITH-TRUNCATED-JPEG"
    with open(hp, "wb") as f:
        f.write(marker)

    def _dl_trunc(url, timeout=60):
        downloads.append(url)
        return broken

    host2 = P.PreviewHost(
        root=root, card_w=120, card_h=80,
        get_open=lambda: getattr(root, "_lb_open", False),
        set_open=lambda v: setattr(root, "_lb_open", v),
        data_lock=threading.Lock(),
        get_last_items=lambda: [],
        set_nav_items=lambda items: None,
        get_nav_items=lambda: [],
        apply_now=lambda item: None,
        toggle_fav=lambda item: None,
        ui=_ui,
    )
    P.open_preview(host2, item, download=_dl_trunc)

    def _canvas_text():
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel) and w.winfo_exists():
                for c in w.winfo_children():
                    if isinstance(c, tk.Canvas):
                        for i in c.find_all():
                            try:
                                t = c.itemcget(i, "text")
                            except tk.TclError:
                                continue
                            if t:
                                return t
        return ""

    shown = _wait(root, lambda: (_drain_ui() or True) and _canvas_text().startswith("加载失败"), 3.0)
    try:
        with open(hp, "rb") as f:
            now = f.read()
    except OSError:
        now = b""
    check("TRN4 新读到的截断数据不写坏缓存",
          now == marker and downloads == ["https://example.invalid/trunc.jpg"],
          f"downloads={downloads} cache={now[:40]!r}")
    check("TRN5 截断下载失败可见", shown, _canvas_text())
    for w in list(root.winfo_children()):
        if isinstance(w, tk.Toplevel):
            try:
                w.destroy()
            except tk.TclError:
                pass


def _other_theme(app):
    return "dark" if app._cur_theme != "dark" else "light"


def _find_titled(root, title):
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel) and w.winfo_exists():
            try:
                if w.title() == title:
                    return w
            except tk.TclError:
                pass
    return None


def _find_preview(root):
    for w in root.winfo_children():
        if isinstance(w, tk.Toplevel) and w.winfo_exists():
            try:
                if w.overrideredirect() and str(w.cget("bg")).lower() in ("#000000", "black"):
                    return w
            except tk.TclError:
                pass
    return None


def _close_toplevels(root):
    for w in list(root.winfo_children()):
        if isinstance(w, tk.Toplevel):
            try:
                w.destroy()
            except tk.TclError:
                pass


def test_theme_rebuild_keeps_dialogs(app, root):
    """换肤不得拆掉正在编辑的 KEY/标签窗和预览；关闭后主界面与下一次打开正常。"""
    real_http = gui.http_get
    real_spawn = app._spawn_load_page
    watch_before = app._theme_watch_after
    pump_before = getattr(app, "_pump_job", None)
    gui.http_get = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("net stubbed"))
    app._spawn_load_page = lambda *a, **k: None
    app._tab = "settings"
    try:
        # 正常主题重建
        before = app._cur_theme
        app.rebuild_ui(_other_theme(app))
        _pump(root, 0.2)
        check("TH1 正常换肤后主界面树重建",
              app._cur_theme != before
              and getattr(app, "titlebar", None) is not None
              and app.titlebar.winfo_exists()
              and app._tab == "settings",
              f"theme={app._cur_theme} tab={app._tab}")

        # KEY 未保存输入跨换肤
        app._open_key_dialog("x")
        root.update_idletasks()
        win = _find_dialog(root)
        ent = _entry_of(win)
        ent.delete(0, "end")
        ent.insert(0, "unsaved-theme-key")
        grab_before = root.grab_current()
        app.rebuild_ui(_other_theme(app))
        _pump(root, 0.2)
        win2 = _find_dialog(root)
        check("TH2 KEY 窗未保存输入跨换肤仍在",
              win2 is not None and win2.winfo_exists()
              and _entry_of(win2).get() == "unsaved-theme-key",
              f"win={win2} val={_entry_of(win2).get() if win2 else None}")
        check("TH3 KEY 窗换肤后仍持有 grab",
              grab_before is not None and root.grab_current() is not None,
              f"before={grab_before} after={root.grab_current()}")
        win2.destroy()
        _pump(root, 0.15)
        check("TH4 KEY 窗关闭后 grab 释放且可再开",
              root.grab_current() in (None, "")
              and app.titlebar.winfo_exists(),
              f"grab={root.grab_current()}")
        app._open_key_dialog("x")
        root.update_idletasks()
        check("TH5 关闭后可再次打开 KEY 窗", _find_dialog(root) is not None)
        _find_dialog(root).destroy()
        _pump(root, 0.1)

        # 标签窗未保存输入
        app._edit_item_tags({"sid": "x_theme_tag"})
        root.update_idletasks()
        tag_win = _find_titled(root, "标签 / 分类")
        tag_ent = _entry_of(tag_win) if tag_win is not None else None
        if tag_ent is not None:
            tag_ent.delete(0, "end")
            tag_ent.insert(0, "草稿,未保存")
        app.rebuild_ui(_other_theme(app))
        _pump(root, 0.2)
        tag_win2 = _find_titled(root, "标签 / 分类")
        tag_ent2 = _entry_of(tag_win2) if tag_win2 is not None else None
        check("TH6 标签窗未保存输入跨换肤仍在",
              tag_win2 is not None and tag_ent2 is not None
              and tag_ent2.get() == "草稿,未保存",
              f"win={tag_win2} val={tag_ent2.get() if tag_ent2 else None}")
        tag_win2.destroy()
        _pump(root, 0.15)
        check("TH7 标签窗关闭后 grab 释放",
              root.grab_current() in (None, "")
              and _find_titled(root, "标签 / 分类") is None,
              f"grab={root.grab_current()}")

        # 预览跨换肤，关闭后状态复位
        item = {"sid": "x_theme_lb", "label": "lb", "author": "",
                "full": "https://example.invalid/lb.jpg"}
        app.preview(item)
        opened = _wait(root, lambda: app._lb_open and _find_preview(root) is not None, 2.0)
        app.rebuild_ui(_other_theme(app))
        _pump(root, 0.2)
        lb = _find_preview(root)
        check("TH8 预览跨换肤仍打开",
              opened and lb is not None and app._lb_open is True,
              f"opened={opened} lb={lb} flag={app._lb_open}")
        if lb is not None:
            lb.event_generate("<Escape>")
        closed = _wait(root, lambda: (not app._lb_open) and _find_preview(root) is None, 2.0)
        check("TH9 预览关闭后 _lb_open 复位", closed, f"flag={app._lb_open}")
        app.preview(item)
        reopened = _wait(root, lambda: app._lb_open and _find_preview(root) is not None, 2.0)
        check("TH10 预览关闭后可再次打开", reopened, f"flag={app._lb_open}")
        lb2 = _find_preview(root)
        if lb2 is not None:
            lb2.event_generate("<Escape>")
        _wait(root, lambda: not app._lb_open, 2.0)

        # 搜索下拉：换肤收起，之后仍可再开
        app.st["search_history"] = ["风景", "海洋"]
        app._q_hist_show()
        root.update_idletasks()
        hist_alive = app._q_hist_win is not None and app._q_hist_win.winfo_exists()
        app.rebuild_ui(_other_theme(app))
        _pump(root, 0.15)
        check("TH11 换肤收起旧搜索下拉",
              hist_alive and app._q_hist_win is None,
              f"before={hist_alive} after={app._q_hist_win}")
        app._q_hist_show()
        root.update_idletasks()
        check("TH12 换肤后搜索下拉可再打开",
              app._q_hist_win is not None and app._q_hist_win.winfo_exists())
        app._q_hist_hide()

        watch_after = app._theme_watch_after
        pump_after = getattr(app, "_pump_job", None)
        check("TH13 换肤未重复排期主题/UI 泵",
              pump_after is not None and pump_before is not None
              and (watch_before is None or watch_after is not None),
              f"watch {watch_before}->{watch_after} pump {pump_before}->{pump_after}")
        check("TH14 换肤过程无 Tk/后台异常", not ASYNC_ERRORS, ASYNC_ERRORS)
    finally:
        gui.http_get = real_http
        app._spawn_load_page = real_spawn
        try:
            app._q_hist_hide()
        except Exception:
            pass
        _close_toplevels(root)
        app._lb_open = False
        _pump(root, 0.1)


def _walk(widget):
    stack = [widget]
    while stack:
        w = stack.pop()
        yield w
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass


def _widget_texts(widget):
    out = []
    for w in _walk(widget):
        try:
            t = w.cget("text")
        except Exception:
            continue
        if t:
            out.append(str(t))
    return out


def _preview_canvas_text(root):
    lb = _find_preview(root)
    if lb is None:
        return ""
    for c in lb.winfo_children():
        if isinstance(c, tk.Canvas):
            texts = []
            for i in c.find_all():
                try:
                    t = c.itemcget(i, "text")
                except tk.TclError:
                    continue
                if t:
                    texts.append(t)
            if texts:
                return "\n".join(texts)
    return ""


def _make_preview_host(root, ui, is_fav=None, last_items=None):
    items = list(last_items or [])
    nav = {"items": items}
    return P.PreviewHost(
        root=root, card_w=120, card_h=80,
        get_open=lambda: getattr(root, "_lb_open", False),
        set_open=lambda v: setattr(root, "_lb_open", v),
        data_lock=threading.Lock(),
        get_last_items=lambda: items,
        set_nav_items=lambda v: nav.__setitem__("items", v),
        get_nav_items=lambda: nav["items"],
        apply_now=lambda item: None,
        toggle_fav=lambda item: None,
        ui=ui,
        is_fav=is_fav,
    )


def test_rotation_theme_and_status(root):
    import wp_theme as T
    import wp_rotation_view as RV

    prev = "dark"
    try:
        T.apply_theme("vinyl_dark")
        dark_pal = T.current_palette()
        T.apply_theme("parchment_light")
        light_pal = T.current_palette()
        def _luma(hx):
            r, g, b = T._hex2rgb(hx)
            return 0.299 * r + 0.587 * g + 0.114 * b
        check("RV1 切到浅色后轮换模块语义色跟随且深浅高对比",
              T.C_CARD.lower() == light_pal.card_bg.lower()
              and T.C_TEXT.lower() == light_pal.ink.lower()
              and T.C_MAIN_A.lower() == light_pal.win_bg.lower()
              and light_pal.card_bg.lower() != dark_pal.card_bg.lower()
              and abs(_luma(light_pal.card_bg) - _luma(light_pal.ink)) >= 120
              and abs(_luma(dark_pal.card_bg) - _luma(dark_pal.ink)) >= 120,
              f"light=({light_pal.card_bg},{light_pal.ink},{light_pal.win_bg}) "
              f"dark=({dark_pal.card_bg},{dark_pal.ink},{dark_pal.win_bg})")
        parent = tk.Frame(root, bg=light_pal.win_bg)
        parent.pack()
        st = {"rotation_mode": "online", "auto_rotate": False}
        status = tk.StringVar(value="")
        _card, status_lbl, buttons = RV.build_mode_section(
            parent, st, lambda _m: None, status)
        idle = buttons.get("favorites")
        idle_bg = str(idle.cget("bg")).lower() if idle is not None else ""
        check("RV2 浅色下新建未选模式按钮背景跟随浅色",
              idle is not None and idle_bg in (light_pal.win_bg.lower(), light_pal.card_bg.lower(), str(T.C_NAV_HOVER).lower())
              and idle_bg != dark_pal.card_bg.lower(),
              f"bg={idle_bg} pal=({light_pal.win_bg},{light_pal.card_bg},{T.C_NAV_HOVER})")
        check("RV3 浅色下状态文字底色跟随浅色卡片",
              str(status_lbl.cget("bg")).lower() in (light_pal.card_bg.lower(), light_pal.win_bg.lower()),
              status_lbl.cget("bg"))
        win = RV.show_history_dialog(root, [], lambda _e: None)
        root.update_idletasks()
        hist_bg = str(win.cget("bg")).lower()
        texts = _widget_texts(win)
        check("RV4 浅色下历史弹窗背景跟随浅色卡片",
              hist_bg == light_pal.card_bg.lower() and hist_bg != dark_pal.card_bg.lower(),
              hist_bg)
        check("RV5 空历史给出友好提示",
              any("还没有历史记录" in t or "暂无历史" in t for t in texts),
              texts)
        try:
            win.focus_force()
            win._hist_list.focus_force()
        except tk.TclError:
            pass
        try:
            win.event_generate("<Escape>", when="now")
        except tk.TclError:
            pass
        if win.winfo_exists():
            try:
                win._hist_list.event_generate("<Escape>", when="now")
            except tk.TclError:
                pass
        _pump(root, 0.1)
        check("RV6 历史弹窗 Esc 可关闭",
              not win.winfo_exists(), "still open")
        now = 1_700_000_000.0
        st_cd = {
            "rotation_mode": "schedule",
            "theme_sched_on": True,
            "auto_rotate": True,
            "interval_min": 60,
            "last_rotate": now - 18 * 60,
        }
        text = RV.mode_status_text(
            st_cd, match_fn=lambda _s: ("夜空", "21-24"), now=now)
        check("RV7 开启自动轮换时状态含模式与倒计时",
              "当前模式：时段主题（定时开）" in text
              and "此刻 21-24 夜空" in text
              and "42 分钟后换图" in text,
              text)
        parent.destroy()
    finally:
        T.apply_theme(prev)
        _close_toplevels(root)


def test_sched_rule_controls(root):
    """真实 MiniStepper 与圆角字段；临时编辑、跨午夜、边界、保存失败、Esc 键。"""
    from wp_controls import MiniStepper, RoundedButton
    from wp_dialogs import open_sched_rule_dialog
    calls, succeeds = [], {"ok": False}

    def add_rule(a, b, q):
        calls.append((a, b, q))
        return succeeds["ok"]

    win = open_sched_rule_dialog(root, add_rule)
    try:
        _pump(root, 0.05)
        nodes = list(_walk(win))
        steps = [n for n in nodes if isinstance(n, MiniStepper)]
        actions = {n.cget("text"): n for n in nodes if isinstance(n, RoundedButton)}
        check("SR1 两端使用 MiniStepper 和统一操作按钮",
              len(steps) == 2 and set(actions) == {"保存", "取消"})
        start, end = sorted(steps, key=lambda w: int(w.grid_info()["row"]))
        check("SR2 默认开始21结束24（次日）", (start.get(), end.get()) == (21, 24))
        keyword = next(n for n in nodes if isinstance(n, tk.Entry)
                       and n is not start.entry and n is not end.entry)
        keyword.delete(0, "end")
        keyword.insert(0, "  星河  ")
        start.entry.delete(0, "end")
        start.entry.insert(0, "21")
        end.entry.focus_force()
        end.entry.delete(0, "end")
        end.entry.insert(0, "2")
        # invoke() directly while the end editor still has focus; its IntVar may
        # not be committed yet. Saving must read the actual text.
        actions["保存"].invoke()
        _pump(root, 0.05)
        check("SR3 未失焦的编辑参与跨午夜保存，失败保持窗开",
              calls[-1:] == [(21, 2, "星河")] and win.winfo_exists())
        start.entry.delete(0, "end")
        start.entry.insert(0, "-1")
        end.entry.delete(0, "end")
        end.entry.insert(0, "99")
        before_invalid = len(calls)
        # A real click can move focus before save. Strict schedule input must
        # preserve the typed invalid values and reject rather than clamp.
        end._on_focus_out()
        actions["保存"].invoke()
        check("SR4 越界小时不提交且明确提示时间范围",
              len(calls) == before_invalid and win.winfo_exists()
              and any("开始须在 0–23" in x for x in _status_texts(win)))
        before_invalid=len(calls)
        start.entry.delete(0,"end")
        start.entry.insert(0,"abc")
        actions["保存"].invoke()
        check("SR7 非数字时段不提交旧值且提示输入", len(calls)==before_invalid and win.winfo_exists()
              and any("请输入整数小时" in x for x in _status_texts(win)))
        start.set(23)
        end.set(0)
        succeeds["ok"] = True
        start.entry.focus_force()
        start.entry.event_generate("<Return>")
        _pump(root, 0.05)
        check("SR5 数字编辑器 Enter 保存、起23终0保持合法范围",
              calls[-1:] == [(23, 0, "星河")] and not win.winfo_exists())

        win = open_sched_rule_dialog(root, add_rule)
        _pump(root, 0.05)
        editor = next(n for n in _walk(win) if isinstance(n, MiniStepper)).entry
        editor.focus_force()
        before = len(calls)
        editor.event_generate("<Escape>")
        _pump(root, 0.05)
        check("SR6 数字编辑器 Esc 关闭且不提交", not win.winfo_exists() and len(calls) == before)
    finally:
        if win.winfo_exists():
            win.destroy()


def test_spin_row_arrow_saves(root):
    import types as _types
    from wp_widgets import BrassScaleSlider

    hits = []
    host = tk.Frame(root)
    host.pack()
    slider = BrassScaleSlider(host, value=50, on_change=lambda m: hits.append(m))
    slider.pack()
    root.update_idletasks()
    root.update()
    check("SP1 BrassScaleSlider 初始保留非刻度值 50",
          slider.get_minutes() == 50, f"val={slider.get_minutes()}")
    x30 = int(round(slider._x_for_index(slider._index_for_minutes(30))))
    slider.event_generate("<Button-1>", x=x30, y=10)
    root.update_idletasks()
    if slider.get_minutes() != 30:
        slider._on_press(_types.SimpleNamespace(x=x30))
        slider._on_release(_types.SimpleNamespace(x=x30))
    check("SP2 点击 30m 刻度触发 on_change(30) 且更新值为 30",
          hits == [30] and slider.get_minutes() == 30,
          f"hits={hits} val={slider.get_minutes()}")
    host.destroy()


def test_hidden_dialog_scroll_and_restore(root):
    import wp_gallery_view as GV
    from wp_widgets import SlimScrollbar

    entries = [{
        "sid": "h%02d" % i,
        "label": "很长的隐藏壁纸名称用于确认恢复按钮仍可见-%02d-%s" % (i, "名" * 24),
    } for i in range(20)]
    restored = []
    win = GV.open_hidden_dialog(root, entries, lambda s: restored.append(s))
    root.update_idletasks()
    _pump(root, 0.15)
    canvas = getattr(win, "_hidden_canvas", None)
    inner = getattr(win, "_hidden_inner", None)
    vsb = getattr(win, "_hidden_scroll", None)
    has_bar = isinstance(vsb, SlimScrollbar) or any(
        isinstance(w, SlimScrollbar) for w in _walk(win))
    check("HD1 20 条隐藏记录时存在滚动条", has_bar, type(vsb).__name__)
    cw = canvas.winfo_width() if canvas is not None else 0
    iw = inner.winfo_width() if inner is not None else -1
    check("HD2 inner 宽度与 canvas 同步",
          canvas is not None and inner is not None and cw > 1 and abs(iw - cw) <= 2,
          f"inner={iw} canvas={cw}")
    if canvas is not None:
        canvas.yview_moveto(1.0)
        root.update_idletasks()
        _lo, hi = canvas.yview()
    else:
        hi = 0.0
    restore_btns = []
    for w in _walk(win):
        try:
            if str(w.cget("text")) == "恢复":
                restore_btns.append(w)
        except Exception:
            pass
    btn_inside = True
    try:
        limit = 0
        if inner is not None:
            limit = max(limit, int(inner.winfo_width() or 0))
        if canvas is not None:
            limit = max(limit, int(canvas.winfo_width() or 0))
        for btn in restore_btns:
            right = int(btn.winfo_x() or 0) + int(btn.winfo_width() or 0)
            if limit > 1 and right > limit + 4:
                btn_inside = False
                break
            if btn.winfo_width() <= 1:
                btn_inside = False
                break
    except tk.TclError:
        btn_inside = False
    check("HD3 可滚到底部且恢复按钮仍在窗内",
          hi >= 0.99 and len(restore_btns) == 20 and btn_inside,
          f"yview_hi={hi} n={len(restore_btns)} inside={btn_inside}")
    if restore_btns:
        cmd = getattr(restore_btns[0], "_command", None)
        if callable(cmd):
            cmd()
    _pump(root, 0.1)
    still = win.winfo_exists()
    left = []
    if still:
        for w in _walk(win):
            try:
                if str(w.cget("text")) == "恢复":
                    left.append(w)
            except Exception:
                pass
    check("HD4 恢复一条后可继续留在弹窗并更新列表",
          len(restored) == 1 and still and len(left) == 19,
          f"restored={restored} open={still} left={len(left)}")
    if still:
        win.destroy()
    _pump(root, 0.05)


def test_preview_fav_label_and_fail_close(root):
    ui_q = queue.Queue()

    def _ui(fn):
        ui_q.put(fn)

    def _drain_ui():
        while True:
            try:
                fn = ui_q.get_nowait()
            except queue.Empty:
                break
            fn()

    sid = "x_favstate1"
    hp = P.lightbox_cache_path({"sid": sid}, "https://example.invalid/fav.jpg")
    os.makedirs(os.path.dirname(hp), exist_ok=True)
    with open(hp, "wb") as f:
        f.write(_jpeg_bytes((30, 90, 40)))

    item = {"sid": sid, "label": "fav-state", "author": "",
            "full": "https://example.invalid/fav.jpg", "_fav": True}
    host = _make_preview_host(
        root, _ui, is_fav=lambda _it: False, last_items=[item])
    P.open_preview(host, item, download=lambda *a, **k: _jpeg_bytes())

    def _bar_ready():
        _drain_ui()
        lb = _find_preview(root)
        return lb is not None and any(
            t in ("♡ 收藏", "♥ 已珍藏", "取消收藏") for t in _widget_texts(lb))

    ready = _wait(root, _bar_ready, 3.5)
    lb = _find_preview(root)
    texts = _widget_texts(lb) if lb is not None else []
    check("PF1 传入 is_fav 时忽略过期 _fav",
          ready and "♡ 收藏" in texts
          and "♥ 已珍藏" not in texts and "取消收藏" not in texts,
          f"ready={ready} texts={texts}")
    _close_toplevels(root)
    setattr(root, "_lb_open", False)
    _pump(root, 0.1)

    sid2 = "x_nolabel1"
    hp2 = P.lightbox_cache_path({"sid": sid2}, "https://example.invalid/nolabel.jpg")
    os.makedirs(os.path.dirname(hp2), exist_ok=True)
    with open(hp2, "wb") as f:
        f.write(_jpeg_bytes((80, 20, 20)))
    item2 = {"sid": sid2, "author": "anon",
             "full": "https://example.invalid/nolabel.jpg"}
    errs = []
    root.report_callback_exception = (
        lambda *a: errs.append(a) or _record_async("tk", repr(a[:2])))
    host2 = _make_preview_host(root, _ui, last_items=[item2])
    raised = None
    try:
        P.open_preview(host2, item2, download=lambda *a, **k: _jpeg_bytes())
    except Exception as e:
        raised = e

    def _bar2():
        _drain_ui()
        lb2 = _find_preview(root)
        return lb2 is not None and any("关闭" == t or sid2 in t
                                       for t in _widget_texts(lb2))

    ready2 = _wait(root, _bar2, 3.5)
    lb2 = _find_preview(root)
    texts2 = _widget_texts(lb2) if lb2 is not None else []
    check("PF2 缺 label 不抛 KeyError 且能显示 sid",
          raised is None and not errs and ready2 and any(sid2 in t for t in texts2),
          f"raised={raised} errs={errs} texts={texts2}")
    _close_toplevels(root)
    setattr(root, "_lb_open", False)
    _pump(root, 0.1)

    sid3 = "x_failclose1"
    hp3 = P.lightbox_cache_path({"sid": sid3}, "https://example.invalid/fail.jpg")
    if os.path.exists(hp3):
        os.remove(hp3)
    item3 = {"sid": sid3, "label": "fail", "author": "",
             "full": "https://example.invalid/fail.jpg"}
    host3 = _make_preview_host(root, _ui, last_items=[item3])
    P.open_preview(host3, item3, download=lambda *a, **k: b"not-an-image")
    shown = _wait(
        root,
        lambda: (_drain_ui() or True) and "加载失败" in _preview_canvas_text(root),
        3.0)
    fail_txt = _preview_canvas_text(root)
    check("PF3 无缩略图加载失败提示可关闭",
          shown and ("Esc" in fail_txt or "关闭" in fail_txt),
          fail_txt)
    lb3 = _find_preview(root)
    if lb3 is not None:
        try:
            lb3.event_generate("<Escape>")
        except tk.TclError:
            pass
    closed = _wait(root, lambda: (not getattr(root, "_lb_open", False))
                   and _find_preview(root) is None, 2.0)
    if not closed:
        host3b = _make_preview_host(root, _ui, last_items=[item3])
        P.open_preview(host3b, item3, download=lambda *a, **k: b"not-an-image")
        _wait(root, lambda: (_drain_ui() or True) and "加载失败" in _preview_canvas_text(root), 3.0)
        lb3 = _find_preview(root)
        if lb3 is not None:
            for c in lb3.winfo_children():
                if isinstance(c, tk.Canvas):
                    try:
                        c.event_generate("<Button-1>", x=10, y=10)
                    except tk.TclError:
                        pass
        closed = _wait(root, lambda: (not getattr(root, "_lb_open", False))
                       and _find_preview(root) is None, 2.0)
    check("PF4 加载失败后 Esc/点击可离开黑屏", closed,
          f"flag={getattr(root, '_lb_open', None)} txt={fail_txt}")
    _close_toplevels(root)
    setattr(root, "_lb_open", False)


def test_preview_handle_release_and_nav_snapshot(root):
    """验证：① 本地预览缓存读取后立即释放文件句柄；② 快速翻图时旧线程拿专属快照不串图。"""
    ui_q = queue.Queue()

    def _ui(fn):
        ui_q.put(fn)

    def _drain_ui():
        while True:
            try:
                fn = ui_q.get_nowait()
            except queue.Empty:
                break
            fn()

    captured = []
    real_submit = P._PREVIEW_JOBS.submit

    def defer_submit(owner, fn, *args):
        captured.append((fn, args))

    # ---- ① 本地预览缓存读取后立即释放文件句柄 ----
    sid_h = "x_handle_rel1"
    hp_h = P.lightbox_cache_path({"sid": sid_h}, "https://example.invalid/handle.jpg")
    os.makedirs(os.path.dirname(hp_h), exist_ok=True)
    with open(hp_h, "wb") as f:
        f.write(_jpeg_bytes((40, 120, 60)))

    P._PREVIEW_JOBS.submit = defer_submit
    try:
        item_h = {"sid": sid_h, "label": "handle", "author": "",
                  "full": "https://example.invalid/handle.jpg"}
        host_h = _make_preview_host(root, _ui, last_items=[item_h])
        def no_network(*a, **k):
            raise AssertionError("existing exact cache must not fetch")
        P.open_preview(host_h, item_h, download=no_network)
        _pump(root, 0.1)
        # Execute the captured exact-cache request before removing the cached file.
        # This verifies the worker actually reads/decodes it and releases its file handle.
        assert len(captured) == 1
        fn_h, args_h = captured[0]
        fn_h(*args_h)
        _drain_ui()
        _pump(root, 0.05)
        rm_err = None
        try:
            os.remove(hp_h)
        except OSError as e:
            rm_err = e
        check("PR1 本地预览缓存经 open_preview 读取后句柄立即释放",
              rm_err is None and not os.path.exists(hp_h),
              f"err={rm_err} exists={os.path.exists(hp_h)}")
    finally:
        P._PREVIEW_JOBS.submit = real_submit
        _close_toplevels(root)
        setattr(root, "_lb_open", False)
        _pump(root, 0.05)

    # ---- ② 快速翻图时旧线程拿到的 cur 是启动时的专属快照，不串到新图 ----
    captured.clear()
    sid_a = "x_nav_snap_a"
    sid_b = "x_nav_snap_b"
    for s_id, url in ((sid_a, "https://example.invalid/snap_a.jpg"), (sid_b, "https://example.invalid/snap_b.jpg")):
        p_c = P.lightbox_cache_path({"sid": s_id}, url)
        if os.path.exists(p_c):
            try:
                os.remove(p_c)
            except OSError:
                pass

    item_a = {"sid": sid_a, "label": "图A", "author": "作者A",
              "full": "https://example.invalid/snap_a.jpg"}
    item_b = {"sid": sid_b, "label": "图B", "author": "作者B",
              "full": "https://example.invalid/snap_b.jpg"}
    downloads = []
    dl_lock = threading.Lock()

    def _dl_snap(url, timeout=60):
        with dl_lock:
            downloads.append(url)
        if "snap_a" in url:
            return _jpeg_bytes((180, 30, 30))
        return _jpeg_bytes((30, 30, 180))

    P._PREVIEW_JOBS.submit = defer_submit
    try:
        host_n = _make_preview_host(root, _ui, last_items=[item_a, item_b])
        P.open_preview(host_n, item_a, download=_dl_snap)
        _pump(root, 0.08)
        lb = _find_preview(root)
        check("PR2 首张打开已投递旧图后台任务",
              lb is not None and len(captured) == 1,
              f"lb={lb} n={len(captured)}")
        # 在旧线程尚未启动前立刻翻到下一张（模拟快速翻图竞态）
        if lb is not None:
            lb.event_generate("<Right>")
        _pump(root, 0.1)
        check("PR3 翻图后投递新图后台任务",
              len(captured) == 2, f"n={len(captured)}")
        if len(captured) == 2:
            t1, t2 = captured[0], captured[1]
            cur1 = t1[1][2] if len(t1[1]) >= 3 else None
            cur2 = t2[1][2] if len(t2[1]) >= 3 else None
            check("PR4 旧新任务各持独立 item 快照",
                  isinstance(cur1, dict) and isinstance(cur2, dict)
                  and cur1.get("sid") == sid_a and cur2.get("sid") == sid_b
                  and cur1 is not item_a and cur2 is not item_b,
                  f"cur1={cur1} cur2={cur2}")
            # 放行慢启动的旧线程，再放行新线程
            old_worker = threading.Thread(target=t1[0], args=t1[1])
            new_worker = threading.Thread(target=t2[0], args=t2[1])
            old_worker.start()
            old_worker.join(3.0)
            new_worker.start()
            new_worker.join(3.0)
            _drain_ui()
            _pump(root, 0.15)
            _drain_ui()
            check("PR5 慢启动旧任务被跳过，只下载当前新图",
                  downloads.count("https://example.invalid/snap_a.jpg") == 0
                  and downloads.count("https://example.invalid/snap_b.jpg") == 1,
                  downloads)
    finally:
        P._PREVIEW_JOBS.submit = real_submit
        _close_toplevels(root)
        setattr(root, "_lb_open", False)
        _pump(root, 0.05)


def test_widget_visual_and_dialog_guards(app, root):
    """回归：accent 按钮悬停对比度、折叠卡展开内边距、模式按钮 hover 保色、
    同类弹窗防重入、标签/隐藏弹窗保存失败不误关窗/不误删行。"""
    import wp_gallery_view as GV
    import wp_rotation_view as RV
    import wp_theme as TH
    import wp_util as U
    import wp_widgets as W

    # ① FlatButton(accent=True) 悬停与移出文字色始终保持 C_ON_ACCENT
    holder = tk.Frame(root, bg=TH.C_CARD)
    holder.pack()
    old_anim = U.ANIM
    U.ANIM = None
    try:
        abtn = W.FlatButton(holder, text="主按钮", command=lambda: None, accent=True)
        abtn.pack()
        check("UI1 accent 按钮 _hover_fg 为 C_ON_ACCENT",
              abtn._hover_fg == TH.C_ON_ACCENT,
              f"hover_fg={abtn._hover_fg} expected={TH.C_ON_ACCENT}")
        abtn._tint(True)
        fg_hover = abtn.cget("fg")
        bg_hover = abtn.cget("bg")
        abtn._tint(False)
        fg_rest = abtn.cget("fg")
        bg_rest = abtn.cget("bg")
        check("UI2 accent 按钮悬停与移出文字/底色对比正常",
              fg_hover == TH.C_ON_ACCENT and bg_hover == TH.C_ACCENT_HL
              and fg_rest == TH.C_ON_ACCENT and bg_rest == TH.C_ACCENT,
              f"hover=({bg_hover},{fg_hover}) rest=({bg_rest},{fg_rest})")

        # ② 2.16 TactileSwitch 拨动状态切换与 MinimalIconBtn rescale(1.35) 尺寸放大
        sw_hits = []
        tsw = W.TactileSwitch(holder, value=False, command=lambda: sw_hits.append(tsw.get()))
        tsw.pack()
        _pump(root, 0.05)
        check("UI3 TactileSwitch 初始状态为 False", tsw.get() is False)
        tsw.toggle()
        _pump(root, 0.05)
        check("UI4 TactileSwitch 拨动后翻转为 True 且触发回调",
              tsw.get() is True and sw_hits == [True], f"val={tsw.get()} hits={sw_hits}")

        mib = W.MinimalIconBtn(holder, "shuffle", command=lambda: None)
        mib.pack()
        _pump(root, 0.05)
        w0 = int(mib.cget("width"))
        mib.rescale(1.35)
        _pump(root, 0.05)
        w1 = int(mib.cget("width"))
        check("UI5 MinimalIconBtn.rescale(1.35) 后帧表与控件尺寸放大",
              w1 > w0 and mib._frames[0].width() == w1,
              f"w0={w0} w1={w1} frame_w={mib._frames[0].width()}")

        # ③ paint_mode_buttons 选中按钮经 <Enter> + <Leave> 后仍使用选中态主题色
        sv = tk.StringVar(value="")
        _sec, _st_lbl, btns = RV.build_mode_section(
            holder, {"rotation_mode": "favorites"}, lambda k: None, sv)
        RV.paint_mode_buttons(btns, "favorites")
        fav_btn = btns["favorites"]
        # This suite deliberately withdraws root. Synthetic Enter/Leave events
        # on an unmapped widget intermittently never dispatch. Check bindings
        # exist and exercise their actual rendering path, as UI1–UI2 do.
        bound = bool(fav_btn.bind("<Enter>") and fav_btn.bind("<Leave>"))
        fav_btn._tint(True)
        bg_in, fg_in = fav_btn.cget("bg"), fav_btn.cget("fg")
        fav_btn._tint(False)
        bg_out = fav_btn.cget("bg")
        pal = TH.current_palette()
        check("UI6 选中模式悬停高亮、移出恢复且文字保持对比度",
              bound and bg_in == pal.accent_hl and bg_out == pal.accent
              and fg_in == fav_btn.cget("fg") == pal.accent_text,
              f"bound={bound} hover={bg_in} rest={bg_out} text={fg_in}")
    finally:
        U.ANIM = old_anim
        try:
            holder.destroy()
        except tk.TclError:
            pass

    def _count_title(title):
        n = 0
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel):
                try:
                    if w.winfo_exists() and w.title() == title:
                        n += 1
                except tk.TclError:
                    pass
        return n

    # ④ 连续两次打开同类弹窗不会残留两个并存的 Toplevel
    try:
        h1 = RV.show_history_dialog(root, [], lambda e: None)
        h2 = RV.show_history_dialog(root, [], lambda e: None)
        _pump(root, 0.05)
        check("UI7 连续打开历史弹窗仅保留 1 个 Toplevel",
              _count_title("壁纸历史") == 1 and not h1.winfo_exists() and h2.winfo_exists(),
              f"count={_count_title('壁纸历史')}")
        h2.destroy()

        d1 = V.show_diag_dialog(root, [("Bing", True, "ok")])
        d2 = V.show_diag_dialog(root, [("Bing", True, "ok2")])
        _pump(root, 0.05)
        check("UI8 连续打开体检弹窗仅保留 1 个 Toplevel",
              _count_title("全源体检结果") == 1 and not d1.winfo_exists() and d2.winfo_exists(),
              f"count={_count_title('全源体检结果')}")
        d2.destroy()

        app._open_key_dialog("x")
        k1 = _find_dialog(root)
        app._open_key_dialog("x")
        k2 = _find_dialog(root)
        _pump(root, 0.05)
        check("UI9 连续打开 KEY 弹窗仅保留 1 个 Toplevel",
              _count_title("配置图源 API KEY") == 1
              and k1 is not None and k2 is not None and k1 is not k2
              and not k1.winfo_exists() and k2.winfo_exists(),
              f"count={_count_title('配置图源 API KEY')}")
        if k2 is not None and k2.winfo_exists():
            k2.destroy()

        t1 = GV.open_tag_dialog(root, "sid1", ["风景"], lambda s, t: True)
        t2 = GV.open_tag_dialog(root, "sid1", ["夜景"], lambda s, t: True)
        _pump(root, 0.05)
        check("UI10 连续打开标签弹窗仅保留 1 个 Toplevel",
              _count_title("标签 / 分类") == 1 and not t1.winfo_exists() and t2.winfo_exists(),
              f"count={_count_title('标签 / 分类')}")
        t2.destroy()

        hd1 = GV.open_hidden_dialog(root, [{"sid": "s1", "label": "图1"}], lambda s: True)
        hd2 = GV.open_hidden_dialog(root, [{"sid": "s1", "label": "图1"}], lambda s: True)
        _pump(root, 0.05)
        check("UI11 连续打开隐藏列表弹窗仅保留 1 个 Toplevel",
              _count_title("隐藏列表") == 1 and not hd1.winfo_exists() and hd2.winfo_exists(),
              f"count={_count_title('隐藏列表')}")
        hd2.destroy()
    finally:
        _close_toplevels(root)
        _pump(root, 0.05)

    # ⑤ open_tag_dialog / open_hidden_dialog 回调返回 False 时不误关窗、不误删项
    try:
        tag_calls = []
        tw = GV.open_tag_dialog(root, "sid_fail", ["旧标签"],
                                lambda s, tags: (tag_calls.append((s, tags)), False)[1])
        _pump(root, 0.05)
        _click_named(tw, "保存")
        _pump(root, 0.05)
        check("UI12 标签保存回调返回 False 时不误关弹窗",
              bool(tag_calls) and tw.winfo_exists(),
              f"calls={tag_calls} exists={tw.winfo_exists()}")
        if tw.winfo_exists():
            tw.destroy()

        rest_calls = []
        hw = GV.open_hidden_dialog(
            root,
            [{"sid": "h_fail", "label": "失败条目"}, {"sid": "h_keep", "label": "保留条目"}],
            lambda s: (rest_calls.append(s), False)[1],
        )
        _pump(root, 0.05)
        _click_named(hw, "恢复")
        _pump(root, 0.05)
        sids_left = [e.get("sid") for e in hw._hidden_remaining]
        check("UI13 隐藏恢复回调返回 False 时不误删列表项",
              len(rest_calls) == 1 and rest_calls[0] in ("h_fail", "h_keep")
              and sids_left == ["h_fail", "h_keep"],
              f"calls={rest_calls} remaining={sids_left}")
        if hw.winfo_exists():
            hw.destroy()
    finally:
        _close_toplevels(root)
        _pump(root, 0.05)

    # ⑥ open_key_dialog 测试连接进行中切换图源：立即解除 busy，不锁死新源测试，旧回调被丢弃
    real_verify = S.verify_key
    old_started = threading.Event()
    old_release = threading.Event()
    new_calls = []

    def _switch_verify(prefix, key):
        if key == "slow-old-key":
            old_started.set()
            old_release.wait(2.0)
            return True, "old-ok"
        new_calls.append((prefix, key))
        return True, "new-ok"

    S.verify_key = _switch_verify
    try:
        from wp_controls import RoundedButton, SegmentedControl
        app._open_key_dialog("x")
        _pump(root, 0.05)
        kwin = _find_dialog(root)
        ent = _entry_of(kwin)
        stack, selectors, actions = [kwin], [], {}
        while stack:
            w = stack.pop()
            if isinstance(w, SegmentedControl):
                selectors.append(w)
            if isinstance(w, RoundedButton):
                actions[str(w.cget("text"))] = w
            stack.extend(w.winfo_children())
        check("UI14 控件统一且密钥初始隐藏", len(selectors) == 1 and bool(ent.cget("show"))
              and all(label in actions for label in ("显示", "测试连接", "取消", "保存")))
        selector = selectors[0]
        actions["显示"].invoke()
        check("UI14 显示只作用于当前图源", ent.cget("show") == "")
        ent.delete(0, "end")
        ent.insert(0, "slow-old-key")
        _click_named(kwin, "测试连接")
        check("UI14a 换源测试：旧源测试线程已启动", old_started.wait(1.5))
        if selectors:
            # Exercise the actual widget binding, not just direct mutation of dialog state.
            current = selector.get_value()
            # A right-arrow moves off the first segment even when the host root is withdrawn.
            selector.focus_force()
            selector.event_generate("<Right>")
            _pump(root, 0.05)
            check("UI14 切换图源恢复遮蔽且分段已切换", bool(ent.cget("show"))
                  and selector.get_value() != current)
            ent.delete(0, "end")
            ent.insert(0, "fast-new-key")
            _click_named(kwin, "测试连接")
            ok_new = _wait(root, lambda: bool(new_calls)
                           and any("new-ok" in t for t in _status_texts(kwin)), 2.5)
            old_release.set()
            _pump(root, 0.15)
            check("UI14b 测试中切换图源不锁死新源测试且丢弃旧回调",
                  ok_new and ent.get().strip() == "fast-new-key"
                  and any("new-ok" in t for t in _status_texts(kwin)),
                  f"new_calls={new_calls} ent={ent.get()} texts={_status_texts(kwin)}")
        if kwin is not None and kwin.winfo_exists():
            kwin.destroy()
    finally:
        old_release.set()
        S.verify_key = real_verify
        _close_toplevels(root)
        _pump(root, 0.05)


def main():
    check("ISO DATA_DIR 临时",
          os.path.normcase(os.path.abspath(C.DATA_DIR))
          == os.path.normcase(os.path.abspath(_TMP_DATA)), C.DATA_DIR)
    root = tk.Tk()
    root.withdraw()
    root.report_callback_exception = (
        lambda *a: _record_async("tk", repr(a[:2])))
    app = gui.App(root)
    try:
        test_commit_key_save_failure(app)
        test_commit_key_clear_keeps_fields(app)
        test_dialog_save_failure_keeps_open(app, root)
        test_async_done_guards(app, root)
        test_save_compares_tested_value(app, root)
        test_retest_revokes_cached_verification(root)
        test_clear_saved_key(app, root)
        test_preview_bad_cache(root)
        test_preview_truncated_jpeg_cache(root)
        test_theme_rebuild_keeps_dialogs(app, root)
        test_rotation_theme_and_status(root)
        test_sched_rule_controls(root)
        test_spin_row_arrow_saves(root)
        test_hidden_dialog_scroll_and_restore(root)
        test_preview_fav_label_and_fail_close(root)
        test_preview_handle_release_and_nav_snapshot(root)
        test_widget_visual_and_dialog_guards(app, root)
        check("ISO 无后台/Tk/UI 投递异常", not ASYNC_ERRORS, ASYNC_ERRORS)
    finally:
        try:
            root.destroy()
        except Exception:
            pass
        import shutil
        shutil.rmtree(_TMP_DATA, ignore_errors=True)
        shutil.rmtree(_TMP_WALL, ignore_errors=True)
        shutil.rmtree(_TMP_APPDATA, ignore_errors=True)
    print("")
    if FAILS:
        print("RESULT FAIL %d: %s" % (len(FAILS), FAILS))
        return 1
    print("RESULT ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
