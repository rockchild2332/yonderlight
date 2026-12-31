# -*- coding: utf-8 -*-
"""Public source registry, licensed Commons discovery, and local cache management."""
import io
import os
import random
import re
import threading
import time
import urllib.parse
from PIL import Image, ImageOps

from wp_const import (
    ATOMIC_TMP_RE,
    DATA_DIR,
    IS_MAC,
    THUMB_CACHE,
    WALL_DIR_DEFAULT,
    atomic_write,
)
from wp_net import log

SOURCES = {}
PUBLIC_SOURCE_PREFIXES = frozenset(("w", "l"))
SRC_NAMES = {}

THUMB_SRC_W, THUMB_SRC_H = 640, 360
THUMB_CACHE_MAX = 800
THUMB_CACHE_BYTES = 256 * 1024 * 1024
AUTO_WALL_MAX = 40
_GC_PENDING = 0
_GC_EVERY = 50
_GC_LOCK = threading.Lock()
PREVIEW_CACHE = os.path.join(DATA_DIR, "preview")
PREVIEW_CACHE_MAX = 30
PREVIEW_CACHE_BYTES = 256 * 1024 * 1024



def _sync_fav_prefixes():
    """Only Commons and local identities may be persisted by the public edition."""
    try:
        import wp_settings
        wp_settings.FAV_PREFIXES = ("w", "l")
    except Exception:
        pass


def _add_source(prefix, name, *, in_mix=True, in_theme=False, local=False,
                needs_key=False, enabled=None, search_fn=None, random_fn=None,
                status_fn=None, probe_fn=None,
                key_hint=None, key_verify=None, key_auth="header"):
    """注册图源到 SOURCES 并同步收藏前缀白名单与 SRC_NAMES。"""
    if prefix not in PUBLIC_SOURCE_PREFIXES or needs_key:
        return None
    if prefix in SOURCES:
        raise ValueError(f"duplicate source prefix: {prefix}")
    src = {
        "prefix": prefix, "name": name, "in_mix": in_mix,
        "in_theme": in_theme, "local": local, "needs_key": needs_key,
        "search_fn": search_fn, "random_fn": random_fn, "status_fn": status_fn,
        "probe_fn": probe_fn,
        "key_hint": key_hint, "key_verify": key_verify, "key_auth": key_auth,
    }
    src["enabled"] = enabled if enabled is not None else (lambda: True)
    SOURCES[prefix] = src
    _sync_fav_prefixes()
    SRC_NAMES[prefix] = name
    return src


def hidden_sid_set():
    """读取用户隐藏的 sid 集合。"""
    import wp_settings
    try:
        raw = wp_settings.read_settings_snapshot().get("hidden_sids") or []
        if isinstance(raw, (list, tuple, set)):
            return {str(x) for x in raw if x}
    except Exception:
        pass
    return set()


def drop_hidden_items(items):
    """过滤结果列表中的隐藏 sid，保持原顺序。"""
    hid = hidden_sid_set()
    seq = list(items or [])
    if not hid:
        return seq
    return [it for it in seq if str((it or {}).get("sid") or "") not in hid]


def query_has_cjk(q):
    """判断查询串是否包含中文字符。"""
    return bool(re.search(r"[\u4e00-\u9fff]", q or ""))


def english_word_hit(text, word):
    """英文词边界匹配（忽略大小写）。"""
    w = (word or "").strip().lower()
    if not w:
        return False
    return re.search(r"\b" + re.escape(w) + r"\b", (text or "").lower()) is not None


def ordinary_search_needs_english():
    return False


def theme_search_needs_english():
    return False


def mix_browse_available():
    """The discovery mixed pool uses the only approved online provider."""
    return source_on("w") and source_weight("w", 36) > 0


def search_sources_available():
    return mix_browse_available()


def source_search(prefix, query="", n=12, page=1):
    """Public edition: fail closed for every legacy provider."""
    if prefix != "w" or not source_on(prefix):
        return []
    fn = SOURCES.get(prefix, {}).get("search_fn")
    if not fn:
        return []
    try:
        return drop_hidden_items(_commons_items(fn(query, n=n, page=page)))
    except Exception as e:
        log(f"source {prefix} search fail: {e}")
        return []


def source_random(prefix, n=12, exclude=None):
    if prefix != "w" or not source_on(prefix):
        return []
    fn = SOURCES.get(prefix, {}).get("random_fn")
    if not fn:
        return []
    try:
        return drop_hidden_items(_commons_items(fn(n=n, exclude=set(exclude or []) | hidden_sid_set())))
    except Exception as e:
        log(f"source {prefix} random fail: {e}")
        return []


