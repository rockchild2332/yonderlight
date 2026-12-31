# -*- coding: utf-8 -*-
"""图源注册表、中英检索词典、常驻并行采集池、混池与本地缓存管理。"""
import io
import json
import os
import queue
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
    UA,
    WALL_DIR_DEFAULT,
    atomic_write,
)
from wp_net import log, http_get, net_epoch, ordinary_cooling
import wp_net as _wp_net

SOURCES = {}
LEGACY_PREFIXES = {"o": "Openverse", "c": "维基"}
SRC_NAMES = {}

# 三源共享状态与文件路径（集中托管以便测试 monkeypatch 穿透子模块）
CATALOG_FILE = os.path.join(DATA_DIR, "picsum_catalog.json")
_PICSUM_CAT_LOCK = threading.Lock()
_PICSUM_CAT_MEM = None
_PICSUM_CAT_NET_FAIL = False

BING_CATALOG_FILE = os.path.join(DATA_DIR, "bing_catalog.json")
BINGW_URL = "https://bingw.jasonzeng.dev"
_BING_CAT_MEM = None
BING_CAT_LOCK = threading.Lock()
_BING_BACKFILL_RUNNING = False

_SK_FAIL_AT = 0.0
_SK_FAIL_EPOCH = 0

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

from wp_translate import (
    _CN_EN,
    _EN_QUERY_CACHE,
    _theme_en_query,
    cn_translate_query,
    en_via_translate_api,
)
_GATHER_Q = queue.Queue()
_GATHER_POOL_LOCK = threading.Lock()
_GATHER_WORKERS = []
_GATHER_BUSY = 0
_GATHER_MAX_WORKERS = 8


def _sync_fav_prefixes():
    """以并集方式同步 wp_settings.FAV_PREFIXES，确保已注册与历史前缀永不丢失。"""
    try:
        import wp_settings
        wp_settings.FAV_PREFIXES = tuple(sorted(
            set(SOURCES.keys()) | set(LEGACY_PREFIXES)
            | set(getattr(wp_settings, "FAV_PREFIXES", ()))))
    except Exception:
        pass


def _add_source(prefix, name, *, in_mix=True, in_theme=False, local=False,
                needs_key=False, enabled=None, search_fn=None, random_fn=None,
                status_fn=None, probe_fn=None,
                key_hint=None, key_verify=None, key_auth="header"):
    """注册图源到 SOURCES 并同步收藏前缀白名单与 SRC_NAMES。"""
    if prefix in SOURCES:
        raise ValueError(f"duplicate source prefix: {prefix}")
    src = {
        "prefix": prefix, "name": name, "in_mix": in_mix,
        "in_theme": in_theme, "local": local, "needs_key": needs_key,
        "search_fn": search_fn, "random_fn": random_fn, "status_fn": status_fn,
        "probe_fn": probe_fn,
        "key_hint": key_hint, "key_verify": key_verify, "key_auth": key_auth,
    }
    src["enabled"] = enabled if enabled is not None else (
        (lambda: bool(_source_key(prefix))) if needs_key else (lambda: True))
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
    """普通搜索是否存在已启用且权重 > 0 的 KEY 搜索源。"""
    for s in enabled_sources():
        if (s.get("needs_key") and s.get("search_fn")
                and source_weight(s["prefix"], 24) > 0):
            return True
    return False


def theme_search_needs_english():
    """主题深搜是否存在英文下游（SkyPixel 或 KEY 搜索源）。"""
    if source_on("k") and source_weight("k", 36) > 0:
        return True
    return ordinary_search_needs_english()


def mix_browse_available():
    """判断「全部」浏览是否至少有一个可用图源。"""
    if source_on("p") and source_weight("p", 24) > 0:
        return True
    if source_on("b") and source_weight("b", 14) > 0:
        return True
    if source_on("k") and source_weight("k", 10) > 0 and not _sk_cooling():
        return True
    for s in enabled_sources():
        if (s.get("needs_key") and s.get("random_fn") and s.get("in_mix")
                and source_weight(s["prefix"], 18) > 0):
            return True
    return False


def search_sources_available():
    """判断普通搜索是否有可用图源。"""
    if source_on("b") and source_weight("b", 36) > 0:
        return True
    return ordinary_search_needs_english()


