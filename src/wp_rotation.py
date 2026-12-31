# -*- coding: utf-8 -*-
"""选源与轮换：五种模式（online/favorites/local/mixed/schedule）的统一入口。"""
import os
import random
import time

import wp_library
import wp_sources
import wp_source_pexels  # noqa: F401
import wp_source_unsplash  # noqa: F401

MODES = ("online", "favorites", "local", "mixed", "schedule")
DEFAULT_WEIGHTS = {"p": 24, "b": 14, "k": 36, "x": 18, "n": 18}
_UNREADY_MARKS = ("未配置", "未启用", "冷却", "限流")
_NO_THEME_SEARCH = frozenset({"p", "l"})


def choose_item(st, wall_dir, *, mode=None, query=None):
    """按轮换模式选出一张标准 item，空池抛带中文说明的 ValueError。"""
    st = st if isinstance(st, dict) else {}
    mode = _resolve_mode(st, mode)
    q = (query or "").strip() or None

    if mode == "favorites":
        return _pick_from_pool(_favorite_pool(st), st, "收藏为空，先收藏几张壁纸吧")
    if mode == "local":
        return _pick_local(st, wall_dir)
    if mode == "online":
        return _pick_online(st, query=q)
    if mode == "mixed":
        return _pick_mixed(st, query=q)
    if mode == "schedule":
        return _pick_schedule(st, query=q)
    raise ValueError("未知的轮换模式：%s" % mode)


def default_weight(prefix):
    if prefix in DEFAULT_WEIGHTS:
        return DEFAULT_WEIGHTS[prefix]
    src = wp_sources.SOURCES.get(prefix) or {}
    return 18 if src.get("needs_key") else 36


def match_schedule(st, hour=None):
    """按小时匹配时段规则（多条命中取最短时段），返回 (query, 时段文案)。"""
    st = st if isinstance(st, dict) else {}
    rules = st.get("theme_sched_rules") or []
    if not isinstance(rules, list) or not rules:
        return None, ""
    hr = _parse_hour(hour)
    if hr is None:
        return None, ""
    best = None
    for r in rules:
        parsed = _parse_rule(r)
        if parsed is None:
            continue
        f, t, q = parsed
        if not _rule_hits(f, t, hr):
            continue
        span = _rule_span(f, t)
        if best is None or span < best[0]:
            best = (span, q, "%02d:00–%02d:00" % (f, t))
    return (best[1], best[2]) if best else (None, "")


def _resolve_mode(st, mode):
    if mode:
        m = str(mode).strip().lower()
        if m not in MODES:
            raise ValueError("未知的轮换模式：%s" % mode)
        return m
    raw = str(st.get("rotation_mode") or "").strip().lower()
    if raw in MODES:
        return raw
    return "schedule" if st.get("theme_sched_on") else "online"


def _pick_mixed(st, query=None):
    favs = _favorite_pool(st)
    fav_ready = bool(_filter_pool(favs, st))
    if random.random() < 0.5 and fav_ready:
        picked = _try_pick(favs, st)
        if picked:
            return picked
    online_err = None
    try:
        return _pick_online(st, query=query)
    except ValueError as e:
        online_err = e
    if fav_ready:
        picked = _try_pick(favs, st)
        if picked:
            return picked
    if online_err:
        raise ValueError("混合轮换没有可用图片：收藏为空，且%s" % online_err)
    raise ValueError("混合轮换没有可用图片：收藏和在线图源都不可用")


def _pick_schedule(st, query=None):
    q = (query or "").strip() or None
    if not q:
        q, _win = match_schedule(st)
    if q:
        try:
            return _pick_online(st, query=q)
        except ValueError:
            return _pick_online(st, query=None)
    return _pick_online(st, query=None)


def _pick_local(st, wall_dir):
    if not _switch_on(st, "l"):
        raise ValueError("本地源已关闭，无法从本地图库轮换")
    directory = _local_dir(st, wall_dir)
    if not directory or not os.path.isdir(directory):
        raise ValueError("本地图库目录不可用，请先设置本地图库或成品目录")
    items = wp_library.scan_library(directory)
    try:
        from wp_gallery import bind_mine_identities
        items = bind_mine_identities(items)
    except Exception:
        pass
    allowed = []
    for it in items:
        if not isinstance(it, dict):
            continue
        full = str(it.get("full") or "")
        if full and _is_under(full, directory) and os.path.isfile(full):
            allowed.append(it)
    return _pick_from_pool(allowed, st, "本地图库为空，没有可读的图片")


