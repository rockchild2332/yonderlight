# -*- coding: utf-8 -*-
"""选源与轮换：五种模式（online/favorites/local/mixed/schedule）的统一入口。"""
import os
import random
import time

import wp_library
import wp_sources
from wp_i18n import t

MODES = ("online", "favorites", "local", "mixed", "schedule")
DEFAULT_WEIGHTS = {"w": 36, "l": 36}
_UNREADY_MARKS = ("未配置", "未启用", "冷却", "限流", "不可用", "disabled", "cooling", "unavailable")
_NO_THEME_SEARCH = frozenset({"l"})


def choose_item(st, wall_dir, *, mode=None, query=None):
    """按轮换模式选出一张标准 item，空池抛带中文说明的 ValueError。"""
    st = st if isinstance(st, dict) else {}
    mode = _resolve_mode(st, mode)
    q = (query or "").strip() or None

    if mode == "favorites":
        return _pick_from_pool(_favorite_pool(st), st, t("收藏为空，先收藏几张壁纸吧", "No favorites yet. Save a few wallpapers first."))
    if mode == "local":
        return _pick_local(st, wall_dir)
    if mode == "online":
        return _pick_online(st, query=q)
    if mode == "mixed":
        return _pick_mixed(st, query=q, wall_dir=wall_dir)
    if mode == "schedule":
        return _pick_schedule(st, query=q)
    raise ValueError(t(f"未知的轮换模式：{mode}", f"Unknown rotation mode: {mode}"))


def default_weight(prefix):
    if prefix in DEFAULT_WEIGHTS:
        return DEFAULT_WEIGHTS[prefix]
    return 0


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
            raise ValueError(t(f"未知的轮换模式：{mode}", f"Unknown rotation mode: {mode}"))
        return m
    raw = str(st.get("rotation_mode") or "").strip().lower()
    if raw in MODES:
        return raw
    return "schedule" if st.get("theme_sched_on") else "online"


def _pick_mixed(st, query=None, wall_dir=None):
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
    if st.get("local_dir") and _switch_on(st, "l"):
        try:
            return _pick_local(st, wall_dir)
        except ValueError:
            pass
    raise ValueError(t("混合轮换没有可用图片，请检查本地图库、收藏或 Commons 网络。", "No images for mixed rotation. Check the local library, favorites or Commons connection."))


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
        raise ValueError(t("本地图源已关闭，无法从本地图库轮换", "Local source is disabled."))
    directory = _local_dir(st, wall_dir)
    if not directory or not os.path.isdir(directory):
        raise ValueError(t("本地图库目录不可用，请先设置本地图库或成品目录", "Choose an available local library or wallpaper folder."))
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
    return _pick_from_pool(allowed, st, t("本地图库为空，没有可读的图片", "No readable images in the local library."))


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
    raise ValueError(t("Commons 未取得符合授权条件的图片，请检查网络或稍后重试。", "No eligible Commons images retrieved. Check the network or retry later."))


def _allowed_online_sources(st, for_theme=False):
    out = []
    for prefix, src in wp_sources.SOURCES.items():
        if prefix != "w":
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
    if prefix != "w" or not src.get("enabled", lambda: False)():
        return False
    if not _switch_on(st, prefix):
        return False
    # Adapter status is cached only; no network health check on rotation.
    try:
        status = str(src.get("status_fn", lambda: "Ready")()).lower()
    except Exception:
        return False
    return not any(m in status for m in _UNREADY_MARKS)


def _online_empty_reason(st, for_theme=False):
    if not _switch_on(st, "w"):
        return t("Commons 在线图源已关闭", "Commons online source is disabled.")
    if _weight_of(st, "w") <= 0:
        return t("Commons 在线图源权重为零", "Commons source has zero rotation weight.")
    return t("Commons 暂不可用，请检查网络或稍后重试", "Commons is temporarily unavailable. Check the network or retry later.")


def _fetch_one_source(prefix, st, query=None):
    """按单源抓取候选，主题首屏全看过时最多补翻第 2 页。"""
    if prefix != "w" or not _source_can_continue(st, prefix):
        return []
    src = wp_sources.SOURCES[prefix]
    n = max(1, min(60, _weight_of(st, prefix)))
    if query:
        q = query
        page1 = _search_source(prefix, src, q, n, page=1)
        if not page1:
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
    return wp_sources._commons_items(items)


def _search_source(prefix, src, query, n, page=1):
    if prefix != "w":
        return []
    fn = src["search_fn"]
    return wp_sources._commons_items(fn(query, n=n, page=page))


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
    seq = [it for it in (items or []) if wp_sources.public_item_allowed(it)]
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
    if prefix not in wp_sources.PUBLIC_SOURCE_PREFIXES:
        return False
    m = st.get("source_on")
    if isinstance(m, dict):
        return bool(m.get(prefix, True))
    return True


def _weight_of(st, prefix):
    if prefix not in wp_sources.PUBLIC_SOURCE_PREFIXES:
        return 0
    m = st.get("source_weights")
    if not isinstance(m, dict) or prefix not in m or m.get(prefix) is None:
        return default_weight(prefix)
    try:
        return max(0, min(60, int(m.get(prefix))))
    except (TypeError, ValueError):
        return default_weight(prefix)


def _key_of(st, prefix):
    return ""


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
