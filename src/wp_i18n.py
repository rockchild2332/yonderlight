# -*- coding: utf-8 -*-
"""双语核心引擎（系统语言自动探测、中英切换、时长格式化与作品导览短语）。"""
import ctypes
import locale
import os
import queue
import re
import threading
import time
from collections import OrderedDict

from wp_const import IS_WIN

VALID_LANG_MODES = ("auto", "zh", "en")

_LOCK = threading.RLock()
_LANG_MODE = "auto"
_ACTIVE_LANG = "zh"

_RE_CR_TAIL = re.compile(r"\s*[\(（]\s*©[^)）]*[\)）]\s*$")
_RE_WS = re.compile(r"\s+")
_RE_CJK = re.compile(r"[\u4e00-\u9fff]")
_RE_LATIN = re.compile(r"[A-Za-z]")

_GENERIC_NAMES = frozenset({
    "bing", "bing 每日", "unsplash", "pexels", "skypixel", "picsum",
    "local", "本地", "本地文件夹", "本地壁纸", "壁纸", "wallpaper",
    "unknown", "anonymous",
})

_CAPTION_POOL_LOCK = threading.Lock()
_CAPTION_QUEUE = None
_CAPTION_WORKERS = []
_CAPTION_MAX_WORKERS = 2
_CAPTION_QUEUE_MAX = 32
_CAPTION_PENDING = {}
_CAPTION_FAILURES = OrderedDict()
_CAPTION_FOLLOWERS_MAX = 8
_CAPTION_FAILURE_TTL = 30.0
_CAPTION_FAILURE_MAX = 128


def normalize_lang_mode(mode) -> str:
    """将语言模式归一化为 'auto' / 'zh' / 'en'，非法值一律回退 'auto'。"""
    if isinstance(mode, str):
        val = mode.strip().lower()
        if val in VALID_LANG_MODES:
            return val
    return "auto"


def _lang_from_tag(tag) -> str:
    """将区域字符串（如 zh_CN / en-US / Chinese (Simplified)）解析为 'zh'/'en'/''。"""
    if not isinstance(tag, str):
        return ""
    low = tag.strip().lower()
    if not low:
        return ""
    if low == "zh" or low.startswith(("zh-", "zh_")) or "chinese" in low:
        return "zh"
    if low == "en" or low.startswith(("en-", "en_")) or "english" in low:
        return "en"
    return ""


def detect_system_lang() -> str:
    """探测运行环境界面语言：优先 WP_UI_LANG，次选 Windows UI 语言与 locale。"""
    env_lang = _lang_from_tag(os.environ.get("WP_UI_LANG") or "")
    if env_lang:
        return env_lang

    if IS_WIN:
        try:
            lid = int(ctypes.windll.kernel32.GetUserDefaultUILanguage())
            if lid > 0:
                return "zh" if (lid & 0x3FF) == 0x04 else "en"
        except Exception:
            pass

    try:
        loc = locale.getlocale()
        code = loc[0] if isinstance(loc, (tuple, list)) and loc else ""
        if code:
            parsed = _lang_from_tag(str(code))
            return parsed if parsed else "en"
    except Exception:
        pass

    for key in ("LC_ALL", "LC_MESSAGES", "LANG"):
        val = (os.environ.get(key) or "").strip()
        if val:
            parsed = _lang_from_tag(val)
            return parsed if parsed else "en"

    return "en"


def set_lang(mode: str) -> str:
    """设置界面语言模式（auto/zh/en），更新并返回当前生效语言（zh/en）。"""
    global _LANG_MODE, _ACTIVE_LANG
    norm = normalize_lang_mode(mode)
    active = detect_system_lang() if norm == "auto" else norm
    with _LOCK:
        _LANG_MODE = norm
        _ACTIVE_LANG = active
    return active


def get_lang_mode() -> str:
    """返回当前配置的语言模式：'auto'、'zh' 或 'en'。"""
    with _LOCK:
        return _LANG_MODE