def source_search(prefix, query="", n=12, page=1):
    """按前缀分派搜索，异常记录日志并返回空列表。"""
    fn = SOURCES.get(prefix, {}).get("search_fn")
    if not fn:
        return []
    try:
        return drop_hidden_items(fn(query, n=n, page=page) or [])
    except Exception as e:
        log(f"source {prefix} search fail: {e}")
        return []


def source_random(prefix, n=12, exclude=None):
    """按前缀分派随机池，自动合并隐藏集合去重。"""
    fn = SOURCES.get(prefix, {}).get("random_fn")
    if not fn:
        return []
    try:
        extra = set(exclude or []) | hidden_sid_set()
        return drop_hidden_items(fn(n=n, exclude=extra) or [])
    except Exception as e:
        log(f"source {prefix} random fail: {e}")
        return []


def source_on(prefix):
    """查询用户源开关（默认开启，走设置快照缓存）。"""
    import wp_settings
    try:
        m = wp_settings.read_settings_snapshot().get("source_on") or {}
        return bool(m.get(prefix, True))
    except Exception:
        return True


def source_weight(prefix, default=0):
    """查询源在自动池中的配额权重（范围 0~60）。"""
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


def _http_status_code(exc):
    """从网络异常提取 HTTP 状态码。"""
    return getattr(getattr(exc, "code", None), "code", None) or getattr(exc, "code", None)


def _key_source_status(prefix, host, rate_cooling, ordinary_cooling_flag):
    """KEY 源共用的状态文案判定。"""
    if not _source_key(prefix):
        return "未配置"
    if rate_cooling:
        return "限流(1h)"
    if _wp_net.quota_exhausted(host):
        return "限流"
    if ordinary_cooling_flag:
        return "冷却中"
    with _wp_net._RATE_LOCK:
        raw = _wp_net.RATE_LIMITS.get(host)
        snap = dict(raw) if isinstance(raw, dict) else {}
    if snap and (not _wp_net.quota_snapshot_valid(host)
                 or _safe_int(snap.get("remaining")) <= 0):
        return "就绪"
    return "就绪" + quota_suffix(host)


def _source_key(prefix):
    """读取指定图源的 API KEY。"""
    import wp_settings
    try:
        cfg = (wp_settings.read_settings_snapshot().get("sources") or {}).get(prefix) or {}
        return str(cfg.get("key") or "").strip()
    except Exception:
        return ""


def _format_quota_snap(d):
    if not isinstance(d, dict) or not d:
        return ""
    lim, rem = d.get("limit", 0), d.get("remaining", 0)
    if not lim:
        return " 配额已用尽"
    return f" {rem}/{lim}"


def verify_key(prefix, key):
    """同步检测 API KEY 有效性，隔离配额捕获、不写入冷却状态且不污染全局 RATE_LIMITS。"""
    import wp_net
    from wp_i18n import t
    key = (key or "").strip()
    if not key:
        return False, t("还没填 KEY", "Enter an API key")
    src = SOURCES.get(prefix) or {}
    spec = src.get("key_verify")
    if not spec:
        return False, t("该源不支持连接测试", "This source does not support connection testing")
    url, host = spec
    auth = (src.get("key_auth") or "header").lower()
    quote_plus = getattr(urllib.parse, "quote_plus", lambda s: s)
    full = (f"{url}&query=" if "?" in url else f"{url}?query=") + quote_plus("nature")
    hdrs = {"Authorization": key, "Accept": "application/json", "User-Agent": UA}
    if auth == "client-id":
        hdrs["Authorization"] = f"Client-ID {key}"
    elif auth == "query":
        hdrs.pop("Authorization", None)
        full = url + "&client_id=" + quote_plus(key)
    try:
        with wp_net.capture_rate_isolated() as probe_rate:
            wp_net.http_get(full, timeout=14, retries=0, headers=hdrs)
        q = _format_quota_snap(probe_rate.get(host))
        q = t(q, "exhausted") if "配额已用尽" in q else q
        return True, (t("连接成功", "Connected") + (t(f" · 配额 {q.strip()}", f" · Quota {q.strip()}") if q else ""))
    except Exception as e:
        msg = re.sub(r"client_id=[^&\s]+", "client_id=***", str(e))
        low = msg.lower()
        code = _http_status_code(e)
        if code in (401, 403):
            if code == 403 and "pexels" in host:
                return False, t("Pexels 配额已用尽（403 限流，按小时恢复），稍后再试", "Pexels quota exhausted (403). Try again later.")
            if code == 403:
                if "unsplash" in host:
                    return False, t("Unsplash 配额已用尽（403 限流，按小时恢复），稍后再试", "Unsplash quota exhausted (403). Try again later.")
                return False, t("无权访问该源（403）", "Access denied (403)")
            return False, t("KEY 无效或已过期（401）", "Invalid or expired API key (401)")
        if code == 429:
            return False, t("配额已用尽（429），等下再试", "Quota exhausted (429). Try again later.")
        if any(k in low for k in ("timeout", "timed out", "ssl", "eof",
                                  "getaddrinfo", "10060", "tunnel", "refused",
                                  "connection", "unreachable", "10061")):
            return False, t(f"连不上 {host}，检查网络/代理设置", f"Cannot reach {host}. Check network or proxy settings.")
        return False, t("连接失败，请检查密钥、网络或稍后重试", "Connection failed. Check the key or network and try again.")


