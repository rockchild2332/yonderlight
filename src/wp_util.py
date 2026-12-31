# -*- coding: utf-8 -*-
"""补间动画引擎、DPI 自适应字体/几何与 Win32 窗口辅助。"""
import ctypes, ctypes.wintypes, os, time, tkinter as tk
import tkinter.font as tkfont
from wp_const import CS, FONT_FAMILY
from wp_net import log


EASE = {
    "linear":       lambda t: t,
    "out_cubic":    lambda t: 1 - (1 - t) ** 3,
    "in_out_cubic": lambda t: 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2,
}


class _Tween:
    __slots__ = ("dur", "fn", "ease", "done", "delay", "t0", "last", "_err_logged")

    def __init__(self, dur, fn, ease, done, delay):
        self.dur = max(0.016, float(dur))
        self.fn = fn
        self.ease = ease
        self.done = done
        self.delay = max(0.0, float(delay))
        self.t0 = None
        self.last = None
        self._err_logged = False

    def step(self, now):
        """推进一帧；返回 True 表示动画已结束。"""
        if self.t0 is None:
            self.t0 = now + self.delay
        if now < self.t0:
            return False
        raw = (now - self.t0) / self.dur
        if raw > 1.0:
            raw = 1.0
        e = self.ease(raw)
        if e != self.last:
            self.last = e
            try:
                self.fn(e)
            except tk.TclError:
                return True
        if raw >= 1.0:
            if self.done:
                try:
                    self.done()
                except tk.TclError:
                    pass
            return True
        return False

    def _safe_step(self, now):
        """异常隔离步进：单个补间崩溃只作废自身并记日志，不打断全局循环。"""
        try:
            return self.step(now)
        except tk.TclError:
            return True
        except Exception as e:
            if not self._err_logged:
                self._err_logged = True
                import traceback
                log(f"tween step fail (动画作废): {e}\n{traceback.format_exc()}")
            return True


class Animator:
    """单 ticker 补间引擎，基于 perf_counter 驱动全部动画。"""

    def __init__(self, root, fps=60):
        self.root = root
        self.interval = max(8, int(1000 / fps))
        self._tweens = {}
        self._after = None

    def to(self, key, dur, on_frame, ease="out_cubic", on_done=None, delay=0.0):
        """启动或覆盖同 key 补间。"""
        self._tweens.pop(key, None)
        self._tweens[key] = _Tween(dur, on_frame, EASE.get(ease, EASE["out_cubic"]),
                                   on_done, delay)
        self._kick()
        return self._tweens[key]

    def cancel(self, key):
        self._tweens.pop(key, None)

    def cancel_tag(self, tag):
        for k in [k for k in self._tweens if isinstance(k, tuple) and k[0] == tag]:
            self._tweens.pop(k, None)

    def busy(self):
        return bool(self._tweens)

    def is_animating(self, key):
        return key in self._tweens

    def _kick(self):
        if self._after is None:
            self._after = self.root.after(self.interval, self._tick)

    def _tick(self):
        self._after = None
        if self._tweens:
            now = time.perf_counter()
            for key, tw in list(self._tweens.items()):
                if tw._safe_step(now):
                    if self._tweens.get(key) is tw:
                        self._tweens.pop(key, None)
        if self._tweens:
            self._after = self.root.after(self.interval, self._tick)

    def pause(self):
        """挂起定时器（窗口隐藏/最小化时调用）。"""
        if self._after is not None:
            try:
                self.root.after_cancel(self._after)
            except Exception:
                pass
            self._after = None

    def stop_all(self):
        self.pause()
        self._tweens.clear()

    def resume(self):
        """恢复定时器循环。"""
        self._kick()


ANIM = None

FONT_SCALE = 1.22
_FF = FONT_FAMILY


def _px(css_px, scale=1.0):
    """将设计像素换算为 Tk 字号点值（pt），DPI 缩放由 Tk 原生无损承载，scale 承载窗口最大化动态倍率。"""
    return max(5, int(round(float(css_px) * 0.75 * FONT_SCALE * float(scale))))


FONT_UI        = (_FF, _px(12))
FONT_BTN       = (_FF, _px(13))

_WIN_SCALE = 1.0
_DYN_FONTS = {}  # {(root_id, int(round(css_px*10)), bool(bold)): (root, css_px, bold, tkfont.Font)}
_SCALE_LISTENERS = []


