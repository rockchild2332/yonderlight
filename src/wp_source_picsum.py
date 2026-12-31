# -*- coding: utf-8 -*-
"""Picsum 图源：全量清单内存/磁盘缓存、分页列表与随机发现流。"""
import json
import os
import random

from wp_const import atomic_write
from wp_net import log

THUMB_SRC_W, THUMB_SRC_H = 640, 360


def picsum_full_url(sid, w, h):
    pid = sid[1:] if sid.startswith("p") else sid
    return f"https://picsum.photos/id/{pid}/{w}/{h}"


def picsum_thumb_url(sid):
    pid = sid[1:] if sid.startswith("p") else sid
    return f"https://picsum.photos/id/{pid}/{THUMB_SRC_W}/{THUMB_SRC_H}"


def _picsum_item_from_api(it):
    """Picsum 单条 JSON → item；脏数据或非法 id 返回 None。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    if not isinstance(it, dict):
        return None
    pid = str(it.get("id") or "").strip()
    if not pid:
        return None
    sid = f"p{pid}"
    if not _S._is_valid_sid(sid):
        return None
    from wp_caption_source import canonical_photo
    return {
        "sid": sid,
        "author": str(it.get("author") or ""),
        "source_page": canonical_photo(it.get("url")),
        "thumb": f"https://picsum.photos/id/{pid}/{THUMB_SRC_W}/{THUMB_SRC_H}",
        "full": f"https://picsum.photos/id/{pid}/{{w}}/{{h}}",
        "label": f"#{pid}",
        "w": _S._safe_int(it.get("width")),
        "h": _S._safe_int(it.get("height")),
    }


def picsum_search(page):
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    raw = _S.http_get(f"https://picsum.photos/v2/list?page={page}&limit=36")
    items = json.loads(raw.decode("utf-8", "replace"))
    if not isinstance(items, list):
        items = []
    out = [x for x in (_picsum_item_from_api(it) for it in items) if x]
    npage = page + 1 if out else 1
    return out, npage


def _read_picsum_catalog_disk():
    """读取 Picsum 全量清单（优先命中内存 mtime/size 缓存，返回浅拷贝）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    path = _S.CATALOG_FILE
    if not os.path.exists(path):
        return None
    try:
        st = os.stat(path)
        if st.st_size <= 200:
            return None
        mem = _S._PICSUM_CAT_MEM
        if (mem and len(mem) == 4 and mem[0] == path
                and mem[1] == st.st_mtime and mem[2] == st.st_size):
            return list(mem[3])
        with open(path, "r", encoding="utf-8") as f:
            cat = json.load(f)
        if isinstance(cat, list) and len(cat) > 200:
            items = [it for it in cat if isinstance(it, dict) and it.get("id")]
            _S._PICSUM_CAT_MEM = (path, st.st_mtime, st.st_size, items)
            return list(items)
    except Exception as e:
        log(f"picsum catalog read fail (will refetch): {e}")
    return None


def picsum_catalog():
    """全量清单（~1000 张）内存与落盘双层缓存，单飞拉取并记录网络失败状态。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    cached = _read_picsum_catalog_disk()
    if cached is not None:
        _S._PICSUM_CAT_NET_FAIL = False
        return cached
    with _S._PICSUM_CAT_LOCK:
        cached = _read_picsum_catalog_disk()
        if cached is not None:
            _S._PICSUM_CAT_NET_FAIL = False
            return cached
        cat = []
        net_failed = False
        for page in range(1, 12):
            try:
                raw = _S.http_get(
                    f"https://picsum.photos/v2/list?page={page}&limit=100",
                    timeout=25,
                )
                items = json.loads(raw.decode("utf-8", "replace"))
                if not isinstance(items, list) or not items:
                    break
                cat.extend(items)
            except Exception as ex:
                net_failed = True
                log(f"catalog page{page} fail {ex}")
                break
        if len(cat) > 200:
            def _ok(it):
                return (isinstance(it, dict) and bool(it.get("id"))
                        and _S._safe_int(it.get("width")) > 0
                        and _S._safe_int(it.get("height")) > 0)
            good = [it for it in cat if _ok(it)]
            if len(good) != len(cat):
                log(f"picsum catalog 剔除脏条目 {len(cat) - len(good)} 条")
            cat = good
        if len(cat) > 200:
            path = _S.CATALOG_FILE
            try:
                with atomic_write(path, "w", encoding="utf-8") as f:
                    json.dump(cat, f)
                st = os.stat(path)
                _S._PICSUM_CAT_MEM = (path, st.st_mtime, st.st_size, list(cat))
            except Exception as e:
                log(f"picsum catalog write fail: {e}")
        _S._PICSUM_CAT_NET_FAIL = bool(net_failed and not cat)
        return cat


def picsum_discover(n=36, exclude=None):
    """从全量清单随机抽取 n 张（优先未看池再用已看池补齐，网络失败不二次超时）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    exclude = set(exclude or [])
    n = max(0, int(n or 0))
    if n <= 0:
        return []
    _S._PICSUM_CAT_NET_FAIL = False
    cat = [it for it in (_S.picsum_catalog() or []) if isinstance(it, dict) and it.get("id")]
    if not cat:
        if getattr(_S, "_PICSUM_CAT_NET_FAIL", False):
            return []
        items = _S.drop_hidden_items(picsum_search(1)[0])
        fresh = [x for x in items if x["sid"] not in exclude]
        seen_pool = [x for x in items if x["sid"] in exclude]
        picks = fresh[:n]
        if len(picks) < n and seen_pool:
            picks.extend(seen_pool[: n - len(picks)])
        return picks[:n]
    all_items = _S.drop_hidden_items(
        [x for x in (_picsum_item_from_api(it) for it in cat) if x])
    fresh = [x for x in all_items if x["sid"] not in exclude]
    seen_pool = [x for x in all_items if x["sid"] in exclude]
    picks = random.sample(fresh, min(n, len(fresh))) if fresh else []
    if len(picks) < n and seen_pool:
        picks.extend(random.sample(seen_pool, min(n - len(picks), len(seen_pool))))
    return picks
