# -*- coding: utf-8 -*-
"""壁纸落盘与桌面设置：EXIF 归正、cover 裁剪、IDesktopWallpaper 多屏分派。"""
import contextlib, ctypes, ctypes.wintypes, io, os, threading
from PIL import Image
from wp_const import atomic_write, user32
from wp_net import log

# 可重入锁：保护 LAST_PARTIAL_FAIL / LAST_SCREEN_MAP 的复合读写
_SET_LOCK = threading.RLock()
try:
    import winreg
except ImportError:
    winreg = None


def screen_res():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    return max(user32.GetSystemMetrics(0), 1920), max(user32.GetSystemMetrics(1), 1080)


def cover_crop(img, tw, th):
    """等比缩放覆盖目标尺寸后居中裁剪。"""
    iw, ih = img.size
    scale = max(tw / iw, th / ih)
    nw, nh = max(tw, round(iw * scale)), max(th, round(ih * scale))
    if (nw, nh) != (iw, ih):
        img = img.resize((nw, nh), Image.LANCZOS)
    left = (nw - tw) // 2
    top = (nh - th) // 2
    return img.crop((left, top, left + tw, top + th))


def _load_oriented(fp):
    """读取图片并按 EXIF 方向归正，高位深图按量程线性映射后转 RGB。"""
    from PIL import ImageOps
    with Image.open(fp) as raw:
        img = raw
        try:
            img = ImageOps.exif_transpose(img)
        except Exception:
            pass
        if img.mode == "F":
            out = img.point(lambda v: v * 255.0).convert("L").convert("RGB")
        elif img.mode in ("I;16", "I;16B", "I;16L", "I"):
            out = img.convert("I").point(lambda v: v / 257.0).convert("L").convert("RGB")
        elif img.mode != "RGB":
            out = img.convert("RGB")
        else:
            out = img.copy()
        out.load()
        return out


def prepare_wallpaper(data, w, h, out_path):
    """裁剪并原子写入目标分辨率 JPEG 壁纸。"""
    img = _load_oriented(io.BytesIO(data))
    if img.size != (w, h):
        img = cover_crop(img, w, h)
    with atomic_write(out_path) as f:
        img.save(f, "JPEG", quality=92)
    return out_path


def set_wallpaper_win(path):
    """写注册表填充样式并广播 SPI_SETDESKWALLPAPER。"""
    global LAST_PARTIAL_FAIL
    abs_path = os.path.abspath(path)
    with _SET_LOCK:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "WallpaperStyle", 0, winreg.REG_SZ, "10")
            winreg.SetValueEx(k, "TileWallpaper", 0, winreg.REG_SZ, "0")
        ok = user32.SystemParametersInfoW(20, 0, ctypes.create_unicode_buffer(abs_path), 3)
        if not ok:
            raise ctypes.WinError()
        LAST_PARTIAL_FAIL = []
        return True


def refresh_current_wallpaper():
    """重播当前注册表壁纸，触发桌面重绘；返回 (ok, detail)。"""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Control Panel\Desktop") as k:
            cur, _ = winreg.QueryValueEx(k, "Wallpaper")
    except Exception as e:
        return False, f"读注册表失败: {e!r}"
    if not cur or not os.path.isfile(cur):
        return False, f"壁纸文件不存在: {cur!r}"
    try:
        set_wallpaper_win(cur)
    except Exception as e:
        return False, f"重播失败: {e!r}"
    return True, f"已重播 {os.path.basename(cur)}"


# IDesktopWallpaper COM 必须使用 CLSCTX_LOCAL_SERVER(=4)
_CLSCTX_LOCAL_SERVER = 4
_CLSID_DESKTOP_WALLPAPER = "{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}"
_IID_IDESKTOP_WALLPAPER = "{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}"


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.wintypes.DWORD), ("Data2", ctypes.wintypes.WORD),
                ("Data3", ctypes.wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]


@contextlib.contextmanager
def _com_apartment():
    """托管当前线程 STA COM 初始化，仅在 hr in (0, 1) 时配对 CoUninitialize。"""
    ole32, hr = None, None
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.wintypes.DWORD]
        ole32.CoInitializeEx.restype = ctypes.c_long
        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None
        hr = int(ole32.CoInitializeEx(None, 2))
    except Exception as e:
        log(f"CoInitializeEx fail: {e}")
        ole32, hr = None, None
    try:
        yield hr
    finally:
        if ole32 is not None and hr in (0, 1):
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


