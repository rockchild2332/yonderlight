# -*- coding: utf-8 -*-
"""Unsplash API KEY 图源（sid 前缀 "n"，支持 2K+ 横图检索、随机池与下载计数回传）。"""
import json
import random
import threading
import time
import urllib.parse

from wp_net import log, http_get, RATE_LIMITS, _RATE_LOCK, net_epoch, ordinary_cooling, quota_exhausted
import wp_sources as _ws

US_FAIL_AT = 0.0
US_FAIL_EPOCH = 0
US_RATE_AT = 0.0
US_COOL = 300
_US_KEY_GEN = 0


def _us_cooling():
    return ordinary_cooling(US_FAIL_AT, US_FAIL_EPOCH, US_COOL)


def us_fail():
    global US_FAIL_AT, US_FAIL_EPOCH
    US_FAIL_AT = time.time()
    US_FAIL_EPOCH = net_epoch()


def us_reset():
    """换 KEY 时清零冷却、递增世代并清空旧配额快照。"""
    global US_FAIL_AT, US_FAIL_EPOCH, US_RATE_AT, _US_KEY_GEN
    _US_KEY_GEN += 1
    US_FAIL_AT = 0.0
    US_FAIL_EPOCH = 0
    US_RATE_AT = 0.0
    with _RATE_LOCK:
        RATE_LIMITS.pop("api.unsplash.com", None)


def _us_rate_cooling():
    return bool(US_RATE_AT) and (time.time() - US_RATE_AT) < 3600


def _us_headers():
    key = _ws._source_key("n")
    if not key:
        raise RuntimeError("Unsplash KEY 未配置")
    return {"Authorization": f"Client-ID {key}"}


def _us_get(url):
    """带 KEY 请求 Unsplash API，按状态码记 1h 限流或 5m 普通冷却。"""
    gen = _US_KEY_GEN
    try:
        return http_get(url, timeout=14, retries=1, headers=_us_headers())
    except Exception as e:
        if gen == _US_KEY_GEN:
            code = _ws._http_status_code(e)
            if code in (403, 429):
                global US_RATE_AT
                US_RATE_AT = time.time()
                log(f"unsplash rate limited ({code}), cooldown 1h")
            else:
                us_fail()
        raise


def _us_get_json(url):
    """请求并解析 Unsplash JSON，网络异常与畸形 JSON 均纳入冷却。"""
    gen = _US_KEY_GEN
    try:
        raw = http_get(url, timeout=14, retries=1, headers=_us_headers())
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception as e:
        if gen == _US_KEY_GEN:
            code = _ws._http_status_code(e)
            if code in (403, 429):
                global US_RATE_AT
                US_RATE_AT = time.time()
                log(f"unsplash rate limited ({code}), cooldown 1h")
            else:
                us_fail()
        raise


def unsplash_count_download(photo_id, download_location=None):
    """设为壁纸后异步上报下载计数端点（限流/冷却态跳过，ID 严格编码）。"""
    if (not _ws._source_key("n") or _us_rate_cooling() or _us_cooling()
            or quota_exhausted("api.unsplash.com")):
        return
    target = ""
    if isinstance(download_location, str) and download_location.strip():
        sp = urllib.parse.urlsplit(download_location.strip())
        if sp.scheme.lower() in ("http", "https") and (sp.hostname or "").lower() == "api.unsplash.com":
            target = download_location.strip()
    if not target:
        pid = urllib.parse.quote(str(photo_id or "").strip(), safe="")
        if not pid:
            return
        target = f"https://api.unsplash.com/photos/{pid}/download"

    def _run():
        try:
            http_get(target, timeout=6, retries=0, headers=_us_headers())
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def us_status():
    return _ws._key_source_status(
        "n", "api.unsplash.com", _us_rate_cooling(), _us_cooling())