def source_on(prefix):
    """查询用户源开关（默认开启，走设置快照缓存）。"""
    if prefix not in PUBLIC_SOURCE_PREFIXES:
        return False
    import wp_settings
    try:
        m = wp_settings.read_settings_snapshot().get("source_on") or {}
        return bool(m.get(prefix, True))
    except Exception:
        return True


def source_weight(prefix, default=0):
    """查询源在自动池中的配额权重（范围 0~60）。"""
    if prefix not in PUBLIC_SOURCE_PREFIXES:
        return 0
    import wp_settings
    try:
        m = wp_settings.read_settings_snapshot().get("source_weights") or {}
        v = m.get(prefix, None)
        if v is None:
            return default
        return max(0, min(60, int(v)))
    except Exception:
        return default


def enabled_sources():
    """返回当前启用且用户开关打开的图源列表。"""
    return [s for s in SOURCES.values() if s["enabled"]() and source_on(s["prefix"])]


def _safe_int(val, default=0):
    """安全转为整数，非法输入返回 default。"""
    try:
        return int(val or 0)
    except (TypeError, ValueError):
        return default


def _is_valid_sid(sid):
    """校验 sid 是否符合持久化与缓存路径契约。"""
    import wp_settings
    try:
        return wp_settings.is_valid_fav_sid(sid)
    except Exception:
        return False


def verify_key(prefix, key):
    from wp_i18n import t
    return False, t("公开版无需 API Key", "The public edition does not use API keys")


def source_status(prefix):
    from wp_i18n import t
    if prefix not in PUBLIC_SOURCE_PREFIXES:
        return t("不可用", "Unavailable")
    if not source_on(prefix):
        return t("未启用", "Disabled")
    s = SOURCES.get(prefix) or {}
    try:
        state = s["status_fn"]() if s.get("status_fn") else "就绪"
    except Exception:
        return t("不可用", "Unavailable")
    if state == "冷却中":
        return t("冷却中", "Cooling down")
    if state == "就绪":
        return t("就绪", "Ready")
    return state


def local_scan(dir_path, exclude=None, n=48):
    """本地图库源：委托 wp_library.scan_library 走增量索引。"""
    exclude = set(exclude or [])
    if not dir_path or not os.path.isdir(dir_path):
        return []
    try:
        import wp_library
        items = wp_library.scan_library(dir_path)
    except Exception as e:
        log(f"local scan fail: {e}")
        return []
    out = [dict(it) for it in items if public_item_allowed(it) and it.get("sid") not in exclude]
    random.shuffle(out)
    return out[:n]


def src_name_of(item):
    """按 sid 首字符返回图源展示名。"""
    return SRC_NAMES.get(str(item.get("sid", ""))[:1], "")


def theme_search_items(q, page=1, include_slow=True):
    from wp_i18n import t
    n = source_weight("w", 36) if source_on("w") else 0
    items = source_search("w", (q or "").strip(), n=n, page=page) if n else []
    seen = set()
    unique = [it for it in items if it["sid"] not in seen and not seen.add(it["sid"])]
    return unique, f"Wikimedia Commons {len(unique)}" if unique else t("空", "Empty")


def theme_slow_search(en_q, page=1):
    from wp_i18n import t
    return [], t("空", "Empty")


def mixed_pool(exclude=None):
    """Compatibly named pool, containing only licensed Commons images."""
    exclude = set(exclude or [])
    n = source_weight("w", 36) if source_on("w") else 0
    pool = source_random("w", n, exclude=exclude) if n else []
    seen = set()
    cleaned = [it for it in pool if it["sid"] not in seen and not seen.add(it["sid"])]
    fresh = [x for x in cleaned if x["sid"] not in exclude]
    fallback = [x for x in cleaned if x["sid"] in exclude]
    random.shuffle(fresh)
    random.shuffle(fallback)
    return cache_first(fresh) + cache_first(fallback)


def cache_first(items):
    """稳定排序：本地缩略图已缓存的条目优先，非法 sid 视为无缓存。"""
    def _has_cache(it):
        try:
            return os.path.exists(thumb_path(it["sid"]))
        except Exception:
            return False
    return sorted(items, key=lambda it: not _has_cache(it))


def _local_locator(value):
    if not isinstance(value, str) or not value or value.startswith(("//", "\\\\")):
        return ""
    # Do not mistake file: or other non-HTTP schemes for local paths.
    try:
        return value if os.path.isabs(value) and (not urllib.parse.urlsplit(value).scheme or (os.name == "nt" and re.match(r"^[A-Za-z]:[\\/]", value))) else ""
    except ValueError:
        return ""


def _official_source_page(value):
    from wp_source_commons import _url_parts
    checked = _url_parts(value, "commons.wikimedia.org")
    if checked:
        _, parts = checked
        if len(parts) == 3 and parts[:2] == ["", "wiki"] and parts[2].startswith("File:"):
            return value
    return ""