@contextlib.contextmanager
def _desktop_wallpaper_ctx():
    """托管 COM 公寓与 IDesktopWallpaper 接口指针释放。"""
    with _com_apartment():
        ptr = _desktop_wallpaper()
        try:
            yield ptr
        finally:
            if ptr:
                try:
                    _dw_call(ptr, 2, [], [])
                except Exception:
                    pass


def _desktop_wallpaper():
    """创建 IDesktopWallpaper COM 实例，失败返回 None（调用方需处于 COM 上下文）。"""
    try:
        ole32 = ctypes.windll.ole32
        ole32.CLSIDFromString.argtypes = [ctypes.wintypes.LPCWSTR, ctypes.c_void_p]
        ole32.CLSIDFromString.restype = ctypes.c_long
        ole32.CoCreateInstance.argtypes = [ctypes.POINTER(_GUID), ctypes.c_void_p,
                                           ctypes.wintypes.DWORD,
                                           ctypes.POINTER(_GUID),
                                           ctypes.POINTER(ctypes.c_void_p)]
        ole32.CoCreateInstance.restype = ctypes.c_long
        clsid, iid = _GUID(), _GUID()
        if ole32.CLSIDFromString(_CLSID_DESKTOP_WALLPAPER, ctypes.byref(clsid)) != 0:
            return None
        if ole32.CLSIDFromString(_IID_IDESKTOP_WALLPAPER, ctypes.byref(iid)) != 0:
            return None
        ptr = ctypes.c_void_p()
        if ole32.CoCreateInstance(ctypes.byref(clsid), None, _CLSCTX_LOCAL_SERVER,
                                  ctypes.byref(iid), ctypes.byref(ptr)) != 0 or not ptr:
            return None
        return ptr
    except Exception as e:
        log(f"IDesktopWallpaper init fail: {e}")
        return None


def _dw_call(ptr, idx, arg_types, args):
    vt = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    proto = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *arg_types)
    return proto(vt[idx])(ptr, *args)


def list_monitors():
    """枚举显示器列表 [{'id': str, 'rect': (x, y, w, h)}]，失败返回 []。"""
    out = []
    with _desktop_wallpaper_ctx() as ptr:
        if not ptr:
            return []
        try:
            cnt = ctypes.c_uint(0)
            if _dw_call(ptr, 6, [ctypes.POINTER(ctypes.c_uint)], [ctypes.byref(cnt)]) != 0:
                return []
            for i in range(cnt.value):
                b = ctypes.c_wchar_p()
                if _dw_call(ptr, 5, [ctypes.c_uint, ctypes.POINTER(ctypes.c_wchar_p)],
                            [ctypes.c_uint(i), ctypes.byref(b)]) != 0:
                    continue
                mid_val = b.value
                ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(b, ctypes.c_void_p))
                r = ctypes.wintypes.RECT()
                hr_rect = _dw_call(ptr, 7, [ctypes.c_wchar_p, ctypes.POINTER(ctypes.wintypes.RECT)],
                                   [ctypes.c_wchar_p(mid_val), ctypes.byref(r)])
                if hr_rect != 0 or (r.right - r.left) <= 0 or (r.bottom - r.top) <= 0:
                    continue
                out.append({"id": mid_val,
                            "rect": (r.left, r.top, r.right - r.left, r.bottom - r.top)})
        except Exception as e:
            log(f"list_monitors fail: {e}")
    return out


LAST_PARTIAL_FAIL = []
LAST_SCREEN_MAP = {}


def partial_fail_note():
    """返回部分显示器应用失败的用户提示后缀，无失败返回空串。"""
    try:
        n = len(LAST_PARTIAL_FAIL)
    except Exception:
        return ""
    if not n:
        return ""
    return f"（另有 {n} 块显示器未能应用，详见日志）"


