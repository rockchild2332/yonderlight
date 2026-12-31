# -*- coding: utf-8 -*-
"""用户视角端到端回归：托盘倒计时、间隔微调、换肤、收藏、弹窗隔离、设壁纸态。

跑法：
    python tests/test_user_flows.py

隔离：临时 APPDATA / WP_DATA_DIR / wall_dir。禁止真实联网、改桌面、写注册表、打包。
托盘使用真实 pystray._win32，但不 run、不挂系统托盘图标。
"""
import io
import json
import os
import sys
import tempfile
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk

_TMP_DATA = tempfile.mkdtemp(prefix="wp_flow_data_")
_TMP_WALL = tempfile.mkdtemp(prefix="wp_flow_wall_")
_TMP_APPDATA = tempfile.mkdtemp(prefix="wp_flow_appdata_")
os.environ["WP_DATA_DIR"] = _TMP_DATA
os.environ["APPDATA"] = _TMP_APPDATA
os.environ["TK_SMOOTH_SCROLL"] = "0"

_BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SRC = os.path.join(_BASE, "src")
sys.path.insert(0, _SRC)

os.makedirs(_TMP_DATA, exist_ok=True)
with open(os.path.join(_TMP_DATA, "settings.json"), "w", encoding="utf-8") as _sf:
    json.dump({
        "wall_dir": _TMP_WALL,
        "auto_rotate": True,
        "interval_min": 60,
        "favorites": [],
        "theme_mode": "dark",
        "rotation_mode": "online",
        "theme_sched_rules": [],
    }, _sf)

import wallpaper_picker_gui as gui
import wp_apply as _wp_apply
import wp_const as C
import wp_net as _wp_net
import wp_settings as _wp_settings
import wp_sources as _wp_sources
import wp_tray as _wp_tray
import wp_wall as _wp_wall
from PIL import Image

C.WALL_DIR_DEFAULT = _TMP_WALL
gui.WALL_DIR_DEFAULT = _TMP_WALL
_wp_settings.WALL_DIR_DEFAULT = _TMP_WALL
_wp_sources.WALL_DIR_DEFAULT = _TMP_WALL

FAILS = []
ASYNC_ERRORS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name
          + (("  " + str(detail)[:240]) if detail else ""))
    if not cond:
        FAILS.append(name)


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


def _block_http(*_a, **_k):
    raise RuntimeError("user-flow network stubbed")


def _sys_ok(*_a, **_k):
    return True


gui.http_get = _block_http
_wp_net.http_get = _block_http
_wp_sources.http_get = _block_http
_wp_wall.set_wallpaper_win = _sys_ok
_wp_wall.set_wallpaper_smart = _sys_ok
_wp_wall.set_wallpaper_per_monitor = lambda *_a, **_k: 0
_wp_wall.set_wallpaper_per_monitor_fits = _sys_ok
if hasattr(gui, "set_wallpaper_smart"):
    gui.set_wallpaper_smart = _sys_ok

gui.App._load_first = lambda self, *a, **k: None
gui.App._bing_archive_job = lambda self, *a, **k: None
gui.App._repair_autostart = lambda self, *a, **k: None
gui.App._cleanup_legacy_task = lambda self, *a, **k: None
gui.App._load_page = lambda self, req=None, *a, **k: None
gui.App._load_source = lambda self, key=None, req=None, *a, **k: None
gui.App._wake_watch = lambda self, *a, **k: None
gui.App.rotator = lambda self, *a, **k: None
gui.App._apply_net_mode = lambda self, *a, **k: None
gui.App._autostart_state = lambda self: False
gui.App._enqueue_pin = lambda self, *a, **k: None

_OrigTray = _wp_tray.TrayService


class _NoRunTray(_OrigTray):
    def __init__(self, *a, **k):
        k["start"] = False
        super().__init__(*a, **k)


_wp_tray.TrayService = _NoRunTray
gui._wp_tray.TrayService = _NoRunTray


def _tiny_jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (32, 18), (40, 80, 120)).save(buf, format="JPEG")
    return buf.getvalue()


_JPEG = _tiny_jpeg()


def _pump(root, secs=0.35):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            root.update_idletasks()
            root.update()
        except tk.TclError:
            return
        time.sleep(0.02)