def current_lang() -> str:
    """返回当前实际生效的界面语言：'zh' 或 'en'。"""
    with _LOCK:
        return _ACTIVE_LANG


def is_en() -> bool: return current_lang() == "en"
def is_zh() -> bool: return current_lang() == "zh"
def _resolve_lang(lang=None) -> str: return lang if lang in ("zh", "en") else current_lang()


def t(zh: str, en: str, **kw) -> str:
    """按当前生效语言选择中文或英文文案，并在提供关键字参数时安全格式化。"""
    tpl = en if current_lang() == "en" else zh
    if not kw:
        return tpl
    try:
        return tpl.format(**kw)
    except (KeyError, ValueError, IndexError):
        return tpl


def _clamp_minutes(minutes) -> int:
    try:
        return max(1, int(minutes))
    except (TypeError, ValueError):
        return 60


def fmt_interval_short(minutes: int, lang=None) -> str:
    """紧凑轮换间隔文案（中文：10 分钟 / 1 小时；英文：10M / 1H）。"""
    m = _clamp_minutes(minutes)
    lg = _resolve_lang(lang)
    if lg == "en":
        if m < 60:
            return f"{m}M"
        h, r = divmod(m, 60)
        return f"{h}H" if r == 0 else f"{h}H {r}M"
    if m < 60:
        return f"{m} 分钟"
    h, r = divmod(m, 60)
    return f"{h} 小时" if r == 0 else f"{h} 小时 {r} 分"


def fmt_interval_long(minutes: int, lang=None) -> str:
    """完整轮换间隔文案（中文：每 30 分钟 / 每 1 小时；英文：Every 30 min / Every 1 hr）。"""
    m = _clamp_minutes(minutes)
    lg = _resolve_lang(lang)
    if lg == "en":
        if m < 60:
            return f"Every {m} min"
        h, r = divmod(m, 60)
        unit = "hr" if h == 1 else "hrs"
        return f"Every {h} {unit}" if r == 0 else f"Every {h} {unit} {r} min"
    if m < 60:
        return f"每 {m} 分钟"
    h, r = divmod(m, 60)
    return f"每 {h} 小时" if r == 0 else f"每 {h} 小时 {r} 分钟"


def _clean_ws(text) -> str:
    if not isinstance(text, str):
        return ""
    return _RE_WS.sub(" ", text).strip()


def _strip_cr_tail(text: str) -> str:
    s = _clean_ws(text)
    while s:
        nxt = _RE_CR_TAIL.sub("", s).strip()
        if nxt == s:
            break
        s = nxt
    return s


def _truncate_caption(text: str, max_chars: int = 96) -> str:
    """按词/字边界温柔截断导览短语并补省略号，防止拉爆舞台或灯箱。"""
    s = _clean_ws(text)
    try:
        limit = int(max_chars)
    except (TypeError, ValueError):
        limit = 96
    if limit <= 0:
        limit = 96
    limit = max(12, limit)
    if len(s) <= limit:
        return s
    cut = s[: limit - 1]
    if (not _RE_CJK.search(cut[-4:])) and limit >= 16:
        idx = cut.rfind(" ")
        if idx >= int((limit - 1) * 0.65):
            cut = cut[:idx]
    cut = cut.rstrip(" ,.;:，。；：、-—")
    return (cut or s[: limit - 1].rstrip()) + "…"


def clean_item_desc(item: dict) -> str:
    """提取干净上游作品简介；与标题/来源重复或过短（<6 字符）时返回空串。"""
    if not isinstance(item, dict):
        return ""
    label = _clean_ws(item.get("label") or "").rstrip("….").strip()
    author = _clean_ws(item.get("author") or "")
    label_cf = label.casefold()
    author_cf = author.casefold()

    candidates = []
    raw_desc = item.get("desc")
    if isinstance(raw_desc, str) and raw_desc.strip():
        candidates.append(_strip_cr_tail(raw_desc))
    raw_cr = item.get("cr")
    if isinstance(raw_cr, str) and raw_cr.strip():
        candidates.append(_strip_cr_tail(raw_cr))

    for cand in candidates:
        if len(cand) < 6:
            continue
        cf = cand.casefold()
        if cf in _GENERIC_NAMES:
            continue
        if label_cf and cf == label_cf:
            continue
        if author_cf and cf == author_cf:
            continue
        return cand
    return ""