def set_wallpaper_per_monitor(path_map):
    """按显示器 ID 逐屏设置壁纸，返回成功屏数并更新 LAST_PARTIAL_FAIL。"""
    global LAST_PARTIAL_FAIL
    ok_n = 0
    failed = []
    succeeded = []
    with _SET_LOCK:
        with _desktop_wallpaper_ctx() as ptr:
            if not ptr:
                LAST_PARTIAL_FAIL = list(path_map)
                log(f"per-monitor COM unavailable, 0/{len(path_map)} set")
                return 0
            try:
                _pos_hr = _dw_call(ptr, 10, [ctypes.c_uint], [ctypes.c_uint(4)])  # DWPOS_FILL=4
                if _pos_hr != 0:
                    log(f"SetWallpaperPosition(FILL=4) fail hr=0x{_pos_hr & 0xFFFFFFFF:08X}")
                for mid, p in path_map.items():
                    ap = os.path.abspath(p)
                    mid_arg = ctypes.c_wchar_p(mid) if mid else None
                    try:
                        hr = _dw_call(ptr, 3,
                                      [ctypes.c_wchar_p, ctypes.c_wchar_p],
                                      [mid_arg, ctypes.c_wchar_p(ap)])
                    except Exception as e:
                        failed.append(mid)
                        log(f"SetWallpaper exception monitor={mid}: {e}")
                        continue
                    if hr == 0:
                        ok_n += 1
                        succeeded.append(mid)
                    else:
                        failed.append(mid)
                        log(f"SetWallpaper fail monitor={mid} hr={hr}")
            except Exception as e:
                log(f"set_wallpaper_per_monitor fail: {e}")
            finally:
                accounted = set(succeeded) | set(failed)
                for mid in path_map:
                    if mid not in accounted:
                        failed.append(mid)
                LAST_PARTIAL_FAIL = list(failed)
                if failed:
                    log(f"per-monitor partial: {ok_n}/{len(path_map)} ok, "
                        f"failed monitors={failed}")
    return ok_n


def _monitor_rect(m):
    r = (m or {}).get("rect") or (0, 0, 0, 0)
    try:
        return int(r[0]), int(r[1]), int(r[2]), int(r[3])
    except Exception:
        return 0, 0, 0, 0


def primary_monitor(ms=None):
    """按虚拟坐标原点 (0, 0) 识别主显示器。"""
    if ms is None:
        try:
            ms = list_monitors()
        except Exception:
            ms = []
    if not ms:
        return None
    at_origin = [m for m in ms if _monitor_rect(m)[:2] == (0, 0)]
    pool = at_origin or [m for m in ms
                         if _monitor_rect(m)[0] <= 0 <= _monitor_rect(m)[0] + max(_monitor_rect(m)[2] - 1, 0)
                         and _monitor_rect(m)[1] <= 0 <= _monitor_rect(m)[1] + max(_monitor_rect(m)[3] - 1, 0)]
    if not pool:
        return ms[0]
    if len(pool) == 1:
        return pool[0]
    try:
        pw = int(user32.GetSystemMetrics(0)) if user32 else 0
        ph = int(user32.GetSystemMetrics(1)) if user32 else 0
        for m in pool:
            _, _, w, h = _monitor_rect(m)
            if (w, h) == (pw, ph):
                return m
    except Exception:
        pass
    return pool[0]


def _secondary_monitors(ms, primary):
    pid = (primary or {}).get("id")
    return [m for m in (ms or []) if m.get("id") != pid]


def _secondary_out_path(pdir, base, idx, rw, rh):
    """生成不覆盖已有文件的副屏成品路径（保持 _monN_WxH.jpg 后缀）。"""
    suffix = f"_mon{idx}_{rw}x{rh}.jpg"
    n = 0
    while True:
        name = f"{base}{suffix}" if n == 0 else f"{base}_{n}{suffix}"
        path = os.path.join(pdir, name)
        try:
            taken = os.path.exists(path)
        except Exception:
            taken = True
        if not taken:
            return path
        n += 1
        if n > 100000:
            name = f"{base}_{os.getpid()}_{threading.get_ident()}_{n}{suffix}"
            path = os.path.join(pdir, name)
            if not os.path.exists(path):
                return path


def _remember_screens(mapping):
    global LAST_SCREEN_MAP
    LAST_SCREEN_MAP = dict(mapping or {})


def _success_map(pmap, failed, ok_n=None):
    failed = set(failed or [])
    out = {}
    for mid, p in (pmap or {}).items():
        if mid in failed:
            continue
        out[mid] = os.path.abspath(p) if p else p
    if ok_n is not None and len(out) != int(ok_n):
        if int(ok_n) <= 0:
            return {}
        if len(out) > int(ok_n):
            return dict(list(out.items())[: int(ok_n)])
    return out


def _fill_smart_map(path, ok):
    if not ok:
        _remember_screens({})
        return
    ap = os.path.abspath(path) if path else path
    try:
        ms = list_monitors()
    except Exception:
        ms = []
    if ms:
        _remember_screens({m["id"]: ap for m in ms})
    else:
        _remember_screens({"": ap})