def _commons_authorized(item):
    from wp_provenance import verified_provenance
    return bool(verified_provenance(item))


def _commons_items(items):
    from wp_source_commons import _upload_identity
    return [it for it in (items or []) if isinstance(it, dict)
            and re.fullmatch(r"w[1-9][0-9]{0,12}", str(it.get("sid") or ""))
            and _commons_authorized(it)
            and _upload_identity(full_url(it, 0, 0))
            and _upload_identity(thumb_url(it), thumb=True)]


def public_item_allowed(item):
    if not isinstance(item, dict) or not _is_valid_sid(item.get("sid")):
        return False
    sid = str(item.get("sid"))
    if sid.startswith("l"):
        return bool(_local_locator(item.get("full")))
    return sid.startswith("w") and _commons_authorized(item) and bool(full_url(item, 0, 0))


def full_url(item, w, h):
    if not isinstance(item, dict) or not _is_valid_sid(item.get("sid")):
        return ""
    sid, full = str(item.get("sid")), item.get("full") or ""
    if sid.startswith("l"):
        return _local_locator(full)
    if not sid.startswith("w") or not _commons_authorized(item):
        return ""
    from wp_provenance import verified_asset
    from wp_source_commons import _upload_identity
    if _upload_identity(full) and verified_asset(item, full):
        return full
    return _local_locator(full)


def thumb_url(item):
    if not isinstance(item, dict) or not _is_valid_sid(item.get("sid")):
        return ""
    sid = str(item.get("sid"))
    if sid.startswith("l"):
        return _local_locator(item.get("thumb")) or _local_locator(item.get("full"))
    if not sid.startswith("w") or not _commons_authorized(item):
        return ""
    from wp_provenance import verified_asset
    from wp_source_commons import _upload_identity
    thumb, full = item.get("thumb") or "", item.get("full") or ""
    if _upload_identity(thumb, thumb=True) and verified_asset(item, thumb):
        full_identity = _upload_identity(full)
        if full_identity and full_identity == _upload_identity(thumb, thumb=True):
            return thumb
    return _local_locator(thumb) or _local_locator(full)


def res_tag_of(item):
    """按长边返回真实分辨率角标（8K/4K/2K/FHD），非法或不足返回空串。"""
    long_ = max(_safe_int(item.get("w")), _safe_int(item.get("h")))
    if long_ >= 7680:
        return "8K"
    if long_ >= 3840:
        return "4K"
    if long_ >= 2560:
        return "2K"
    if long_ >= 1920:
        return "FHD"
    return ""


def source_page_url(item):
    """Only a licensed Commons File page or an explicitly local path."""
    sid = str((item or {}).get("sid", ""))
    if sid.startswith(("w", "l")):
        from wp_provenance import verified_provenance
        prov = verified_provenance(item)
        if prov:
            return _official_source_page(prov.get("source_page"))
    if sid.startswith("l"):
        return _local_locator(item.get("full"))
    return ""


def open_source_page(url_or_path):
    """打开来源页：http(s) 走默认浏览器，本地路径走系统文件管理器。"""
    import subprocess
    import webbrowser
    try:
        if _official_source_page(url_or_path):
            webbrowser.open(url_or_path)
            return True
        if _local_locator(url_or_path) and os.path.exists(url_or_path):
            if IS_MAC:
                subprocess.Popen(["open", url_or_path])
            else:
                os.startfile(url_or_path)
            return True
        return False
    except Exception:
        return False


def _gc_atomic_tmps(dir_path, names):
    """清理目录内超期的 atomic_write 临时文件，跳过本进程 120s 内的在途文件。"""
    my_pid = os.getpid()
    now = time.time()
    for f in names:
        m = ATOMIC_TMP_RE.search(f)
        if not m:
            continue
        p = os.path.join(dir_path, f)
        try:
            parts = m.group(0).rsplit(".", 2)
            pid = int(parts[1]) if len(parts) == 3 else -1
        except (ValueError, IndexError):
            pid = -1
        if pid == my_pid:
            try:
                if (now - os.stat(p).st_mtime) < 120:
                    continue
            except OSError:
                continue
        try:
            os.remove(p)
        except OSError:
            pass


def thumb_path(sid):
    """校验 sid 并返回缩略图缓存路径，防止路径穿越。"""
    import re as _re
    s = str(sid)
    if not _re.match(r"^[a-z][A-Za-z0-9_.\-]{0,63}\Z", s) or ".." in s:
        raise ValueError(f"非法 sid（拒绝落盘）: {sid!r}")
    p = os.path.join(THUMB_CACHE, s + "@640-v222.jpg")
    if os.path.commonpath([os.path.abspath(THUMB_CACHE),
                           os.path.abspath(p)]) != os.path.abspath(THUMB_CACHE):
        raise ValueError(f"sid 越界（拒绝落盘）: {sid!r}")
    return p