def quota_suffix(host):
    """格式化 API 配额后缀，limit=0 时标明配额已用尽。"""
    with _wp_net._RATE_LOCK:
        raw = _wp_net.RATE_LIMITS.get(host)
        d = dict(raw) if isinstance(raw, dict) else None
    return _format_quota_snap(d)


def source_status(prefix):
    """返回图源状态文案。"""
    s = SOURCES.get(prefix)
    if not s:
        return "未知源"
    if s.get("status_fn"):
        try:
            return s["status_fn"]()
        except Exception:
            pass
    if s.get("needs_key") and not _source_key(prefix):
        return "未配置"
    if not s["enabled"]():
        return "未启用"
    return "就绪"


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
    out = [dict(it) for it in items if it.get("sid") not in exclude]
    random.shuffle(out)
    return out[:n]


def src_name_of(item):
    """按 sid 首字符返回图源展示名。"""
    return SRC_NAMES.get(str(item.get("sid", ""))[:1], "")


def _gather(tasks, soft_timeout=None):
    """常驻 daemon 工作池并行采集多源，Event 即刻唤醒，单源异常/超时互不连累。"""
    global _GATHER_BUSY
    out = {}
    if not tasks:
        return out
    total = len(tasks)
    results = [None] * total
    state_lock = threading.Lock()
    done_ev = threading.Event()
    cancelled = set()
    state = {"rem": total}

    def _worker():
        global _GATHER_BUSY
        task_q = _GATHER_Q
        while True:
            idx, fn, res_arr, s_lock, cancelled, s_dict, ev = task_q.get()
            with s_lock:
                if idx in cancelled:
                    task_q.task_done()
                    continue
            with _GATHER_POOL_LOCK:
                _GATHER_BUSY += 1
            try:
                try:
                    items = fn()
                    val = (True, items if items is not None else [])
                except BaseException as be:
                    val = (False, be)
                with s_lock:
                    res_arr[idx] = val
                    s_dict["rem"] -= 1
                    if s_dict["rem"] <= 0:
                        ev.set()
            finally:
                with _GATHER_POOL_LOCK:
                    _GATHER_BUSY = max(0, _GATHER_BUSY - 1)
                task_q.task_done()

    with _GATHER_POOL_LOCK:
        _GATHER_WORKERS[:] = [t for t in _GATHER_WORKERS if t.is_alive()]
        need = min(_GATHER_MAX_WORKERS, _GATHER_BUSY + total)
        while len(_GATHER_WORKERS) < need:
            t = threading.Thread(target=_worker, name=f"wp-gather-w{len(_GATHER_WORKERS)}",
                                 daemon=True)
            t.start()
            _GATHER_WORKERS.append(t)

    for idx, (_label, fn) in enumerate(tasks):
        _GATHER_Q.put((idx, fn, results, state_lock, cancelled, state, done_ev))

    if not done_ev.wait(timeout=soft_timeout):
        with state_lock:
            cancelled.update(range(total))

    for idx, (label, _fn) in enumerate(tasks):
        with state_lock:
            r = results[idx]
        if r is None:
            out[label] = []
            log(f"gather {label} 超时({soft_timeout}s)丢弃")
        elif r[0] is False:
            if isinstance(r[1], Exception):
                log(f"gather {label} fail: {r[1]}")
                out[label] = []
            else:
                raise r[1]
        else:
            out[label] = r[1] or []
    return out


