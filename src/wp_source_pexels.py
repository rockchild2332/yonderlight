# -*- coding: utf-8 -*-
"""Pexels API KEY 图源（sid 前缀 "x"，支持 2K+ 横图检索与精选随机池）。"""
import json
import random
import threading
import time
import urllib.parse

from wp_net import log, http_get, RATE_LIMITS, _RATE_LOCK, net_epoch, ordinary_cooling, quota_exhausted
import wp_sources as _ws

PX_FAIL_AT = 0.0
PX_FAIL_EPOCH = 0
PX_RATE_AT = 0.0
PX_COOL = 300
_PX_KEY_GEN = 0


def _px_cooling():
    return ordinary_cooling(PX_FAIL_AT, PX_FAIL_EPOCH, PX_COOL)


def px_fail():
    global PX_FAIL_AT, PX_FAIL_EPOCH
    PX_FAIL_AT = time.time()
    PX_FAIL_EPOCH = net_epoch()


def px_reset():
    """换 KEY 时清零冷却、递增世代并清空旧配额快照。"""
    global PX_FAIL_AT, PX_FAIL_EPOCH, PX_RATE_AT, _PX_KEY_GEN
    _PX_KEY_GEN += 1
    PX_FAIL_AT = 0.0
    PX_FAIL_EPOCH = 0
    PX_RATE_AT = 0.0
    with _RATE_LOCK:
        RATE_LIMITS.pop("api.pexels.com", None)


def _px_rate_cooling():
    return bool(PX_RATE_AT) and (time.time() - PX_RATE_AT) < 3600


def _px_headers():
    key = _ws._source_key("x")
    if not key:
        raise RuntimeError("Pexels KEY 未配置")
    return {"Authorization": key}


def _px_get(url):
    """带 KEY 请求 Pexels API，按状态码记 1h 限流或 5m 普通冷却。"""
    gen = _PX_KEY_GEN
    try:
        return http_get(url, timeout=14, retries=1, headers=_px_headers())
    except Exception as e:
        if gen == _PX_KEY_GEN:
            code = _ws._http_status_code(e)
            if code in (403, 429):
                global PX_RATE_AT
                PX_RATE_AT = time.time()
                log(f"pexels rate limited ({code}), cooldown 1h")
            else:
                px_fail()
        raise


def _px_get_json(url):
    """请求并解析 Pexels JSON，网络异常与畸形 JSON 均纳入冷却。"""
    gen = _PX_KEY_GEN
    try:
        raw = http_get(url, timeout=14, retries=1, headers=_px_headers())
        return json.loads(raw.decode("utf-8", "replace"))
    except Exception as e:
        if gen == _PX_KEY_GEN:
            code = _ws._http_status_code(e)
            if code in (403, 429):
                global PX_RATE_AT
                PX_RATE_AT = time.time()
                log(f"pexels rate limited ({code}), cooldown 1h")
            else:
                px_fail()
        raise


def px_status():
    return _ws._key_source_status(
        "x", "api.pexels.com", _px_rate_cooling(), _px_cooling())


def px_probe():
    """保存 KEY 后异步探测一次配额头。"""
    def _run():
        try:
            _px_get("https://api.pexels.com/v1/curated?per_page=1")
        except Exception:
            pass
    threading.Thread(target=_run, daemon=True).start()


def _px_to_item(it):
    """Pexels photo JSON → item（仅保留 2K+ 横图）。"""
    if not isinstance(it, dict):
        return None
    pid = str(it.get("id") or "").strip()
    w, h = _ws._safe_int(it.get("width")), _ws._safe_int(it.get("height"))
    if not pid or w < 2560 or w < h:
        return None
    sid = "x" + pid
    if not _ws._is_valid_sid(sid):
        return None
    base = (f"https://images.pexels.com/photos/{pid}/pexels-photo-{pid}.jpeg"
            "?auto=compress&cs=tinysrgb")
    raw_desc = str(it.get("alt") or "")
    desc = " ".join(raw_desc.split())[:180]
    from wp_caption_source import public_page
    return {
        "sid": sid,
        "author": str(it.get("photographer") or "Pexels"),
        "source_page": public_page({"sid": sid}),
        "thumb": base + "&w=640",
        "full": base + "&w={w}",
        "label": str(it.get("alt") or "Pexels")[:28],
        "desc": desc,
        "w": w, "h": h,
    }


def pexels_search(query="", n=12, page=1):
    if (not _ws._source_key("x") or _px_rate_cooling() or _px_cooling()
            or quota_exhausted("api.pexels.com")):
        return []
    q = urllib.parse.quote((query or "").strip() or "landscape scenery")
    url = (f"https://api.pexels.com/v1/search?query={q}"
           f"&per_page={min(max(n * 2, 10), 80)}&orientation=landscape&page={max(1, page)}")
    d = _px_get_json(url)
    photos = d.get("photos") if isinstance(d, dict) else []
    if not isinstance(photos, list):
        photos = []
    out = []
    for it in photos:
        x = _px_to_item(it)
        if x:
            out.append(x)
        if len(out) >= n:
            break
    return out


def pexels_random_items(n=12, exclude=None):
    if (not _ws._source_key("x") or _px_rate_cooling() or _px_cooling()
            or quota_exhausted("api.pexels.com")):
        return []
    exclude = set(exclude or [])
    url = (f"https://api.pexels.com/v1/curated?per_page=80"
           f"&page={random.randint(1, 20)}")
    d = _px_get_json(url)
    photos = d.get("photos") if isinstance(d, dict) else []
    if not isinstance(photos, list):
        photos = []
    cands = [x for x in (_px_to_item(i) for i in photos) if x]
    fresh = [x for x in cands if x["sid"] not in exclude]
    seen_pool = [x for x in cands if x["sid"] in exclude]
    random.shuffle(fresh)
    random.shuffle(seen_pool)
    return (fresh + seen_pool)[:n]


_ws._add_source(
    "x", "Pexels", in_mix=True, in_theme=True, needs_key=True,
    search_fn=pexels_search, random_fn=pexels_random_items,
    status_fn=px_status, probe_fn=px_probe,
    key_verify=("https://api.pexels.com/v1/curated?per_page=1",
                "api.pexels.com"),
    key_auth="header",
    key_hint="pexels.com/api 免费注册；200 次/小时、2 万次/月",
)