def current_win_scale():
    """返回当前窗口动态缩放倍率。"""
    return _WIN_SCALE


def compute_win_scale(win_w, win_h, maxed=False):
    """按窗口逻辑尺寸与最大化状态计算全局动态缩放倍率。"""
    if win_w and win_h:
        rw = float(win_w) / max(1.0, 1220.0 * CS)
        rh = float(win_h) / max(1.0, 800.0 * CS)
        s = min(rw, rh * 1.12)
    else:
        s = 1.0
    if maxed:
        s = max(s, 1.25)
    return round(max(1.0, min(1.60, s)), 3)


def _prune_dead_dyn_fonts():
    """清理已销毁 Tk 根窗口对应的命名字体缓存项。"""
    dead = []
    for k, (r, _cpx, _b, _fobj) in list(_DYN_FONTS.items()):
        try:
            if r is None or not r.winfo_exists():
                dead.append(k)
        except Exception:
            dead.append(k)
    for k in dead:
        _DYN_FONTS.pop(k, None)


def dyn_font(css_px, bold=False, root=None):
    """返回随窗口倍率自动缩放的全局命名字体（无 Tk 根时回退静态元组）。"""
    r = root if root is not None else getattr(tk, "_default_root", None)
    sz = _px(css_px, _WIN_SCALE)
    if r is None:
        return (FONT_FAMILY, sz, "bold") if bold else (FONT_FAMILY, sz)
    try:
        if not r.winfo_exists():
            return (FONT_FAMILY, sz, "bold") if bold else (FONT_FAMILY, sz)
    except Exception:
        return (FONT_FAMILY, sz, "bold") if bold else (FONT_FAMILY, sz)
    key = (id(r), int(round(float(css_px) * 10)), bool(bold))
    hit = _DYN_FONTS.get(key)
    if hit is not None:
        return hit[3]
    _prune_dead_dyn_fonts()
    fobj = tkfont.Font(
        root=r,
        family=FONT_FAMILY,
        size=sz,
        weight=("bold" if bold else "normal"),
    )
    _DYN_FONTS[key] = (r, float(css_px), bool(bold), fobj)
    return fobj


def set_window_scale(scale, root=None, force=False):
    """原子更新全局窗口缩放倍率，实时调整所有存活命名字体并通知监听者。"""
    global _WIN_SCALE
    scale = round(max(1.0, min(1.65, float(scale))), 3)
    if not force and abs(scale - _WIN_SCALE) < 0.025:
        return False
    _WIN_SCALE = scale
    dead = []
    for k, (r, cpx, _b, fobj) in list(_DYN_FONTS.items()):
        try:
            if r is None or not r.winfo_exists():
                dead.append(k)
                continue
            fobj.configure(size=_px(cpx, _WIN_SCALE))
        except tk.TclError:
            dead.append(k)
        except Exception:
            dead.append(k)
    for k in dead:
        _DYN_FONTS.pop(k, None)
    for fn in list(_SCALE_LISTENERS):
        try:
            fn(_WIN_SCALE)
        except Exception:
            pass
    return True


def register_scale_listener(fn):
    """注册窗口缩放倍率变更回调（自动去重）。"""
    if callable(fn) and fn not in _SCALE_LISTENERS:
        _SCALE_LISTENERS.append(fn)


def clear_scale_listeners():
    """清空所有缩放倍率回调（供换肤重建前调用）。"""
    _SCALE_LISTENERS.clear()

RESIZE_BR   = 6
CARD_PAD    = max(10, int(11 * CS))
CARD_R      = max(4, int(8 * CS))
CARD_LIFT   = max(3, int(3 * CS))
CARD_SLIDE  = max(8, int(18 * CS))

_GWL_EXSTYLE = -20
_WS_EX_APPWINDOW, _WS_EX_TOOLWINDOW = 0x00040000, 0x00000080
_WS_EX_LAYERED = 0x00080000
_SW_MINIMIZE, _SW_RESTORE = 6, 9
_SPI_GETWORKAREA = 0x0030
_WM_SETICON = 0x0080
_ICON_SMALL, _ICON_BIG = 0, 1
_IMAGE_ICON, _LR_LOADFROMFILE, _LR_SHARED = 1, 0x10, 0x8000


