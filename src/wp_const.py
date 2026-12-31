# -*- coding: utf-8 -*-
"""常量、跨平台路径、原子写与 DPI/字体基础定义（仅依赖标准库）。"""
import contextlib, ctypes, os, re, sys, threading

APP_VERSION = "2.20.6"
APP_AUTHOR = "Echo"
APP_WORDMARK = "YONDERLIGHT"
APP_NAME_ZH = "彼方"
APP_DISPLAY = "Yonderlight · 彼方"
APP_CREDIT = "DESIGNED BY ECHO"
APP_USER_MODEL_ID = "Echo.Yonderlight"
IS_FROZEN = getattr(sys, "frozen", False)
APP_NAME = "WallpaperPicker"

# 全项目唯一的平台判定源
IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"


def default_wall_dir():
    """新用户的壁纸目录：个人图片目录；已有配置与环境变量覆盖不变。"""
    return os.path.join(os.path.expanduser("~"), "Pictures", APP_NAME)


WALL_DIR_DEFAULT = os.environ.get("WP_TRIAL_WALL_DIR") or default_wall_dir()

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
def atomic_write(path, mode="wb", *, before_replace=None, **kw):
    """原子写文件：先写隔离临时文件；可在关闭后、原子替换前执行最后校验。"""
    tmp = f"{path}{ATOMIC_TMP_TMPL.format(pid=os.getpid(), tid=threading.get_ident())}"
    try:
        with open(tmp, mode, **kw) as f:
            yield f
        if before_replace is not None:
            before_replace()
        os.replace(tmp, path)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def _migrate_legacy_data():
    """仅显式批准时复制旧版资料；便携试用默认不动 APPDATA。"""
    if os.environ.get("WP_DATA_DIR") or os.environ.get("WP_IMPORT_LEGACY") != "1":
        return
    import shutil

    def linked(path):
        return os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path)

    def copy_new(src, dst):
        if linked(src) or linked(dst) or not os.path.isfile(src) or os.path.exists(dst):
            return
        created = False
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(src, "rb") as inp, open(dst, "xb") as out:
                created = True
                shutil.copyfileobj(inp, out)
        except OSError:
            if created:
                try:
                    os.remove(dst)
                except OSError:
                    pass

    try:
        if not os.path.isabs(LEGACY_DATA_DIR) or not os.path.isdir(LEGACY_DATA_DIR) or linked(LEGACY_DATA_DIR):
            return
        state_names = ("settings.json", "settings.json.bak", "library_state.json", "library_state.json.bak")
        empty_state = not any(os.path.lexists(os.path.join(DATA_DIR, name)) for name in state_names)
        names = (state_names if empty_state else ()) + ("picsum_catalog.json", "thumbs", "wallpapers")
        for name in names:
            src = os.path.join(LEGACY_DATA_DIR, name)
            dst = os.path.join(DATA_DIR, name)
            if linked(src) or linked(dst):
                continue
            if os.path.isdir(src):
                for cur, dirs, files in os.walk(src, followlinks=False):
                    dirs[:] = [d for d in dirs if not linked(os.path.join(cur, d))]
                    rel = os.path.relpath(cur, src)
                    target = os.path.join(dst, rel)
                    if linked(target):
                        dirs[:] = []
                        continue
                    for name in files:
                        copy_new(os.path.join(cur, name), os.path.join(target, name))
            else:
                copy_new(src, dst)
    except OSError:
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