def _needs_translation(raw: str, tgt_lang: str) -> bool:
    if not raw:
        return False
    has_cjk = bool(_RE_CJK.search(raw))
    if tgt_lang == "en":
        return has_cjk
    if tgt_lang == "zh":
        return (not has_cjk) and bool(_RE_LATIN.search(raw))
    return False


def _get_cached_caption(raw: str, tgt_lang: str) -> str:
    try:
        import wp_translate as _tr
        fn = getattr(_tr, "get_cached_caption", None)
        res = fn(raw, tgt_lang) if callable(fn) else ""
        return res if isinstance(res, str) else ""
    except Exception:
        return ""


def _translate_caption(raw: str, tgt_lang: str) -> str:
    try:
        import wp_translate as _tr
        fn = getattr(_tr, "translate_caption", None)
        res = fn(raw, tgt_lang) if callable(fn) else ""
        return res if isinstance(res, str) else ""
    except Exception:
        return ""


def _valid_author(item: dict) -> str:
    author = _clean_ws(item.get("author") or "")
    return "" if (not author or author.casefold() in _GENERIC_NAMES) else author


def _dim_label(item: dict) -> str:
    try:
        w, h = int(item.get("w") or 0), int(item.get("h") or 0)
        return f"{w}×{h}" if (w > 0 and h > 0) else ""
    except (TypeError, ValueError):
        return ""


def format_item_caption(item: dict, *, lang=None, max_chars: int = 96) -> str:
    """生成作品导览短语：优先上游简介（命中译文缓存则用译文），无简介时给克制馆藏微签。"""
    tgt = _resolve_lang(lang)
    item = item if isinstance(item, dict) else {}
    raw = clean_item_desc(item)
    if raw:
        if _needs_translation(raw, tgt):
            cached = _get_cached_caption(raw, tgt)
            if cached:
                return _truncate_caption(cached, max_chars)
        return _truncate_caption(raw, max_chars)

    sid = str(item.get("sid") or "")
    if sid.startswith("l"):
        name = _clean_ws(item.get("label") or "") or sid
        dim = _dim_label(item)
        if tgt == "en":
            txt = (f"Local archive · {name} ({dim}), native resolution."
                   if dim else f"Local archive · {name}, native resolution.")
        else:
            txt = (f"本地私藏 · {name}（{dim}），原画直出。"
                   if dim else f"本地私藏 · {name}，原画直出。")
        return _truncate_caption(txt, max_chars)

    author = _valid_author(item)
    if author:
        if tgt == "en":
            txt = f"By {author} · Curated widescreen frame for your desktop."
        else:
            txt = f"由 {author} 创作 · 精选横屏构图，适配当前桌面光影。"
        return _truncate_caption(txt, max_chars)

    if tgt == "en":
        return _truncate_caption("Curated high-resolution artwork, ready for your desktop.", max_chars)
    return _truncate_caption("精选高分横屏壁纸 · 静候于你的桌面展开。", max_chars)


def _caption_worker(q: queue.Queue):
    while True:
        key = q.get()
        translated = ""
        try:
            translated = _translate_caption(*key)
        except Exception:
            pass
        finally:
            with _CAPTION_POOL_LOCK:
                callbacks = _CAPTION_PENDING.pop(key, [])
                if translated:
                    _CAPTION_FAILURES.pop(key, None)
                else:
                    _CAPTION_FAILURES[key] = time.monotonic()
                    _CAPTION_FAILURES.move_to_end(key)
                    while len(_CAPTION_FAILURES) > _CAPTION_FAILURE_MAX:
                        _CAPTION_FAILURES.popitem(last=False)
            q.task_done()
        if translated:
            for max_chars, on_ready in callbacks:
                try:
                    cap = _truncate_caption(translated, max_chars)
                    if cap:
                        on_ready(cap)
                except Exception:
                    pass
        callbacks, on_ready = [], None