def theme_search_items(q, page=1, include_slow=True):
    """主题深搜：Bing 本地归档 + KEY 源，include_slow=True 时并行纳入 SkyPixel。"""
    en_q = _theme_en_query(q) if theme_search_needs_english() else (q or "").strip()
    per_src = 36
    n_b = source_weight("b", per_src) if source_on("b") else 0
    bing_all = bing_search_items(q) if n_b > 0 else []
    b_hits = bing_all[(page - 1) * n_b: page * n_b] if n_b > 0 else []
    items = list(b_hits)

    tasks = []
    n_k = source_weight("k", per_src) if source_on("k") else 0
    if include_slow and n_k > 0 and not _sk_cooling():
        def _sk_task():
            try:
                return skypixel_search(en_q, n=n_k, page=page)
            except Exception:
                skypixel_fail()
                raise
        tasks.append(("k", _sk_task))
    key_specs = []
    for s in enabled_sources():
        if not (s.get("needs_key") and s.get("search_fn")):
            continue
        w = source_weight(s["prefix"], per_src)
        if w > 0:
            key_specs.append((s["prefix"], s["name"], w))
    for pfx, _nm, _w in key_specs:
        tasks.append((pfx, lambda pfx=pfx, _w=_w: source_search(pfx, en_q, n=_w, page=page)))

    got = _gather(tasks, soft_timeout=25.0 if include_slow else 8.0)
    sk_hits = got.get("k", [])
    n_sk = len(sk_hits)
    items += sk_hits
    key_note = []
    for pfx, nm, _w in key_specs:
        hits = got.get(pfx, [])
        items += hits
        if hits:
            key_note.append(f"{nm} {len(hits)}")

    seen, uniq = set(), []
    for it in items:
        if it["sid"] in seen:
            continue
        seen.add(it["sid"])
        uniq.append(it)
    src_note = "+".join(filter(None, [
        f"Bing {len(b_hits)}" if b_hits else "",
        f"天镜 {n_sk}" if n_sk else "",
        " ".join(key_note),
    ])) or "空"
    return drop_hidden_items(uniq), src_note


def theme_slow_search(en_q, page=1):
    """主题首屏后的慢源增量补全（SkyPixel）。"""
    n_k = source_weight("k", 36) if source_on("k") else 0
    if n_k <= 0 or _sk_cooling():
        return [], "空"
    try:
        sk_hits = drop_hidden_items(skypixel_search(en_q, n=n_k, page=page) or [])
    except Exception as ex:
        skypixel_fail()
        log(f"theme slow search fail: {ex}")
        return [], "空"
    return list(sk_hits), (f"天镜 {len(sk_hits)}" if sk_hits else "空")


def mixed_pool(exclude=None, n_picsum=None, n_bing=None, n_key=None):
    """多源融合池：Picsum + Bing 归档 + 已启用 KEY 源随机池，未看优先且保留子源回绕兜底。"""
    exclude = set(exclude or [])
    n_picsum = 24 if n_picsum is None else n_picsum
    n_bing = 14 if n_bing is None else n_bing
    n_key = 18 if n_key is None else n_key
    n_picsum = source_weight("p", n_picsum) if source_on("p") else 0
    n_bing = source_weight("b", n_bing) if source_on("b") else 0
    pool = []
    if n_picsum > 0:
        try:
            pool += list(picsum_discover(n_picsum, exclude=exclude) or [])
        except Exception as ex:
            log(f"mixed picsum fail {ex}")
    if n_bing > 0:
        try:
            pool += list(bing_random_items(n_bing, exclude=exclude) or [])[:n_bing]
        except Exception as ex:
            log(f"mixed bing fail {ex}")
    key_srcs = [
        s for s in enabled_sources()
        if s.get("needs_key") and s.get("random_fn")
        and s.get("in_mix") and source_weight(s["prefix"], n_key) > 0
    ]
    if key_srcs:
        def _key_one(s):
            try:
                return source_random(s["prefix"], source_weight(s["prefix"], n_key),
                                     exclude=exclude)
            except Exception as ex:
                log(f"mixed {s['prefix']} fail {ex}")
                return []
        assert len({s["prefix"] for s in key_srcs}) == len(key_srcs), "mixed_pool 重复 label"
        res = _gather([(s["prefix"], (lambda st=s: _key_one(st))) for s in key_srcs])
        for k_hits in res.values():
            pool += list(k_hits or [])
    seen_sid, cleaned = set(), []
    for x in drop_hidden_items(pool):
        sid = (x or {}).get("sid")
        if not sid or sid in seen_sid:
            continue
        seen_sid.add(sid)
        cleaned.append(x)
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


