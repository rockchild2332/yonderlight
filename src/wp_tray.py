# -*- coding: utf-8 -*-
"""系统托盘适配：菜单、单击/双击路由与状态文案（无 Tk 依赖）。"""
import threading
import time

from wp_const import APP_DISPLAY, APP_NAME, IS_MAC, user32
from wp_i18n import current_lang, t as _t
from wp_net import log


_ROTATE_LATE_GRACE = 15
_ROTATE_BOOT_GRACE = 15
_ROTATE_INFLIGHT_STALE = 900
_WM_RBUTTONUP = 0x0205
_TOOLTIP_MAX = 120
_MODE_TIP = {
    "online": "在线随机",
    "favorites": "仅收藏",
    "local": "仅本地",
    "mixed": "收藏+在线",
    "schedule": "时段主题",
}
_MODE_TIP_EN = {
    "online": "Online",
    "favorites": "Favorites",
    "local": "Local",
    "mixed": "Mixed",
    "schedule": "Scheduled",
}


def _mode_tip(mode):
    zh = _MODE_TIP.get(mode)
    if not zh:
        return ""
    return _t(zh, _MODE_TIP_EN.get(mode, zh))


def _rbutton_up():
    try:
        from pystray._util import win32 as _psw32
        return int(getattr(_psw32, "WM_RBUTTONUP", _WM_RBUTTONUP))
    except Exception:
        return _WM_RBUTTONUP


def _as_ts(v):
    try:
        if isinstance(v, bool):
            return 0.0
        f = float(v)
        if f != f or f <= 0:
            return 0.0
        if f == float("inf") or f == float("-inf"):
            return 0.0
        return f
    except Exception:
        return 0.0


def _ts_age(v, now):
    ts = _as_ts(v)
    if ts <= 0.0:
        return 0.0, False
    age = now - ts
    if age < 0:
        return 0.0, False
    return age, True