def _toplevel_hwnd(tk_widget):
    """获取 Tk 顶层窗口的 64 位 Win32 HWND。"""
    try:
        u = ctypes.windll.user32
        u.GetParent.restype = ctypes.wintypes.HWND
        u.GetParent.argtypes = [ctypes.wintypes.HWND]
        h = u.GetParent(tk_widget.winfo_id())
        return h or tk_widget.winfo_id()
    except Exception:
        return tk_widget.winfo_id()


def _work_area():
    """获取主显示器可用工作区 (x, y, w, h)。"""
    r = ctypes.wintypes.RECT()
    try:
        if ctypes.windll.user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            return r.left, r.top, r.right - r.left, r.bottom - r.top
    except Exception:
        pass
    try:
        return 0, 0, ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1)
    except Exception:
        return 0, 0, 1280, 800


def _set_taskbar(hwnd, title, show_in_taskbar=True):
    """切换无边框窗口在任务栏中的可见性，并清理残留的 WS_EX_LAYERED 位。"""
    u = ctypes.windll.user32
    try:
        u.SetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.GetWindowLongW.restype = ctypes.c_long
        u.GetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
        ex = u.GetWindowLongW(hwnd, _GWL_EXSTYLE)
        if show_in_taskbar:
            new = (ex | _WS_EX_APPWINDOW) & ~_WS_EX_TOOLWINDOW
        else:
            new = (ex & ~_WS_EX_APPWINDOW) | _WS_EX_TOOLWINDOW
        u.SetWindowLongW(hwnd, _GWL_EXSTYLE, new)
        if show_in_taskbar:
            u.SetWindowPos(ctypes.wintypes.HWND(hwnd), None, 0, 0, 0, 0,
                           0x0001 | 0x0002 | 0x0040)
            try:
                _ex2 = u.GetWindowLongW(hwnd, _GWL_EXSTYLE)
                if _ex2 & _WS_EX_LAYERED:
                    u.SetWindowLongW(hwnd, _GWL_EXSTYLE, _ex2 & ~_WS_EX_LAYERED)
            except Exception as e:
                log(f"clear WS_EX_LAYERED fail {e}")
    except Exception as e:
        log(f"taskbar exstyle fail {e}")
    try:
        u.SetWindowTextW(ctypes.wintypes.HWND(hwnd), title)
    except Exception:
        pass


def _set_window_icon(hwnd, ico_path):
    """通过 Win32 LoadImageW + WM_SETICON 设置窗口大/小图标。"""
    u = ctypes.windll.user32
    u.LoadImageW.restype = ctypes.wintypes.HICON
    u.LoadImageW.argtypes = [ctypes.wintypes.HINSTANCE, ctypes.wintypes.LPCWSTR,
                             ctypes.wintypes.UINT, ctypes.c_int, ctypes.c_int,
                             ctypes.wintypes.UINT]
    u.SendMessageW.restype = ctypes.c_ssize_t
    u.SendMessageW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT,
                               ctypes.c_size_t, ctypes.c_ssize_t]
    try:
        if not ico_path or not os.path.isfile(ico_path):
            log(f"window icon file missing {ico_path!r}")
            return False
        hicon = u.LoadImageW(None, ico_path, _IMAGE_ICON, 0, 0, _LR_LOADFROMFILE | _LR_SHARED)
        if not hicon:
            log(f"LoadImage fail {ico_path}")
            return False
        for _wp in (_ICON_BIG, _ICON_SMALL):
            u.SendMessageW(ctypes.wintypes.HWND(hwnd), _WM_SETICON, _wp, hicon)
        return True
    except Exception as e:
        log(f"set window icon fail {e}")
        return False


def _win_minimize(hwnd):
    try:
        u = ctypes.windll.user32
        u.ShowWindowAsync.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
        u.ShowWindowAsync.restype = ctypes.wintypes.BOOL
        u.ShowWindowAsync(ctypes.wintypes.HWND(hwnd), _SW_MINIMIZE)
        return True
    except Exception as e:
        log(f"minimize fail {e}")
        return False


def _win_restore(hwnd):
    try:
        u = ctypes.windll.user32
        u.ShowWindowAsync.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
        u.ShowWindowAsync.restype = ctypes.wintypes.BOOL
        u.ShowWindowAsync(ctypes.wintypes.HWND(hwnd), _SW_RESTORE)
        return True
    except Exception:
        return False