def _ensure_caption_pool() -> queue.Queue:
    global _CAPTION_QUEUE
    with _CAPTION_POOL_LOCK:
        if _CAPTION_QUEUE is None:
            _CAPTION_QUEUE = queue.Queue(maxsize=_CAPTION_QUEUE_MAX)
        alive = [th for th in _CAPTION_WORKERS if th.is_alive()]
        _CAPTION_WORKERS[:] = alive
        while len(_CAPTION_WORKERS) < _CAPTION_MAX_WORKERS:
            idx = len(_CAPTION_WORKERS) + 1
            th = threading.Thread(
                target=_caption_worker,
                args=(_CAPTION_QUEUE,),
                name=f"wp-i18n-tr-{idx}",
                daemon=True,
            )
            th.start()
            _CAPTION_WORKERS.append(th)
        return _CAPTION_QUEUE


def resolve_item_caption_async(item: dict, on_ready, *, lang=None, max_chars: int = 96) -> bool:
    """当上游简介与界面语言不一致且未命中缓存时，在守护线程池异步翻译并回调 on_ready。"""
    if not callable(on_ready) or not isinstance(item, dict):
        return False
    tgt = _resolve_lang(lang)
    # 本地图库及私人文件名不发送第三方翻译服务。
    full = str(item.get("full") or "")
    if (str(item.get("sid") or "").startswith("l") or item.get("local_path")
            or item.get("_local_sid") or item.get("_offline") or item.get("_src") == "mine"
            or any(item.get(k) and not str(item[k]).startswith(("https://", "http://")) for k in ("thumb", "thumb_fb"))
            or (full and not full.startswith(("https://", "http://")))):
        return False
    raw = clean_item_desc(item)
    if not raw or not _needs_translation(raw, tgt):
        return False
    if _get_cached_caption(raw, tgt):
        return False

    key = (raw[:320], tgt)
    q = _ensure_caption_pool()
    with _CAPTION_POOL_LOCK:
        failed_at = _CAPTION_FAILURES.get(key)
        if failed_at is not None and time.monotonic() - failed_at < _CAPTION_FAILURE_TTL:
            return False
        if key in _CAPTION_PENDING:
            listeners = _CAPTION_PENDING[key]
            if len(listeners) >= _CAPTION_FOLLOWERS_MAX:
                listeners.pop(0)
            listeners.append((max_chars, on_ready))
            return True
        _CAPTION_PENDING[key] = [(max_chars, on_ready)]
        try:
            q.put_nowait(key)
            return True
        except queue.Full:
            try:
                stale = q.get_nowait()
                q.task_done()
                _CAPTION_PENDING.pop(stale, None)
            except queue.Empty:
                pass
            try:
                q.put_nowait(key)
                return True
            except queue.Full:
                _CAPTION_PENDING.pop(key, None)
                return False


def display_source_name(name):
    raw = str(name or "")
    return t({"Wikimedia Commons": "维基共享资源"}.get(raw, raw), {"本地": "Local", "本地图库": "Local archive", "维基共享资源": "Wikimedia Commons"}.get(raw, raw))


def display_source_status(text):
    raw = str(text or "")
    if not is_en():
        return raw
    for zh, en in (("未配置", "Not configured"), ("未启用", "Disabled"),
                   ("已停用", "Disabled"), ("未知源", "Unknown source"),
                   ("就绪", "Ready"), ("配额已用尽", "Quota exhausted"), ("限流", "Rate limit"),
                   ("冷却中", "Cooldown"), ("冷却", "Cooldown"),
                   ("张", " images"), ("剩余", "Remaining"), ("分钟", "min"),
                   ("秒", "s"), ("小时", "h"), ("本地", "Local")):
        raw = raw.replace(zh, en)
    return raw