def _set_wallpaper_smart_impl(path):
    try:
        ms = list_monitors()
        if len(ms) > 1:
            pmap_all = {m["id"]: path for m in ms}
            n = set_wallpaper_per_monitor(pmap_all)
            if n:
                failed = list(LAST_PARTIAL_FAIL)
                _remember_screens(_success_map(pmap_all, failed, n))
                return True
            log("per-monitor set returned 0, falling back to single API")
    except Exception as e:
        log(f"smart wallpaper fail, fallback: {e}")
    ok = set_wallpaper_win(path)
    _fill_smart_map(path, ok)
    return ok


def _set_wallpaper_fits_impl(data, primary_path, tag=None):
    global LAST_PARTIAL_FAIL
    try:
        ms = list_monitors()
        if len(ms) <= 1:
            LAST_PARTIAL_FAIL = []
            ok = _set_wallpaper_smart_impl(primary_path)
            if ok and not LAST_SCREEN_MAP:
                mid = ms[0]["id"] if ms else ""
                _remember_screens({mid: os.path.abspath(primary_path)})
            elif not ok:
                _remember_screens({})
            return ok
        primary = primary_monitor(ms) or ms[0]
        pdir = os.path.dirname(os.path.abspath(primary_path))
        pmap = {primary["id"]: os.path.abspath(primary_path)}
        base = os.path.splitext(os.path.basename(primary_path))[0]
        if tag is not None:
            base = tag
        try:
            import wp_history as _wh
        except Exception as e:
            log(f"wp_history delayed import fail: {e}")
            _wh = None
        for i, m in enumerate(_secondary_monitors(ms, primary), 1):
            _, _, rw, rh = m["rect"]
            outp = _secondary_out_path(pdir, base, i, rw, rh)
            snap = None
            if _wh is not None:
                try:
                    snap = _wh.snapshot_target(outp)
                except Exception as e:
                    log(f"snapshot secondary fail: {e}")
                    snap = None
            pmap[m["id"]] = outp
            prepare_wallpaper(data, rw, rh, pmap[m["id"]])
            if _wh is not None and snap is not None and os.path.isfile(pmap[m["id"]]):
                try:
                    _wh.register_generated(pmap[m["id"]], snap)
                except Exception as e:
                    log(f"register generated fail: {e}")
        n = set_wallpaper_per_monitor(pmap)
        if n == len(pmap):
            _remember_screens(_success_map(pmap, [], n))
            return True
        if n:
            failed = list(LAST_PARTIAL_FAIL)
            log(f"fits: partial success {n}/{len(pmap)}，失败屏={failed}；"
                f"仅对失败屏回退主屏图，成功的屏保持不变")
            applied = _success_map(pmap, failed, n)
            if failed:
                try:
                    retry = {mid: os.path.abspath(primary_path) for mid in failed}
                    m2 = set_wallpaper_per_monitor(retry)
                    log(f"fits: 失败屏补设 {m2}/{len(failed)}")
                    still = [mid for mid in failed if mid in LAST_PARTIAL_FAIL]
                    LAST_PARTIAL_FAIL = still
                    for mid in failed:
                        if mid not in still:
                            applied[mid] = os.path.abspath(primary_path)
                    if still:
                        log(f"fits: 补设后仍失败的屏={still}")
                except Exception as e:
                    log(f"fits: 补设异常: {e}")
            _remember_screens(applied)
            return True
        log("fits: per-monitor set returned 0, falling back to single API")
    except Exception as e:
        log(f"fits wallpaper fail, fallback to single: {e}")
    ok = _set_wallpaper_smart_impl(primary_path)
    if not ok:
        _remember_screens({})
    return ok


def set_wallpaper_smart(path):
    """多屏逐屏设置同一壁纸，失败自动回退单屏 API。"""
    with _SET_LOCK:
        return _set_wallpaper_smart_impl(path)


def set_wallpaper_per_monitor_fits(data, primary_path, tag=None):
    """多屏按各屏分辨率独立裁剪并设置，部分失败仅对失败屏补设主屏图。"""
    with _SET_LOCK:
        return _set_wallpaper_fits_impl(data, primary_path, tag)


def apply_fitted(data, path, tag=None):
    """按屏适配并设置壁纸，返回实际成功的 {屏幕ID: 路径} 映射。"""
    with _SET_LOCK:
        _remember_screens({})
        ok = _set_wallpaper_fits_impl(data, path, tag)
        applied = dict(LAST_SCREEN_MAP)
        if ok and not applied and path:
            try:
                ms = list_monitors()
            except Exception:
                ms = []
            ap = os.path.abspath(path)
            if ms:
                applied = {m["id"]: ap for m in ms}
            else:
                applied = {"": ap}
            _remember_screens(applied)
        return applied