def load_cached_thumb(sid):
    p = thumb_path(sid)
    try:
        if os.path.exists(p) and 0 < os.path.getsize(p) <= 2 * 1024 * 1024:
            with open(p, "rb") as f:
                data = f.read(2 * 1024 * 1024 + 1)
                return data if len(data) <= 2 * 1024 * 1024 else None
    except OSError:
        return None
    return None


def make_local_thumb(path, sid):
    """本地生成缩略 JPEG。sid=None 时仅返回内存字节，不污染远端共享缓存。"""
    try:
        from wp_interactive_image import check_preview_pixels
        from wp_preview_cache import read_active
        with Image.open(io.BytesIO(read_active(path, None))) as im:
            check_preview_pixels(im)
            im.draft("RGB", (THUMB_SRC_W, THUMB_SRC_H * 2))
            fixed = ImageOps.exif_transpose(im)
            fixed.thumbnail((THUMB_SRC_W, THUMB_SRC_H * 2))
            img = fixed if fixed.mode in ("RGB", "L") else fixed.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=82)
            raw = buf.getvalue()
        if sid is not None:
            dst = thumb_path(sid)
            with atomic_write(dst) as f:
                f.write(raw)
        return raw
    except Exception as e:
        log(f"local thumb fail {path}: {e}")
        return None


def _gc_thumb_cache():
    global _GC_PENDING
    if not _GC_LOCK.acquire(blocking=False):
        return
    try:
        _GC_PENDING += 1
        if _GC_PENDING < _GC_EVERY:
            return
        _GC_PENDING = 0
        from wp_preview_cache import gc_preview_files
        import re
        def named(name):
            m = re.fullmatch(r"([a-z][A-Za-z0-9_.-]{0,63})@640(?:-v222)?\.jpg", name, re.ASCII)
            return bool(m and ".." not in m[1])
        gc_preview_files(THUMB_CACHE, THUMB_CACHE_MAX, THUMB_CACHE_BYTES, accepted=named)
    except Exception:
        pass
    finally:
        _GC_LOCK.release()


def preview_cache_path(sid):
    """校验 sid 并返回 1920px 高清预览缓存路径。"""
    thumb_path(sid)
    os.makedirs(PREVIEW_CACHE, exist_ok=True)
    p = os.path.join(PREVIEW_CACHE, str(sid) + "@1920.jpg")
    if os.path.commonpath([os.path.abspath(PREVIEW_CACHE),
                           os.path.abspath(p)]) != os.path.abspath(PREVIEW_CACHE):
        raise ValueError(f"sid 越界（拒绝落盘）: {sid!r}")
    return p


def _gc_preview_cache():
    if not _GC_LOCK.acquire(blocking=False):
        return
    try:
        from wp_preview_cache import gc_preview_files
        gc_preview_files(PREVIEW_CACHE, PREVIEW_CACHE_MAX, PREVIEW_CACHE_BYTES)
    except Exception:
        pass
    finally:
        _GC_LOCK.release()


def _gc_auto_walls(wall_dir=None):
    """清理成品壁纸目录（auto_/pick_ 超限按 mtime 淘汰并回收残留 tmp）。"""
    if not _GC_LOCK.acquire(blocking=False):
        return
    try:
        d = wall_dir or WALL_DIR_DEFAULT
        names = os.listdir(d)
        files = [os.path.join(d, f) for f in names
                 if (f.startswith("auto_") or f.startswith("pick_"))
                 and f.endswith(".jpg")]
        _gc_files(files, AUTO_WALL_MAX)
        _gc_atomic_tmps(d, names)
    except Exception:
        pass
    finally:
        _GC_LOCK.release()


def _gc_files(files, keep):
    """按 mtime 删除超额最旧文件。"""
    if len(files) <= keep:
        return

    def _mtime(p):
        try:
            return os.path.getmtime(p)
        except OSError:
            return 0

    files.sort(key=_mtime)
    for p in files[: len(files) - keep]:
        try:
            os.remove(p)
        except OSError:
            pass


from wp_source_commons import commons_search, commons_random, commons_status  # noqa: E402

_add_source("w", "Wikimedia Commons", in_mix=True, in_theme=True,
            search_fn=commons_search, random_fn=commons_random, status_fn=commons_status)
_add_source("l", "本地", in_mix=False, in_theme=False, local=True)


def _derive_src_names():
    """Collect names for the two approved registered sources only."""
    SRC_NAMES.clear()
    SRC_NAMES.update({s["prefix"]: s["name"] for s in SOURCES.values()})
    _sync_fav_prefixes()


_derive_src_names()