def us_probe():
    """保存 KEY 后异步探测一次配额头。"""
    def _run():
        try:
            _us_get("https://api.unsplash.com/photos/random?count=1")
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def _us_to_item(p):
    """Unsplash photo JSON → item（剥离 #fragment 并保留 ixid，仅收 2K+ 横图）。"""
    if not isinstance(p, dict):
        return None
    pid = str(p.get("id") or "").strip()
    w, h = _ws._safe_int(p.get("width")), _ws._safe_int(p.get("height"))
    if not pid or w < 2560 or w < h:
        return None
    sid = "n" + pid
    if not _ws._is_valid_sid(sid):
        return None
    urls = p.get("urls")
    if not isinstance(urls, dict):
        return None
    raw = str(urls.get("raw") or "").strip()
    if not raw:
        return None
    sp = urllib.parse.urlsplit(raw)
    if (sp.scheme or "").lower() not in ("http", "https") or not sp.netloc:
        return None
    base = urllib.parse.urlunsplit((sp.scheme, sp.netloc, sp.path, "", ""))
    ixid = next((u for u in sp.query.split("&") if u.startswith("ixid=")), "")
    if ixid:
        base = f"{base}?{ixid}"
        sep = "&"
    else:
        sep = "?"
    user = p.get("user") if isinstance(p.get("user"), dict) else {}
    raw_desc = str(p.get("description") or p.get("alt_description") or "")
    desc = " ".join(raw_desc.split())[:180]
    from wp_caption_source import public_page
    return {
        "sid": sid,
        "author": str(user.get("name") or "Unsplash"),
        "source_page": public_page({"sid": sid}),
        "thumb": base + sep + "w=640&fm=jpg&fit=max",
        "full": base + sep + "w={w}&h={h}&q=82&fm=jpg&fit=crop",
        "label": str(p.get("alt_description") or p.get("description") or "Unsplash")[:28],
        "desc": desc,
        "w": w, "h": h,
    }


def unsplash_search(query="", n=12, page=1):
    if (not _ws._source_key("n") or _us_rate_cooling() or _us_cooling()
            or quota_exhausted("api.unsplash.com")):
        return []
    q = urllib.parse.quote((query or "").strip() or "landscape scenery")
    url = (f"https://api.unsplash.com/search/photos?query={q}"
           f"&per_page={min(max(n, 10), 30)}&orientation=landscape&page={max(1, page)}")
    d = _us_get_json(url)
    results = d.get("results") if isinstance(d, dict) else []
    if not isinstance(results, list):
        results = []
    out = []
    for p in results:
        x = _us_to_item(p)
        if x:
            out.append(x)
        if len(out) >= n:
            break
    return out


def unsplash_random_items(n=12, exclude=None):
    if (not _ws._source_key("n") or _us_rate_cooling() or _us_cooling()
            or quota_exhausted("api.unsplash.com")):
        return []
    exclude = set(exclude or [])
    url = "https://api.unsplash.com/photos/random?count=30&orientation=landscape"
    d = _us_get_json(url)
    photos = d if isinstance(d, list) else (d.get("results") if isinstance(d, dict) else [])
    if not isinstance(photos, list):
        photos = []
    cands = [x for x in (_us_to_item(p) for p in photos) if x]
    fresh = [x for x in cands if x["sid"] not in exclude]
    seen_pool = [x for x in cands if x["sid"] in exclude]
    random.shuffle(fresh)
    random.shuffle(seen_pool)
    return (fresh + seen_pool)[:n]


_ws._add_source(
    "n", "Unsplash", in_mix=True, in_theme=True, needs_key=True,
    search_fn=unsplash_search, random_fn=unsplash_random_items,
    status_fn=us_status, probe_fn=us_probe,
    key_verify=("https://api.unsplash.com/photos?per_page=1",
                "api.unsplash.com"),
    key_auth="client-id",
    key_hint="unsplash.com/developers 注册；demo 50 次/小时，可申请提额",
)