def full_url(item, w, h):
    f = item.get("full") if isinstance(item, dict) else ""
    if not f:
        sid = str((item or {}).get("sid") or "")
        if sid.startswith("p") and len(sid) > 1:
            return picsum_full_url(sid, w, h)
        return ""
    s = str(f)
    if not s.startswith(("http://", "https://")):
        return s
    if "{w}" in s or "{h}" in s:
        return s.replace("{w}", str(int(w))).replace("{h}", str(int(h)))
    return s


def thumb_url(item):
    t = item.get("thumb")
    if t:
        return t
    pfx = str(item.get("sid", ""))[:1]
    if pfx == "l":
        return item.get("full", "")
    if pfx in ("b", "o", "c", "k", "x", "n"):
        return item.get("wall") or item.get("full") or ""
    return picsum_thumb_url(item["sid"])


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
    """按 sid 前缀返回可打开的来源页 URL 或本地路径。"""
    sid = str(item.get("sid", ""))
    try:
        from wp_preview_cache import classify_image_request, local_image_path
        url = full_url(item, 1920, 1200)
        kind = classify_image_request(item, url)
        if kind == "local":
            return local_image_path(item, url)
        if kind == "missing_local":
            return ""
        if sid.startswith(("p", "x", "n")):
            from wp_caption_source import original_page
            return original_page(item)
        if sid.startswith("c"):
            return f"https://commons.wikimedia.org/wiki/File:{sid[1:]}"
        if sid.startswith("l"):
            return item.get("full", "")
    except Exception:
        pass
    return ""


def open_source_page(url_or_path):
    """打开来源页：http(s) 走默认浏览器，本地路径走系统文件管理器。"""
    import subprocess
    import webbrowser
    try:
        if url_or_path.startswith("http://") or url_or_path.startswith("https://"):
            webbrowser.open(url_or_path)
            return True
        if os.path.exists(url_or_path):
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


# 重导出三源模块实现（保持对外接口与测试 monkeypatch 兼容）
from wp_source_picsum import (  # noqa: E402
    _picsum_item_from_api,
    _read_picsum_catalog_disk,
    picsum_catalog,
    picsum_discover,
    picsum_full_url,
    picsum_search,
    picsum_thumb_url,
)
from wp_source_bing import (  # noqa: E402
    _BING_UHD,
    _TOPIC_STRONG,
    _bing_entry_from_api,
    _bing_entry_from_bingw,
    _safe_sid_component,
    _split_bing_copyright,
    bing_api_window,
    bing_archive_update,
    bing_batch,
    bing_entry_to_item,
    bing_fetch,
    bing_load_catalog,
    bing_merge_api_items,
    bing_random_items,
    bing_save_catalog,
    bing_search_items,
)
from wp_source_skypixel import (  # noqa: E402
    _SK_RANDOM_TAGS,
    _SK_TAGS,
    _sk_cooling,
    _sk_to_tag,
    skypixel_fail,
    skypixel_random_items,
    skypixel_search,
)


def _picsum_search_fn(query, n=12, page=1):
    return picsum_search(1)[0]


def _sk_status():
    return "冷却中" if _sk_cooling() else "就绪"


_add_source("p", "Picsum", in_mix=True, in_theme=True, local=True,
            search_fn=_picsum_search_fn, random_fn=picsum_discover)
_add_source("b", "Bing", in_mix=True, in_theme=True, local=True,
            search_fn=bing_search_items, random_fn=bing_random_items)
_add_source("l", "本地", in_mix=False, in_theme=False, local=True)
_add_source("k", "SkyPixel", in_mix=False, in_theme=True,
            search_fn=skypixel_search, random_fn=skypixel_random_items,
            status_fn=_sk_status)


def _derive_src_names():
    """汇总已注册与历史前缀的展示名，并同步收藏白名单。"""
    SRC_NAMES.clear()
    SRC_NAMES.update({s["prefix"]: s["name"] for s in SOURCES.values()})
    SRC_NAMES.update(LEGACY_PREFIXES)
    _sync_fav_prefixes()


_derive_src_names()
