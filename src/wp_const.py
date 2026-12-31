# -*- coding: utf-8 -*-
"""常量、跨平台路径、原子写与 DPI/字体基础定义（仅依赖标准库）。"""
import contextlib, ctypes, os, re, sys, threading

APP_VERSION = "2.17.0"
APP_AUTHOR = "Echo"
APP_DISPLAY = "Echo's Wallpaper"
IS_FROZEN = getattr(sys, "frozen", False)
APP_NAME = "WallpaperPicker"

# 全项目唯一的平台判定源
IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


def default_wall_dir():
    """成品壁纸默认目录：用户图片目录下的 WallpaperPicker。"""
    home = os.path.expanduser("~")
    return os.path.join(home, "Pictures", APP_NAME)


WALL_DIR_DEFAULT = default_wall_dir()

if IS_MAC:
    _DATA_DIR_FALLBACK = os.path.join(
        os.path.expanduser("~"), "Library", "Application Support", APP_NAME)
elif IS_FROZEN:
    _BASE_DIR = os.path.dirname(sys.executable)
    _DATA_DIR_FALLBACK = os.path.join(_BASE_DIR, "data")
else:
    _BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    _DATA_DIR_FALLBACK = os.path.join(_BASE_DIR, "data")

DATA_DIR = os.environ.get("WP_DATA_DIR") or _DATA_DIR_FALLBACK
LEGACY_DATA_DIR = (os.path.join(os.environ.get("APPDATA", ""), APP_NAME)
                   if IS_WIN else "")
_ICO_DIRS = (getattr(sys, "_MEIPASS", ""),
             globals().get("_BASE_DIR", os.path.dirname(os.path.abspath(__file__))))
ICO_FILE = next((os.path.join(d, "app.ico") for d in _ICO_DIRS
                 if d and os.path.isfile(os.path.join(d, "app.ico"))), "")
THUMB_CACHE = os.path.join(DATA_DIR, "thumbs")
SETTINGS_FILE = os.path.join(DATA_DIR, "settings.json")
WAKE_FILE = os.path.join(DATA_DIR, "wake")
SETTINGS_LOCK = threading.Lock()
for d in (DATA_DIR, THUMB_CACHE):
    os.makedirs(d, exist_ok=True)

# 原子写临时后缀单一真源（生成侧与 GC 回收侧共用）
ATOMIC_TMP_TMPL = ".tmp.{pid}.{tid}"
ATOMIC_TMP_RE = re.compile(
    re.escape(ATOMIC_TMP_TMPL)
    .replace(re.escape("{pid}"), r"[0-9]+")
    .replace(re.escape("{tid}"), r"[0-9]+")
    + r"$"
)


@contextlib.contextmanager
def atomic_write(path, mode="wb", **kw):
    """原子写文件：先写进程+线程隔离临时文件，成功后再 os.replace 替换目标。"""
    tmp = f"{path}{ATOMIC_TMP_TMPL.format(pid=os.getpid(), tid=threading.get_ident())}"
    try:
        with open(tmp, mode, **kw) as f:
            yield f
        os.replace(tmp, path)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def _migrate_legacy_data():
    """首次以自包含模式启动时迁移 %APPDATA% 旧数据；显式 WP_DATA_DIR 时跳过。"""
    if os.environ.get("WP_DATA_DIR"):
        return
    try:
        if not os.path.isdir(LEGACY_DATA_DIR):
            return
        import shutil
        for name in ("settings.json", "picsum_catalog.json", "thumbs", "wallpapers"):
            src = os.path.join(LEGACY_DATA_DIR, name)
            dst = os.path.join(DATA_DIR, name)
            if os.path.isdir(src) and os.path.isdir(dst):
                if not os.listdir(dst):
                    try:
                        shutil.rmtree(dst)
                    except OSError:
                        pass
                else:
                    for _root, _dirs, _files in os.walk(src):
                        rel = os.path.relpath(_root, src)
                        for _f in _files:
                            s = os.path.join(_root, _f)
                            d = os.path.join(dst, rel, _f) if rel != "." \
                                else os.path.join(dst, _f)
                            os.makedirs(os.path.dirname(d), exist_ok=True)
                            if not os.path.exists(d):
                                try:
                                    shutil.move(s, d)
                                except OSError:
                                    pass
                    continue
            if os.path.exists(src) and not os.path.exists(dst):
                shutil.move(src, dst)
    except Exception:
        pass


_migrate_legacy_data()


def check_wall_dir(d):
    """校验壁纸目录可写，可用返回 True。"""
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".wp_probe")
        with open(probe, "w") as f:
            f.write("1")
        os.remove(probe)
        return True
    except Exception:
        return False


UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15"
      if IS_MAC else
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) WallpaperPicker/1.0")

user32 = ctypes.windll.user32 if IS_WIN else None


def _sys_dpi():
    """读取系统 DPI；非 Windows 返回 None，交由 Tk 自行缩放。"""
    if not IS_WIN:
        return None
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        return ctypes.windll.user32.GetDpiForSystem()
    except Exception:
        return 96


DPI = _sys_dpi()
FS = max(1.0, min(2.0, (DPI or 96) / 96.0))
CS = max(1.0, min(2.25, (DPI or 96) / 96.0))

def _detect_win_font_family():
    """扫描系统与用户字体目录，优选本机已安装的现代中英文 UI 字体（无 Tk 副作用）。"""
    dirs = [
        "C:/Windows/Fonts",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Windows", "Fonts"),
    ]
    names = []
    for d in dirs:
        if not d or not os.path.isdir(d):
            continue
        try:
            for fn in os.listdir(d):
                low = fn.lower()
                if low.endswith((".ttf", ".otf", ".ttc")):
                    names.append(low)
        except OSError:
            continue
    for fn in names:
        if "misans" in fn:
            return "MiSans"
    for fn in names:
        if "harmonyos_sans_sc" in fn or "harmonyossans" in fn:
            return "HarmonyOS Sans SC"
    for fn in names:
        if "notosanssc" in fn or "noto sans sc" in fn:
            return "Noto Sans SC"
    for fn in names:
        if "sourcehansans" in fn:
            return "Source Han Sans SC"
    return "Microsoft YaHei UI"


if IS_MAC:
    FONT_FAMILY = "PingFang SC"
elif IS_WIN:
    FONT_FAMILY = _detect_win_font_family()
else:
    FONT_FAMILY = ""


def _fs(pt):
    return max(8, int(round(pt * FS)))