def _drain_ui(app, root, timeout=2.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        q = getattr(app, "_ui_queue", None)
        empty = True
        if q is not None:
            try:
                empty = q.empty()
            except Exception:
                empty = True
        try:
            app._pump_ui()
        except Exception:
            pass
        try:
            root.update_idletasks()
            root.update()
        except tk.TclError:
            return
        if empty:
            return
        time.sleep(0.02)


def _walk(w):
    out = [w]
    try:
        kids = w.winfo_children()
    except Exception:
        kids = []
    for c in kids:
        out.extend(_walk(c))
    return out


def _texts(w):
    out = []
    try:
        out.append(str(w.cget("text")))
    except Exception:
        pass
    for c in _walk(w)[1:]:
        try:
            out.append(str(c.cget("text")))
        except Exception:
            pass
    return out


def _find_spin(parent, cls):
    for w in _walk(parent):
        if isinstance(w, cls):
            return w
    return None


def _click_spin_up(sp, root):
    """点 ttk.Spinbox 上箭头（ttk 无 invoke，必须按 identify 坐标点）。"""
    try:
        root.deiconify()
    except Exception:
        pass
    root.update_idletasks()
    root.update()
    w, h = max(1, sp.winfo_width()), max(1, sp.winfo_height())
    hit = None
    for y in range(h):
        for x in range(w - 1, max(-1, w - 28), -1):
            try:
                el = str(sp.identify(x, y) or "")
            except Exception:
                el = ""
            if "uparrow" in el.lower():
                hit = (x, y)
                break
        if hit:
            break
    if hit is None:
        hit = (max(1, w - 6), max(1, h // 4))
    sp.event_generate("<ButtonPress-1>", x=hit[0], y=hit[1])
    sp.event_generate("<ButtonRelease-1>", x=hit[0], y=hit[1])
    root.update()
    return hit


def _click_labeled(win, text):
    for w in _walk(win):
        try:
            if str(w.cget("text")) == text:
                from wp_controls import RoundedButton
                if isinstance(w, RoundedButton):
                    x, y = w.winfo_width() // 2, w.winfo_height() // 2
                    w.event_generate("<ButtonPress-1>", x=x, y=y)
                    w.event_generate("<ButtonRelease-1>", x=x, y=y)
                else:
                    w.event_generate("<Button-1>")
                return True
        except Exception:
            pass
    return False


def _entries(win):
    out = []
    for w in _walk(win):
        try:
            if w.winfo_class() in ("Entry", "TEntry"):
                out.append(w)
        except Exception:
            pass
    return out


def _dialog_by_title(root, title):
    found = []
    for w in root.winfo_children():
        try:
            if isinstance(w, tk.Toplevel) and str(w.title()) == title:
                found.append(w)
        except Exception:
            pass
    return found[-1] if found else None


def _menu_item_text(hmenu, pos=0):
    import ctypes
    buf = ctypes.create_unicode_buffer(512)
    n = ctypes.windll.user32.GetMenuStringW(int(hmenu), int(pos), buf, 512, 0x0400)
    return buf.value if n else ""


def _menu_item_state(hmenu, pos=0):
    import ctypes
    return int(ctypes.windll.user32.GetMenuState(int(hmenu), int(pos), 0x0400))


def _settings_json():
    path = os.path.join(_TMP_DATA, "settings.json")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class _Ev:
    x_root, y_root = 120, 120


class _Wheel:
    def __init__(self, widget, delta=-120):
        self.widget = widget
        self.delta = delta


class _Key:
    def __init__(self, keysym, state=0):
        self.keysym = keysym
        self.state = state


def _install_win32_menu_stubs():
    import ctypes
    from ctypes import wintypes
    import pystray._win32 as psw
    import pystray._util.win32 as win32

    orig = {
        "track": win32.TrackPopupMenuEx,
        "fg": win32.SetForegroundWindow,
        "cur": win32.GetCursorPos,
        "ptrack": getattr(psw.win32, "TrackPopupMenuEx", None),
        "pfg": getattr(psw.win32, "SetForegroundWindow", None),
        "pcur": getattr(psw.win32, "GetCursorPos", None),
    }

    def _fake_track(*_a, **_k):
        return 0

    def _fake_fg(*_a, **_k):
        return 1

    def _fake_cur(pref):
        try:
            pref.contents.x = 0
            pref.contents.y = 0
        except Exception:
            try:
                point = ctypes.cast(pref, ctypes.POINTER(wintypes.POINT))
                point.contents.x = 0
                point.contents.y = 0
            except Exception:
                pass
        return 1

    win32.TrackPopupMenuEx = _fake_track
    win32.SetForegroundWindow = _fake_fg
    win32.GetCursorPos = _fake_cur
    psw.win32.TrackPopupMenuEx = _fake_track
    psw.win32.SetForegroundWindow = _fake_fg
    psw.win32.GetCursorPos = _fake_cur
    return orig, win32, psw


def _restore_win32_menu_stubs(orig, win32, psw):
    win32.TrackPopupMenuEx = orig["track"]
    win32.SetForegroundWindow = orig["fg"]
    win32.GetCursorPos = orig["cur"]
    if orig["ptrack"] is not None:
        psw.win32.TrackPopupMenuEx = orig["ptrack"]
    if orig["pfg"] is not None:
        psw.win32.SetForegroundWindow = orig["pfg"]
    if orig["pcur"] is not None:
        psw.win32.GetCursorPos = orig["pcur"]


def _rbutton_refresh(icon):
    import pystray._util.win32 as win32
    icon._on_notify(0, win32.WM_RBUTTONUP)
    handle = getattr(icon, "_menu_handle", None)
    if not handle or not handle[0]:
        updater = getattr(icon, "_update_menu", None) or getattr(icon, "update_menu", None)
        if callable(updater):
            updater()
        handle = getattr(icon, "_menu_handle", None)
    return handle[0] if handle else None


def _fake_apply_manual(item, wall_dir, **kw):
    time.sleep(0.35)
    os.makedirs(wall_dir, exist_ok=True)
    path = os.path.join(wall_dir, "pick_flow_manual.jpg")
    with open(path, "wb") as f:
        f.write(_JPEG)
    return {
        "ok": True,
        "path": os.path.abspath(path),
        "label": (item or {}).get("label") or "flow",
        "sid": (item or {}).get("sid") or "pflow",
        "screens": {"0": os.path.abspath(path)},
        "generated": [os.path.abspath(path)],
        "snapshots": {},
        "note": "",
        "error": "",
        "reused": False,
        "url": "",
    }


def main():
    root = tk.Tk()
    root.withdraw()

    def _tk_exc(exc, val, tb):
        _record_async("tk", "".join(traceback.format_exception(exc, val, tb)).strip())

    root.report_callback_exception = _tk_exc

    app = gui.App(root)
    _pump(root, 0.2)
    check("UF0 App 启动且数据目录隔离",
          os.path.normcase(os.path.abspath(app.wall_dir))
          == os.path.normcase(os.path.abspath(_TMP_WALL)),
          app.wall_dir)
    check("UF0b 托盘服务已装配且未真正 run",
          app._tray_svc is not None and app._tray_icon is not None
          and getattr(app._tray_svc, "thread", None) is None)

    orig_stubs = None
    win32 = psw = None
    popup_orig = tk.Menu.tk_popup
    popped = []

    def _fake_popup(self, x, y, **kw):
        n = (self.index("end") or 0) + 1 if self.index("end") != "none" else 0
        popped.append({
            "menu": self,
            "labels": [self.entrycget(i, "label") for i in range(n)],
        })

    tk.Menu.tk_popup = _fake_popup

    try:
        # ---------- 1) 托盘倒计时 / 开关同步 / 撤销灰显 ----------
        app.st["auto_rotate"] = True
        app.st["interval_min"] = 60
        app.st["last_rotate"] = time.time() - 18 * 60
        app.st.pop("rotate_inflight", None)
        app.st.pop("next_rotate_attempt", None)
        app.st["wall_history"] = []
        app._history_save_pending = None
        try:
            app.rotate_var.set(True)
            app.rot_switch.set(True)
        except Exception:
            pass
        app._refresh_mode_status()
        app._refresh_tray_status()

        if C.IS_WIN:
            orig_stubs, win32, psw = _install_win32_menu_stubs()
            icon = app._tray_icon
            hmenu = _rbutton_refresh(icon)
            first = _menu_item_text(hmenu, 0) if hmenu else ""
            check("UF1 右键后托盘首行刷新为倒计时",
                  "分钟后换图" in first and "正在换图" not in first, first)
            undo_state = _menu_item_state(hmenu, 4) if hmenu else 0
            check("UF1b 无历史时「上一张壁纸」置灰",
                  (not app._can_undo_wallpaper())
                  and bool(undo_state & 0x00000003),
                  f"can={app._can_undo_wallpaper()} state={undo_state}")
        else:
            check("UF1 非 Windows 跳过真实 HMENU 倒计时", True)
            check("UF1b 无历史时撤销不可用", not app._can_undo_wallpaper())

        before_on = bool(app.st.get("auto_rotate"))
        cb = app._tray_svc.callbacks
        cb.dispatch(cb.on_toggle_rotate)
        _drain_ui(app, root)
        _pump(root, 0.2)
        check("UF1c 托盘切换自动换壁纸后主界面开关同步",
              bool(app.st.get("auto_rotate")) is (not before_on)
              and bool(app.rot_switch.get()) is (not before_on)
              and bool(app.rotate_var.get()) is (not before_on),
              f"st={app.st.get('auto_rotate')} sw={app.rot_switch.get()} "
              f"var={app.rotate_var.get()}")
        cb.dispatch(cb.on_toggle_rotate)
        _drain_ui(app, root)
        _pump(root, 0.2)
        check("UF1d 再切一次回到开启",
              bool(app.st.get("auto_rotate")) is True
              and bool(app.rot_switch.get()) is True)

        app.st["wall_history"] = [
            {"path": os.path.join(_TMP_WALL, "a.jpg"), "ts": time.time() - 20,
             "label": "A"},
            {"path": os.path.join(_TMP_WALL, "b.jpg"), "ts": time.time() - 5,
             "label": "B"},
        ]
        if C.IS_WIN:
            hmenu = _rbutton_refresh(app._tray_icon)
            undo_state = _menu_item_state(hmenu, 4) if hmenu else 0
            check("UF1e 有历史时「上一张壁纸」启用",
                  app._can_undo_wallpaper()
                  and not bool(undo_state & 0x00000003),
                  f"can={app._can_undo_wallpaper()} state={undo_state}")
        else:
            check("UF1e 有历史时撤销可用", app._can_undo_wallpaper())

        # ---------- 2) 间隔 BrassScaleSlider 黄铜滑轨即时落盘 ----------
        import wp_widgets as _W_uf
        app.switch_tab("rotate")
        try:
            root.deiconify()
        except Exception:
            pass
        _pump(root, 0.25)
        app.st["auto_rotate"] = True
        app.st["last_rotate"] = time.time() - 10 * 60
        app.iv.set("60")
        app.st["interval_min"] = 60
        app._refresh_mode_status()
        app._refresh_tray_status()
        tip_before = ""
        try:
            tip_before = _wp_tray.tray_tooltip_text(app.st)
        except Exception:
            tip_before = ""
        status_before = app.mode_status_var.get()
        slider = getattr(getattr(app, "_rotation_ctrl", None), "_rot_slider", None)
        if slider is None:
            for w in _walk(app.page_rotate):
                if isinstance(w, _W_uf.BrassScaleSlider):
                    slider = w
                    break
        check("UF2 找到间隔 BrassScaleSlider 黄铜滑轨", slider is not None)
        if slider is not None:
            slider.set_minutes(60)
            target_min = 120
            target_idx = slider._index_for_minutes(target_min)
            tx = int(round(slider._x_for_index(target_idx)))
            ty = int(round(slider._track_y))
            class _ClickEv:
                def __init__(self, x, y):
                    self.x, self.y = x, y
            slider._on_press(_ClickEv(tx, ty))
            slider._on_release(_ClickEv(tx, ty))
            _pump(root, 0.55)
            iv_now = str(app.iv.get()).strip()
            check("UF2b 点击黄铜滑轨刻度后间隔变为 120 且即时生效",
                  iv_now == "120" and int(app.st.get("interval_min", 0)) == 120,
                  f"iv={iv_now} st={app.st.get('interval_min')}")
            saved = _settings_json()
            check("UF2c 间隔已落盘",
                  int(saved.get("interval_min", 0)) == 120, saved.get("interval_min"))
            status_after = app.mode_status_var.get()
            tip_after = _wp_tray.tray_tooltip_text(app.st)
            check("UF2d 页面倒计时与托盘 tooltip 已更新",
                  status_after != status_before and tip_after != tip_before
                  and "分钟后换图" in status_after,
                  f"page={status_after!r} tip={tip_after!r}")

        # ---------- 3) 深色 → 浅色 ----------
        app.set_theme_mode("dark")
        _pump(root, 0.25)
        app.switch_tab("rotate")
        _pump(root, 0.15)
        btn = (app._mode_buttons or {}).get("favorites")
        dark_btn_bg = str(btn.cget("bg")) if btn is not None else ""
        app.show_wall_history()
        _pump(root, 0.2)
        hist_wins = [w for w in root.winfo_children()
                     if isinstance(w, tk.Toplevel) and str(w.title()) == "壁纸历史"]
        dark_hist_bg = str(hist_wins[-1].cget("bg")) if hist_wins else ""
        for w in hist_wins:
            try:
                w.destroy()
            except Exception:
                pass
        app.set_theme_mode("light")
        _pump(root, 0.3)
        app.switch_tab("rotate")
        _pump(root, 0.15)
        btn = (app._mode_buttons or {}).get("favorites")
        light_btn_bg = str(btn.cget("bg")) if btn is not None else ""
        import wp_theme as _T_uf
        _lpal = _T_uf.current_palette()
        check("UF3 浅色后轮换页按钮变浅",
              bool(light_btn_bg) and light_btn_bg.lower() != dark_btn_bg.lower()
              and not _lpal.is_dark,
              f"dark={dark_btn_bg} light={light_btn_bg}")
        app.show_wall_history()
        _pump(root, 0.2)
        hist_wins = [w for w in root.winfo_children()
                     if isinstance(w, tk.Toplevel) and str(w.title()) == "壁纸历史"]
        light_hist_bg = str(hist_wins[-1].cget("bg")) if hist_wins else ""
        check("UF3b 浅色后历史弹窗变浅",
              light_hist_bg.lower() == _lpal.card_bg.lower()
              and light_hist_bg.lower() != dark_hist_bg.lower(),
              f"dark={dark_hist_bg} light={light_hist_bg} pal={_lpal.card_bg}")
        for w in hist_wins:
            try:
                w.destroy()
            except Exception:
                pass
        app.switch_tab("settings")
        _pump(root, 0.15)
        title = ""
        try:
            title = str(app._save_dir_title.cget("text"))
        except Exception:
            title = ""
        check("UF3c 换肤后设置页壁纸保存目录路径仍在",
              _TMP_WALL in title or os.path.basename(_TMP_WALL) in title
              or app.wall_dir in title,
              title)

        # ---------- 4) 跨页取消收藏 + 忙锁不覆盖提示 ----------
        item = {
            "sid": "pflow1",
            "label": "flow-card",
            "author": "t",
            "full": "https://example.invalid/flow.jpg",
            "thumb": "https://example.invalid/flow-t.jpg",
            "_fav": True,
        }
        app.st["favorites"] = ["pflow1"]
        app.st["fav_meta"] = {"pflow1": {"label": "flow-card", "full": item["full"]}}
        app.switch_tab("gallery")
        _pump(root, 0.1)
        app.toggle_fav(item)
        app.switch_tab("mix")
        _pump(root, 0.1)
        item["_fav"] = True
        popped.clear()
        app.card_menu(_Ev(), item)
        labels = popped[-1]["labels"] if popped else []
        check("UF4 跨页取消收藏后右键显示「♥ 收藏」",
              "♥ 收藏" in labels and "取消收藏" not in labels, labels)

        gui.http_get = lambda *_a, **_k: _JPEG
        app.preview(item)
        _pump(root, 1.1)
        lb_texts = []
        for w in root.winfo_children():
            if isinstance(w, tk.Toplevel):
                lb_texts.extend(_texts(w))
        check("UF4b 光箱实时显示收藏按钮",
              "♡ 收藏" in lb_texts or "♥ 收藏" in lb_texts, lb_texts[:12])
        app._lb_open = False
        for w in list(root.winfo_children()):
            if isinstance(w, tk.Toplevel):
                try:
                    w.destroy()
                except Exception:
                    pass
        gui.http_get = _block_http

        locked = app._apply_lock.acquire(blocking=False)
        check("UF4c 忙锁可取得", locked)
        app.status_var.set("就绪")
        popped.clear()
        app.card_menu(_Ev(), item)
        menu = popped[-1]["menu"] if popped else None
        if menu is not None:
            try:
                menu.invoke(0)
            except Exception:
                app.apply_now(item)
        st_busy = app.status_var.get()
        check("UF4d 忙锁时右键设壁纸不覆盖「请稍候」",
              "请稍候" in st_busy and "正在下载并设为壁纸" not in st_busy,
              st_busy)
        if locked:
            try:
                app._apply_lock.release()
            except Exception:
                pass

        # ---------- 5) 弹窗滚轮 / 快捷键隔离 ----------
        app.switch_tab("rotate")
        _pump(root, 0.15)
        try:
            root.deiconify()
        except Exception:
            pass
        _pump(root, 0.1)
        dlg = tk.Toplevel(root)
        dlg.title("flow-dialog")
        dent = tk.Entry(dlg)
        dent.pack()
        dent.focus_force()
        _pump(root, 0.15)
        try:
            y0 = app.func_canvas.yview()
        except Exception:
            y0 = (0.0, 1.0)
        app._on_wheel(_Wheel(dlg, -120))
        app._on_wheel(_Wheel(dent, -120))
        _pump(root, 0.1)
        try:
            y1 = app.func_canvas.yview()
        except Exception:
            y1 = y0
        check("UF5 弹窗滚轮不滚动主窗口", y0 == y1, f"{y0} -> {y1}")
        tab0 = app._tab
        r_g = app._on_kb(_Key("g"))
        r_r = app._on_kb(_Key("r"))
        r_s = app._on_kb(_Key("slash"))
        check("UF5b 弹窗内 g/r/ / 不切换主窗口",
              app._tab == tab0 and r_g is None and r_r is None and r_s is None,
              f"tab={app._tab} r={(r_g, r_r, r_s)}")
        try:
            dlg.destroy()
        except Exception:
            pass

        app.switch_tab("settings")
        _pump(root, 0.15)
        weight_sp = None
        from wp_controls import MiniStepper
        for w in _walk(app.page_settings):
            if isinstance(w, MiniStepper):
                weight_sp = w.entry
                break
            if isinstance(w, tk.Spinbox):
                weight_sp = w
                break
        check("UF5c 找到图源权重 Spinbox", weight_sp is not None)
        if weight_sp is not None:
            try:
                weight_sp.focus_force()
            except Exception:
                pass
            _pump(root, 0.1)
            app.root.focus_get = lambda w=weight_sp: w
            tab1 = app._tab
            r = app._on_kb(_Key("g"))
            check("UF5d Spinbox 内按 g 不跳转",
                  r is None and app._tab == tab1, f"r={r} tab={app._tab}")
            del app.root.focus_get
        try:
            root.withdraw()
        except Exception:
            pass

        # ---------- 6) 手动设壁纸期间托盘「正在换图」 ----------
        app.st["auto_rotate"] = True
        app.st["interval_min"] = 60
        app.st["last_rotate"] = time.time() - 12 * 60
        app.st.pop("rotate_inflight", None)
        app._gallery_index.set_cached_mine(
            [{"sid": "cached", "path": os.path.join(_TMP_WALL, "cached.jpg")}],
            app.wall_dir)
        check("UF6 预置图库缓存",
              app._gallery_index.cached_mine(app.wall_dir) is not None)
        orig_apply = _wp_apply.apply_manual
        _wp_apply.apply_manual = _fake_apply_manual
        seen_inflight = {"v": False}

        def _watch():
            t0 = time.time()
            while time.time() - t0 < 1.2:
                txt = _wp_tray.tray_status_text(app.st)
                if "正在换图" in txt:
                    seen_inflight["v"] = True
                    return
                time.sleep(0.03)

        watcher = threading.Thread(target=_watch, daemon=True)
        watcher.start()
        app.apply_now({
            "sid": "pflow2",
            "label": "manual-flow",
            "full": os.path.join(_TMP_WALL, "src.jpg"),
        })
        t0 = time.time()
        while time.time() - t0 < 3.0:
            _drain_ui(app, root, timeout=0.15)
            time.sleep(0.03)
            if "已设为壁纸" in str(app.status_var.get()) or "未能保存" in str(
                    app.status_var.get()) or "失败" in str(app.status_var.get()):
                if "正在" not in str(app.status_var.get()):
                    break
        watcher.join(timeout=1.0)
        _wp_apply.apply_manual = orig_apply
        _drain_ui(app, root)
        after_txt = _wp_tray.tray_status_text(app.st)
        check("UF6b 设壁纸期间托盘为正在换图", seen_inflight["v"], after_txt)
        check("UF6c 结束后立刻恢复倒计时",
              "正在换图" not in after_txt and "分钟后换图" in after_txt,
              after_txt)
        check("UF6d 设壁纸后图库缓存失效",
              app._gallery_index.cached_mine(app.wall_dir) is None)
        check("UF6e rotate_inflight 已清除",
              "rotate_inflight" not in app.st)

        # ---------- 7) 时段规则空词 / 脏旧规则 ----------
        app.switch_tab("rotate")
        try:
            root.deiconify()
        except Exception:
            pass
        _pump(root, 0.15)
        app.st["theme_sched_rules"] = [
            {"from": "坏", "to": None, "query": "脏规则"},
            {"from": 21, "to": 24, "query": "夜空"},
        ]
        app.sched_rule_add()
        _pump(root, 0.2)
        dlg = _dialog_by_title(root, "添加时段规则")
        check("UF7 时段规则弹窗已打开", dlg is not None)
        def _sched_keyword(win):
            if win is None:
                return None
            from wp_controls import MiniStepper
            hour_entries = {w.entry for w in _walk(win) if isinstance(w, MiniStepper)}
            return next((w for w in _entries(win) if w not in hour_entries), None)
        q_entry = _sched_keyword(dlg)
        check("UF7a 定位独立主题词编辑框", q_entry is not None)
        if q_entry is not None:
            q_entry.delete(0, "end")
        app.status_var.set("就绪")
        if dlg is not None:
            _click_labeled(dlg, "保存")
            _pump(root, 0.2)
        check("UF7b 空主题词提示「请输入主题词」",
              "请输入主题词" in str(app.status_var.get()),
              app.status_var.get())
        crashed = False
        for w in list(root.winfo_children()):
            if isinstance(w, tk.Toplevel):
                try:
                    w.destroy()
                except Exception:
                    pass
        app.st["theme_sched_rules"] = [
            {"from": "坏", "to": "x", "query": "脏"},
        ]
        try:
            app.sched_rule_add()
            _pump(root, 0.15)
            dlg2 = _dialog_by_title(root, "添加时段规则")
            qe = _sched_keyword(dlg2)
            if qe is not None:
                qe.delete(0, "end")
                qe.insert(0, "森林")
            if dlg2 is not None:
                _click_labeled(dlg2, "保存")
            _pump(root, 0.25)
        except Exception as e:
            crashed = True
            check("UF7c 脏旧规则添加不崩", False, repr(e)[:160])
        if not crashed:
            rules = app.st.get("theme_sched_rules") or []
            kept_dirty = any(
                isinstance(r, dict) and r.get("query") == "脏" for r in rules)
            added = any(
                isinstance(r, dict) and r.get("query") == "森林" for r in rules)
            check("UF7c 脏旧规则不崩且新规则写入",
                  kept_dirty and added, rules)
        for w in list(root.winfo_children()):
            if isinstance(w, tk.Toplevel):
                try:
                    w.destroy()
                except Exception:
                    pass

        # UF7d: sched_rule_add 弹窗防重入（连点两次只留一个窗口）
        app.sched_rule_add()
        app.sched_rule_add()
        _pump(root, 0.15)
        sched_dlgs = [
            w for w in root.winfo_children()
            if isinstance(w, tk.Toplevel) and str(w.title()) == "添加时段规则"
        ]
        check("UF7d 时段弹窗防重入（连开两次仅存 1 窗）",
              len(sched_dlgs) == 1, len(sched_dlgs))
        for w in sched_dlgs:
            try:
                w.destroy()
            except Exception:
                pass
        app._sched_add_win = None

        # ---------- 8) 搜索历史下拉框闭包绑定（点击/悬停第 1 条不串到最后一条） ----------
        app.switch_tab("mix")
        _pump(root, 0.15)
        app.st["search_history"] = ["星辰", "深海", "雪山"]
        picked_queries = []
        orig_do_search = app.do_search
        app.do_search = lambda: picked_queries.append(app.q_var.get())
        try:
            app._q_hist_show()
            _pump(root, 0.15)
            hwin = app._q_hist_win
            rows = ([w for w in hwin.winfo_children() if isinstance(w, tk.Frame)]
                    if hwin is not None else [])
            check("UF8a 搜索历史下拉展示 3 条记录", len(rows) == 3, len(rows))
            if len(rows) == 3:
                lbl0 = rows[0].winfo_children()[0]
                lbl2 = rows[2].winfo_children()[0]
                lbl0.event_generate("<Enter>")
                _pump(root, 0.05)
                _uf8_card_bg = _T_uf.current_palette().card_bg.lower()
                check("UF8b 悬停第 1 条精确高亮第 1 行而非最后一行",
                      str(rows[0].cget("bg")).lower() != str(rows[2].cget("bg")).lower()
                      and str(rows[2].cget("bg")).lower() == _uf8_card_bg,
                      (rows[0].cget("bg"), rows[2].cget("bg")))
                lbl0.event_generate("<Leave>")
                _pump(root, 0.05)
                check("UF8c 离开第 1 条恢复背景色",
                      str(rows[0].cget("bg")).lower() == _uf8_card_bg,
                      rows[0].cget("bg"))
                lbl0.event_generate("<Button-1>")
                _pump(root, 0.1)
                check("UF8d 点击第 1 条实际搜索第 1 条历史词",
                      picked_queries == ["星辰"] and app._q_hist_win is None,
                      (picked_queries, app._q_hist_win))
        finally:
            app.do_search = orig_do_search
            app._q_hist_hide()

        # ---------- 9) 设置页 rebuild_ui 换肤：最大化图标/体检互斥/旧卡释放 ----------
        app.switch_tab("mix")
        _pump(root, 0.1)
        old_card = gui.CardView(app.grid_frame, app.skin, app.anim)
        app._last_items = [{
            "sid": "u9_old",
            "title": "旧卡",
            "url": "",
            "_card": old_card,
            "_lbl": old_card,
        }]
        app.switch_tab("settings")
        _pump(root, 0.15)
        app._maxed = True
        app._diag_running = True
        try:
            next_theme = "light" if app._cur_theme == "dark" else "dark"
            app.rebuild_ui(next_theme)
            _pump(root, 0.2)
            check("UF9a 最大化态换肤保留 restore 图标",
                  app.max_btn._kind == "restore", app.max_btn._kind)
            check("UF9b 体检进行中换肤保持互斥与禁用态",
                  app._diag_running is True
                  and str(app._diag_btn["state"]) == "disabled"
                  and str(app._diag_btn.cget("text")) == "体检中…",
                  (app._diag_running, app._diag_btn["state"], app._diag_btn.cget("text")))
            check("UF9c 设置页换肤释放 _last_items 旧 _card 引用",
                  bool(app._last_items)
                  and all("_card" not in it for it in app._last_items),
                  app._last_items)
        finally:
            app._diag_running = False
            app._maxed = False
            app._last_items = []

        # ---------- 10) 轮换页主开关保存失败完整回滚 ----------
        app.switch_tab("rotate")
        _pump(root, 0.15)
        app.st["auto_rotate"] = False
        app.st["last_rotate"] = 12345.0
        app.st["next_rotate_attempt"] = 99999.0
        app.st["rotate_fused"] = True
        app.rot_switch.set(False)
        app.rotate_var.set(False)
        orig_save_settings = gui.save_settings
        gui.save_settings = lambda _st: False
        try:
            app.rot_switch.set(True)
            app.on_rotate_toggle()
            _pump(root, 0.1)
            check("UF10a 保存失败回滚 st['auto_rotate']",
                  app.st.get("auto_rotate") is False,
                  app.st.get("auto_rotate"))
            check("UF10b 保存失败回滚 rot_switch 与 rotate_var",
                  app.rot_switch.get() is False and app.rotate_var.get() is False,
                  (app.rot_switch.get(), app.rotate_var.get()))
            check("UF10c 保存失败回滚 last_rotate / next_rotate_attempt / rotate_fused",
                  app.st.get("last_rotate") == 12345.0
                  and app.st.get("next_rotate_attempt") == 99999.0
                  and app.st.get("rotate_fused") is True,
                  (app.st.get("last_rotate"), app.st.get("next_rotate_attempt"),
                   app.st.get("rotate_fused")))
        finally:
            gui.save_settings = orig_save_settings

    except Exception as e:
        check("UF 用户流程未捕获异常", False, repr(e)[:200])
        traceback.print_exc()
    finally:
        tk.Menu.tk_popup = popup_orig
        if orig_stubs is not None:
            try:
                _restore_win32_menu_stubs(orig_stubs, win32, psw)
            except Exception:
                pass
        try:
            app._quitting = True
            app._pump_pause()
        except Exception:
            pass
        try:
            if app._tray_svc is not None:
                app._tray_svc.stop()
        except Exception:
            pass
        try:
            root.destroy()
        except Exception:
            pass

    check("UF 无未捕获线程/Tk回调异常", not ASYNC_ERRORS,
          "; ".join(ASYNC_ERRORS)[:200])
    print(f"\n== RESULT: {'ALL PASS' if not FAILS else 'FAILED: ' + ', '.join(FAILS)}")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    rc = 1
    try:
        rc = main()
    finally:
        import shutil
        shutil.rmtree(_TMP_DATA, ignore_errors=True)
        shutil.rmtree(_TMP_WALL, ignore_errors=True)
        shutil.rmtree(_TMP_APPDATA, ignore_errors=True)
    sys.exit(rc)
