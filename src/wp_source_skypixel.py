# -*- coding: utf-8 -*-
"""SkyPixel 源：免 KEY 摄影图 tag 检索、2K+ 过滤与冷却保护。"""
import json
import random
import re
import time
import urllib.parse

from wp_net import log, net_epoch, ordinary_cooling

_SK_TAGS = {
    "mountain": "mountain", "peaks": "mountain", "summit": "mountain", "snow mountain": "snow",
    "ocean": "ocean", "sea": "ocean", "beach": "beach", "coast": "coast", "waves": "ocean",
    "night": "night", "night sky": "starry", "starry": "starry", "milky way": "starry",
    "galaxy": "starry", "stars": "starry", "city": "city", "city night": "city",
    "neon": "city", "skyline": "city", "architecture": "city",
    "minimal": "minimal", "abstract": "minimal", "geometric": "minimal",
    "forest": "forest", "trees": "forest", "autumn": "forest",
    "desert": "desert", "dunes": "desert", "snow": "snow", "glacier": "snow",
    "lake": "lake", "river": "lake", "waterfall": "lake", "clouds": "clouds",
    "sunset": "clouds", "sunrise": "clouds", "landscape": "mountain",
}

_SK_RANDOM_TAGS = [
    "mountain", "ocean", "night", "starry", "minimal", "city",
    "snow", "forest", "coast", "beach", "clouds", "desert", "lake",
]


_SK_TAG_PATTERNS = tuple(
    (re.compile(r"\b" + re.escape(k) + r"\b"), v)
    for k, v in sorted(_SK_TAGS.items(), key=lambda kv: -len(kv[0]))
)


def _is_http_url(url):
    sp = urllib.parse.urlsplit(str(url or "").strip())
    return (sp.scheme or "").lower() in ("http", "https") and bool(sp.netloc)


def _sk_to_tag(q):
    """英文查询词映射为 SkyPixel 单字 tag（按长度降序 + 词边界匹配）。"""
    ql = (q or "").strip().lower()
    if ql in _SK_TAGS:
        return _SK_TAGS[ql]
    for pat, v in _SK_TAG_PATTERNS:
        if pat.search(ql):
            return v
    for w in ql.split():
        if len(w) >= 3 and w.isalpha():
            return w
    return ql or "mountain"


def _sk_cooling():
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    return ordinary_cooling(_S._SK_FAIL_AT, _S._SK_FAIL_EPOCH, 300)


def skypixel_fail():
    """SkyPixel 失败打点进入冷却。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    _S._SK_FAIL_AT = time.time()
    _S._SK_FAIL_EPOCH = net_epoch()


def skypixel_search(query="", n=12, page=1):
    """按 tag 拉取 SkyPixel 2K+ 摄影图，冷却期内短路返回空。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    if _S._sk_cooling():
        return []
    tag = _sk_to_tag(query)
    limit_eff = min(max(n * 2, 24), 40)
    url = ("https://www.skypixel.com/api/v2/tags/" + urllib.parse.quote(tag)
           + "/photos?lang=zh-Hans&platform=web&device=desktop"
           + f"&sort={'popular' if page == 1 else 'newest'}"
           + f"&limit={limit_eff}&offset={max(0, (page - 1) * limit_eff)}")
    raw = _S.http_get(url, timeout=14, retries=1)
    data = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(data, dict):
        return []
    inner = data.get("data")
    items = inner.get("items") if isinstance(inner, dict) else []
    if not isinstance(items, list):
        return []
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        w, h = _S._safe_int(it.get("width")), _S._safe_int(it.get("height"))
        if w <= 0 or h <= 0 or max(w, h) < 2560 or (w / h) < 0.7:
            continue
        img = it.get("image")
        if not isinstance(img, dict):
            continue
        large = str(img.get("large") or img.get("medium") or "").strip()
        medium = str(img.get("medium") or large).strip()
        if not _is_http_url(large):
            continue
        if not _is_http_url(medium):
            medium = large
        slug = str(it.get("slug") or "")
        if not slug:
            continue
        if (not re.match(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,62}\Z", slug)
                or ".." in slug):
            continue
        user = it.get("user") if isinstance(it.get("user"), dict) else {}
        raw_desc = str(it.get("description") or it.get("title") or "")
        desc = " ".join(raw_desc.split())[:180]
        out.append({
            "sid": "k" + slug,
            "author": str(user.get("name") or "SkyPixel"),
            "thumb": medium or large,
            "full": large,
            "label": str(it.get("title") or tag)[:32],
            "desc": desc,
            "w": w, "h": h,
        })
        if len(out) >= n:
            break
    return _S.drop_hidden_items(out)


def skypixel_random_items(n=12, exclude=None):
    """随机抽取 2 个 tag 并行拉取并去重（设 soft_timeout，全失败且无结果才冷却）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    exclude = set(exclude or [])
    tags = random.sample(_SK_RANDOM_TAGS, min(2, len(_SK_RANDOM_TAGS)))
    status = {}

    def _tag_task(tag):
        try:
            res = _S.skypixel_search(tag, n=n, page=1)
            status[tag] = "ok"
            return res
        except Exception as ex:
            status[tag] = "fail"
            log(f"skypixel random fail {tag}: {ex}")
            return []

    got = _S._gather([(t, lambda t=t: _tag_task(t)) for t in tags], soft_timeout=16.0)
    out, seen = [], set()
    for tag in tags:
        for x in got.get(tag, []):
            if x["sid"] not in exclude and x["sid"] not in seen:
                seen.add(x["sid"])
                out.append(x)
    if not out and all(status.get(t) != "ok" for t in tags):
        _S.skypixel_fail()
    return _S.drop_hidden_items(out[:n])