def _pick_online(st, query=None):
    sources = _allowed_online_sources(st, for_theme=bool(query))
    if not sources:
        raise ValueError(_online_empty_reason(st, for_theme=bool(query)))
    order = _weighted_order(sources)
    last_err = None
    for prefix, _w in order:
        try:
            items = _fetch_one_source(prefix, st, query=query)
        except Exception as e:
            last_err = e
            continue
        visible = _filter_pool(items, st)
        fresh = _fresh_items(visible, st)
        picked = _try_pick(fresh, st) if fresh else None
        if not picked and visible:
            picked = _try_pick(visible, st)
        if picked:
            return picked
    if last_err:
        raise ValueError("在线图源都没有取到可用图片：%s" % last_err)
    raise ValueError("在线图源都没有取到可用图片，请检查开关、权重、KEY 或网络")


def _allowed_online_sources(st, for_theme=False):
    out = []
    for prefix, src in wp_sources.SOURCES.items():
        if prefix == "l" or (for_theme and prefix in _NO_THEME_SEARCH):
            continue
        if not _switch_on(st, prefix):
            continue
        weight = _weight_of(st, prefix)
        if weight <= 0 or not _source_ready(st, prefix, src):
            continue
        if for_theme:
            if not src.get("search_fn"):
                continue
        elif not src.get("random_fn"):
            continue
        out.append((prefix, weight))
    return out


def _source_ready(st, prefix, src):
    if src.get("needs_key") and not _key_of(st, prefix):
        return False
    if not src.get("needs_key") and not src["enabled"]():
        return False
    text = str(wp_sources.source_status(prefix) or "")
    if any(m in text for m in _UNREADY_MARKS):
        if "未配置" in text and src.get("needs_key") and _key_of(st, prefix):
            return True
        return False
    return True


def _online_empty_reason(st, for_theme=False):
    prefixes = [p for p in wp_sources.SOURCES if p != "l"]
    if for_theme:
        prefixes = [p for p in prefixes if p not in _NO_THEME_SEARCH]
    if prefixes and all(not _switch_on(st, p) for p in prefixes):
        return "所有在线图源都已关闭"
    on_prefixes = [p for p in prefixes if _switch_on(st, p)]
    if on_prefixes and all(_weight_of(st, p) <= 0 for p in on_prefixes):
        return "可用在线图源的权重都是 0"
    keyed = [p for p in on_prefixes
             if (wp_sources.SOURCES.get(p) or {}).get("needs_key")
             and _weight_of(st, p) > 0]
    free = [p for p in on_prefixes
            if not (wp_sources.SOURCES.get(p) or {}).get("needs_key")
            and _weight_of(st, p) > 0
            and _source_ready(st, p, wp_sources.SOURCES[p])]
    if keyed and not free and all(not _key_of(st, p) for p in keyed):
        return "需要 API KEY 的图源尚未配置，且没有其他可用在线源"
    if for_theme:
        return "没有可用于主题检索的在线图源，请检查开关、权重或 API KEY"
    return "没有就绪的在线图源，请检查开关、权重或 API KEY"


def _fetch_one_source(prefix, st, query=None):
    """按单源抓取候选，主题首屏全看过时最多补翻第 2 页。"""
    src = wp_sources.SOURCES[prefix]
    n = max(1, min(60, _weight_of(st, prefix)))
    if query:
        q = query if prefix == "b" else wp_sources._theme_en_query(query)
        page1 = _search_source(prefix, src, q, n, page=1)
        if prefix == "b" or not page1:
            return page1
        visible = _filter_pool(page1, st)
        if _fresh_items(visible, st) or not visible or not _source_can_continue(st, prefix):
            return page1
        try:
            page2 = _search_source(prefix, src, q, n, page=2)
        except Exception:
            return page1
        if page2:
            known = {str(it.get("sid") or "") for it in page1}
            page1.extend(it for it in page2 if str(it.get("sid") or "") not in known)
        return page1
    items = src["random_fn"](n=n, exclude=_exclude_sids(st)) or []
    return [it for it in items if isinstance(it, dict)]


def _search_source(prefix, src, query, n, page=1):
    fn = src["search_fn"]
    items = (fn(query) or []) if prefix == "b" else (fn(query, n=n, page=page) or [])
    return [it for it in items if isinstance(it, dict)]


def _source_can_continue(st, prefix):
    if not _switch_on(st, prefix) or _weight_of(st, prefix) <= 0:
        return False
    return _source_ready(st, prefix, wp_sources.SOURCES.get(prefix) or {})


def _viewed_sids(st):
    out = set()
    seen = st.get("seen") or []
    if isinstance(seen, list):
        out.update(str(x) for x in seen if x)
    hist = st.get("wall_history") or []
    if isinstance(hist, list):
        for entry in hist:
            if isinstance(entry, dict):
                sid = str(entry.get("sid") or "").strip()
                if sid:
                    out.add(sid)
            elif entry:
                out.add(str(entry))
    return out