def _fmt_countdown(sec):
    try:
        sec = int(sec)
    except Exception:
        sec = 0
    if sec < 0:
        sec = 0
    if sec < 60:
        return _t("{s} 秒", "{s}s", s=sec)
    if sec < 3600:
        return _t("{m} 分钟", "{m} min", m=sec // 60)
    hours = sec // 3600
    minutes = (sec % 3600) // 60
    if minutes:
        return _t("{h} 小时 {m} 分钟", "{h} hr {m} min", h=hours, m=minutes)
    en_unit = "hr" if hours == 1 else "hrs"
    return _t("{h} 小时", "{h} " + en_unit, h=hours)


def _legal_last_rotate(lr):
    if not lr:
        return None
    try:
        if isinstance(lr, bool):
            return None
        if isinstance(lr, str) and lr.strip() != lr:
            return None
        lr_f = float(lr)
        if not (lr_f > 0) or lr_f != lr_f:
            return None
        if lr_f == float("inf") or lr_f == float("-inf"):
            return None
        return lr_f
    except Exception:
        return None


def _inflight_active(st, now):
    age, ok = _ts_age(st.get("rotate_inflight"), now)
    return bool(ok and age <= _ROTATE_INFLIGHT_STALE)


def _future_left(ts, now):
    stamp = _as_ts(ts)
    if stamp <= 0.0:
        return None
    left = int(stamp - now)
    if left > 0:
        return left
    return None


def tray_status_text(st, now=None):
    st = st if isinstance(st, dict) else {}
    t = time.time() if now is None else now
    inflight = _inflight_active(st, t)
    if not st.get("auto_rotate", False):
        if inflight:
            return _t("运行中 · 正在换图…", "Running · Changing wallpaper…")
        return _t("运行中 · 自动换图已关", "Running · Auto-rotate off")
    try:
        interval = max(10, int(st.get("interval_min", 60))) * 60
    except Exception:
        interval = 3600
    if inflight:
        return _t("运行中 · 正在换图…", "Running · Changing wallpaper…")
    nra_left = None
    nra = st.get("next_rotate_attempt")
    if nra:
        try:
            nra_left = int(float(nra) - t)
        except Exception:
            nra_left = None
    if nra_left is not None and nra_left > 0:
        cd = _fmt_countdown(nra_left)
        if st.get("rotate_fused"):
            return _t("运行中 · 连续失败已暂停（{cd}后重试）",
                      "Running · Paused after failures (retry in {cd})", cd=cd)
        return _t("运行中 · {cd}后重试换图", "Running · Retrying in {cd}", cd=cd)
    lr_f = _legal_last_rotate(st.get("last_rotate"))
    if lr_f is None:
        nxt = _future_left(st.get("rotate_next_at"), t)
        if nxt is not None:
            return _t("运行中 · {cd}后换图", "Running · Next in {cd}",
                      cd=_fmt_countdown(nxt))
        return _t("运行中 · 即将首次换图", "Running · First rotation soon")
    left = int(interval - (t - lr_f))
    if left <= 0:
        late = t - lr_f - interval
        _run_age, _run_ok = _ts_age(st.get("run_started_at"), t)
        if late <= _ROTATE_LATE_GRACE or (_run_ok and _run_age <= _ROTATE_BOOT_GRACE):
            return _t("运行中 · 正在换图…", "Running · Changing wallpaper…")
        if st.get("rotate_fused"):
            return _t("运行中 · 连续失败已暂停，请手动换图或检查网络",
                      "Running · Paused after failures, check network")
        return _t("运行中 · 换图失败，退避重试中", "Running · Rotation failed, retrying")
    return _t("运行中 · {cd}后换图", "Running · Next in {cd}", cd=_fmt_countdown(left))


def tray_tooltip_text(st, now=None):
    st = st if isinstance(st, dict) else {}
    status = tray_status_text(st, now=now)
    prefix = _t("运行中 · ", "Running · ")
    body = status[len(prefix):] if status.startswith(prefix) else status
    parts = [APP_DISPLAY, _t("公开版", "Public"), body]
    if st.get("auto_rotate", False):
        mode = str(st.get("rotation_mode") or "").strip().lower()
        if mode not in _MODE_TIP:
            mode = "schedule" if st.get("theme_sched_on") else "online"
        label = _mode_tip(mode)
        if label:
            parts.append(label)
    text = " · ".join(parts)
    if len(text) > _TOOLTIP_MAX:
        return text[:_TOOLTIP_MAX]
    return text


class TrayCallbacks:
    """托盘到 GUI 的显式回调边界。"""

    def __init__(self, *, on_show, on_next, on_undo, on_quit,
                 on_toggle_autostart, autostart_checked, status_text,
                 enqueue=None, on_toggle_rotate=None, rotate_checked=None,
                 can_undo=None, tooltip_text=None):
        self.on_show = on_show
        self.on_next = on_next
        self.on_undo = on_undo
        self.on_quit = on_quit
        self.on_toggle_autostart = on_toggle_autostart
        self.autostart_checked = autostart_checked
        self.status_text = status_text
        self.enqueue = enqueue
        self.on_toggle_rotate = on_toggle_rotate
        self.rotate_checked = rotate_checked
        self.can_undo = can_undo
        self.tooltip_text = tooltip_text

    def dispatch(self, fn):
        if fn is None:
            return
        if self.enqueue is not None:
            self.enqueue(fn)
        else:
            fn()


def _fallback_icon(size=64):
    from PIL import Image
    return Image.new("RGBA", (size, size), (40, 40, 44, 255))


def _dbl_gap(user32_mod=None):
    u = user32 if user32_mod is None else user32_mod
    try:
        return max(0.15, u.GetDoubleClickTime() / 1000.0)
    except Exception:
        return 0.5


class TrayService:
    """托盘图标生命周期与单击/双击路由。"""

    def __init__(self, callbacks, icon_image=None, *,
                 pystray_mod=None, win32_icon_cls=None,
                 user32_mod=None, start=True, timer_factory=None):
        self.callbacks = callbacks
        self.icon_image = icon_image
        self._pystray_mod = pystray_mod
        self._win32_icon_cls = win32_icon_cls
        self._user32_mod = user32_mod
        self._start = start
        self._timer_factory = timer_factory or threading.Timer
        self.icon = None
        self.thread = None
        self._lock = threading.Lock()
        self._stopped = False
        self._last_click = 0.0
        self._pending = None
        self._last_tip = None
        self._build_menu = None
        self._menu_lang = None

    def setup(self):
        return _setup_tray(self)

    def stop(self):
        with self._lock:
            self._stopped = True
            pend = self._pending
            self._pending = None
            icon = self.icon
            self.icon = None
        if pend is not None:
            try:
                pend.cancel()
            except Exception:
                pass
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass

    def refresh_tooltip(self):
        with self._lock:
            if self._stopped or self.icon is None:
                return
            icon = self.icon
            last_tip = self._last_tip
        fn = getattr(self.callbacks, "tooltip_text", None)
        if not callable(fn):
            return
        try:
            text = fn()
        except Exception as e:
            log(f"tray tooltip text fail {e}")
            return
        if not text or text == last_tip:
            return
        with self._lock:
            if self._stopped or self.icon is not icon:
                return
            if text == self._last_tip:
                return
            try:
                icon.title = text
                self._last_tip = text
            except Exception as e:
                log(f"tray tooltip update fail {e}")

    def refresh_menu(self):
        with self._lock:
            if self._stopped or self.icon is None:
                return
            icon = self.icon
            builder = self._build_menu
            need_rebuild = callable(builder) and self._menu_lang != current_lang()
        try:
            if need_rebuild:
                new_menu = builder()
                with self._lock:
                    if self._stopped or self.icon is not icon:
                        return
                    icon.menu = new_menu
                    self._menu_lang = current_lang()
            updater = getattr(icon, "update_menu", None)
            if callable(updater):
                updater()
                return
            updater = getattr(icon, "_update_menu", None)
            if callable(updater):
                updater()
        except Exception as e:
            log(f"tray menu refresh fail {e}")

    def handle_click(self):
        """左键抬起：间隔内双击换壁纸，否则延迟后打开主界面。"""
        now = time.monotonic()
        gap = _dbl_gap(self._user32_mod)
        do_next = False
        old_pend = None
        with self._lock:
            if self._stopped:
                return
            old_pend = self._pending
            self._pending = None
            if now - self._last_click < gap:
                self._last_click = 0.0
                do_next = True
            else:
                self._last_click = now
                new_pend = None

                def _fire_single():
                    with self._lock:
                        if self._stopped or self._pending is not new_pend:
                            return
                        self._pending = None
                        self._last_click = 0.0
                    self.callbacks.dispatch(self.callbacks.on_show)

                new_pend = self._timer_factory(gap + 0.02, _fire_single)
                self._pending = new_pend
                new_pend.start()
        if old_pend is not None:
            try:
                old_pend.cancel()
            except Exception:
                pass
        if do_next:
            self.callbacks.dispatch(self.callbacks.on_next)


def _setup_tray(service):
    pystray = service._pystray_mod
    if pystray is None:
        try:
            import pystray as pystray
        except Exception as e:
            log(f"pystray unavailable {e}")
            return None
    try:
        Item = pystray.MenuItem
        Menu = pystray.Menu
    except Exception:
        try:
            from pystray import MenuItem as Item, Menu as Menu
        except Exception as e:
            log(f"pystray unavailable {e}")
            return None

    icon_img = service.icon_image
    if icon_img is None:
        icon_img = _fallback_icon(64)
    else:
        try:
            icon_img = icon_img.convert("RGBA")
        except Exception:
            pass

    cb = service.callbacks
    rbutton_up = _rbutton_up()

    def on_show(icon, item):
        cb.dispatch(cb.on_show)

    def on_next(icon, item):
        cb.dispatch(cb.on_next)

    def on_undo(icon, item):
        cb.dispatch(cb.on_undo)

    def on_quit(icon, item):
        cb.dispatch(cb.on_quit)

    def is_checked(item):
        try:
            return bool(cb.autostart_checked())
        except Exception:
            return False

    def _dispatch_toggle(fn):
        if fn is None:
            return
        if cb.enqueue is not None:
            def _run():
                try:
                    fn()
                finally:
                    service.refresh_menu()
            cb.enqueue(_run)
        else:
            try:
                fn()
            finally:
                service.refresh_menu()

    def on_autostart(icon, item):
        _dispatch_toggle(cb.on_toggle_autostart)

    def status_line(*_a):
        return cb.status_text()

    undo_kw = {}
    if callable(getattr(cb, "can_undo", None)):
        def undo_enabled(item):
            try:
                return bool(cb.can_undo())
            except Exception:
                return False
        undo_kw["enabled"] = undo_enabled

    has_rotate_toggle = (callable(getattr(cb, "on_toggle_rotate", None))
                         and callable(getattr(cb, "rotate_checked", None)))
    if has_rotate_toggle:
        def is_rotate_checked(item):
            try:
                return bool(cb.rotate_checked())
            except Exception:
                return False

        def on_rotate_toggle(icon, item):
            _dispatch_toggle(cb.on_toggle_rotate)

    def _build_menu():
        menu_items = [
            Item(text=status_line, action=None, enabled=False),
            Menu.SEPARATOR,
            Item(_t("打开主界面", "Open Window"), on_show, default=True),
            Item(_t("换一张壁纸", "Next Wallpaper"), on_next),
            Item(_t("上一张壁纸", "Previous Wallpaper"), on_undo, **undo_kw),
            Menu.SEPARATOR,
        ]
        if has_rotate_toggle:
            menu_items.append(Item(_t("自动换壁纸", "Auto-Rotate"), on_rotate_toggle,
                                   checked=is_rotate_checked))
        menu_items.extend([
            Item(_t("开机自启", "Launch at Startup"), on_autostart, checked=is_checked),
            Menu.SEPARATOR,
            Item(_t("退出", "Quit"), on_quit),
        ])
        return Menu(*menu_items)

    service._build_menu = _build_menu
    service._menu_lang = current_lang()
    menu = _build_menu()

    TrayIcon = getattr(pystray, "Icon", None)
    win32_cls = service._win32_icon_cls
    if win32_cls is None and service._pystray_mod is None:
        try:
            from pystray import _win32 as _psw
            win32_cls = _psw.Icon
        except Exception as e:
            log(f"tray dblclk subclass fail {e}")
            win32_cls = None

    if win32_cls is not None:
        try:
            class TrayIcon(win32_cls):
                def __call__(self):
                    service.handle_click()

                def _on_notify(self, wparam, lparam):
                    if lparam == rbutton_up:
                        try:
                            refresh = getattr(self, "_update_menu", None)
                            if not callable(refresh):
                                refresh = getattr(self, "update_menu", None)
                            if callable(refresh):
                                refresh()
                        except Exception as e:
                            log(f"tray rbutton menu refresh fail {e}")
                    parent = getattr(super(TrayIcon, self), "_on_notify", None)
                    if callable(parent):
                        return parent(wparam, lparam)
                    return None
        except Exception as e:
            log(f"tray dblclk subclass fail {e}")
            TrayIcon = getattr(pystray, "Icon", None)

    if TrayIcon is None:
        log("pystray unavailable missing Icon")
        return None

    tip = APP_DISPLAY + _t(" · 公开版", " · Public") + _t("（单击打开 · 双击换壁纸）",
                           " (Click to open · Double-click for next)")
    tip_fn = getattr(cb, "tooltip_text", None)
    if callable(tip_fn):
        try:
            dyn = tip_fn()
            if dyn:
                tip = dyn
        except Exception:
            pass
    service.icon = TrayIcon(APP_NAME, icon_img, tip, menu)
    service._last_tip = tip
    if not service._start:
        return service.icon
    if IS_MAC:
        service.icon.run_detached()
        service.thread = None
    else:
        service.thread = threading.Thread(target=service.icon.run, daemon=True)
        service.thread.start()
    return service.icon