def _fresh_items(items, st):
    viewed = _viewed_sids(st)
    if not viewed:
        return list(items)
    return [it for it in items if str(it.get("sid") or "") not in viewed]


def _favorite_pool(st):
    items = [it for it in (wp_library.favorite_items(st) or []) if isinstance(it, dict)]
    try:
        from wp_gallery import (
            build_identity_index,
            collapse_identity_items,
            stamp_identity,
        )
    except Exception:
        return items
    index = build_identity_index(st)
    fav_set = {x for x in (st.get("favorites") or []) if isinstance(x, str)}
    return collapse_identity_items([stamp_identity(it, index, fav_set) for it in items])


def _local_dir(st, wall_dir):
    return str(st.get("local_dir") or "").strip() or str(wall_dir or "").strip()


def _pick_from_pool(items, st, empty_msg):
    picked = _try_pick(items, st)
    if not picked:
        raise ValueError(empty_msg)
    return picked


def _try_pick(items, st):
    pool = _filter_pool(items, st)
    if not pool:
        return None
    recent = _recent_sid(st)
    if recent and len(pool) > 1:
        alt = [it for it in pool if str(it.get("sid") or "") != recent]
        if alt:
            pool = alt
    return dict(random.choice(pool))


def _filter_pool(items, st):
    seq = [it for it in (items or []) if isinstance(it, dict) and it.get("sid")]
    filtered = wp_library.filter_items(seq, st) or []
    return [it for it in filtered if isinstance(it, dict)]


def _exclude_sids(st):
    out = set()
    hidden = st.get("hidden_sids") or []
    if isinstance(hidden, (list, tuple, set)):
        out.update(str(x) for x in hidden if x)
    recent = _recent_sid(st)
    if recent:
        out.add(recent)
    seen = st.get("seen") or []
    if isinstance(seen, list):
        out.update(str(x) for x in seen[-40:] if x)
    return out


def _recent_sid(st):
    hist = st.get("wall_history") or []
    if isinstance(hist, list) and hist:
        last = hist[-1]
        if isinstance(last, dict):
            sid = str(last.get("sid") or "").strip()
            if sid:
                return sid
        elif last:
            return str(last)
    seen = st.get("seen") or []
    if isinstance(seen, list) and seen:
        return str(seen[-1])
    return ""


def _switch_on(st, prefix):
    m = st.get("source_on")
    if isinstance(m, dict):
        return bool(m.get(prefix, True))
    return True


def _weight_of(st, prefix):
    m = st.get("source_weights")
    if not isinstance(m, dict) or prefix not in m or m.get(prefix) is None:
        return default_weight(prefix)
    try:
        return max(0, min(60, int(m.get(prefix))))
    except (TypeError, ValueError):
        return default_weight(prefix)


def _key_of(st, prefix):
    sources = st.get("sources") if isinstance(st.get("sources"), dict) else {}
    cfg = sources.get(prefix) if isinstance(sources.get(prefix), dict) else {}
    key = str((cfg or {}).get("key") or "").strip()
    return key or str(wp_sources._source_key(prefix) or "").strip()


def _weighted_order(pairs):
    remaining = [(p, max(1, int(w))) for p, w in pairs]
    order = []
    while remaining:
        total = sum(w for _p, w in remaining)
        r = random.uniform(0, total)
        acc = 0.0
        chosen = len(remaining) - 1
        for i, (_p, w) in enumerate(remaining):
            acc += w
            if r <= acc:
                chosen = i
                break
        prefix, weight = remaining.pop(chosen)
        order.append((prefix, weight))
    return order


def _parse_hour(hour):
    if hour is None:
        return time.localtime().tm_hour
    try:
        hr = int(hour)
    except (TypeError, ValueError):
        return None
    return hr if 0 <= hr <= 23 else None


def _parse_rule(rule):
    if not isinstance(rule, dict):
        return None
    try:
        f = int(rule.get("from"))
        t = int(rule.get("to"))
    except (TypeError, ValueError):
        return None
    if f < 0 or f > 23 or t < 0 or t > 24:
        return None
    q = str(rule.get("query", "")).strip()
    return (f, t, q) if q else None


def _rule_hits(f, t, hr):
    if f == t:
        return True
    if t == 24 and f < 24:
        return hr >= f
    return (f <= hr < t) if f < t else (hr >= f or hr < t)


def _rule_span(f, t):
    if f == t:
        return 24
    if t == 24:
        return 24 - f
    return (t - f) % 24 or 24


def _is_under(path, root):
    try:
        path = os.path.normcase(os.path.abspath(path))
        root = os.path.normcase(os.path.abspath(root))
        if path == root:
            return True
        prefix = root if root.endswith(os.sep) else root + os.sep
        return path.startswith(prefix)
    except (ValueError, OSError):
        return False
