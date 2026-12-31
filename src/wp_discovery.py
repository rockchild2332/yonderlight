# -*- coding: utf-8 -*-
"""发现与搜索业务层（纯数据逻辑，不依赖界面控件）。"""
import os

import wp_sources as S
from wp_i18n import t


def snapshot_load_req(state):
    """捕获当前加载请求快照。"""
    searching = bool(state.get("searching"))
    theme = state.get("theme")
    tab = state.get("tab", "mix")
    if searching and theme:
        mode = "theme"
    elif searching:
        mode = "search"
    elif tab == "gallery":
        mode = "gallery"
    else:
        mode = "browse"
    return {
        "id": int(state.get("id") or 0),
        "mode": mode,
        "src": state.get("src", "all"),
        "page": int(state.get("page") or 1),
        "q": state.get("q") or "",
        "theme": theme,
        "tab": tab,
        "searching": searching,
    }


def load_req_ok(req, current):
    """判断请求快照是否仍与当前状态一致。"""
    if not req:
        return True
    cur = current if isinstance(current, dict) and "mode" in current else snapshot_load_req(current or {})
    return (int(req.get("id") or 0) == int(cur.get("id") or 0)
            and req.get("mode") == cur.get("mode")
            and req.get("src") == cur.get("src")
            and int(req.get("page") or 1) == int(cur.get("page") or 1)
            and (req.get("q") or "") == (cur.get("q") or "")
            and req.get("tab") == cur.get("tab")
            and bool(req.get("searching")) == bool(cur.get("searching"))
            and req.get("theme") == cur.get("theme"))


def visible_items(items):
    return S.drop_hidden_items(it for it in (items or []) if S.public_item_allowed(it))


def dedupe_items(items):
    """按 sid 保序去重并过滤隐藏项。"""
    seen, out = set(), []
    for it in visible_items(items):
        sid = (it or {}).get("sid")
        if not sid or sid in seen:
            continue
        seen.add(sid)
        out.append(it)
    return out


def merge_append(base, extra):
    """将增量结果并入已有列表并按 sid 去重。"""
    return dedupe_items(list(base or []) + list(extra or []))


def sky_slow_available(default_weight=36):
    return False


def key_search_sources(default_n=24):
    return []


def ordinary_search_needs_english():
    return False


def _unavailable():
    return t("Wikimedia Commons 图源已关闭或权重为零，请检查设置。", "Wikimedia Commons is disabled or has zero weight. Check Settings.")


def _empty_search(q):
    return t(f"「{q}」暂无符合授权条件的图片，请换个搜索词或稍后重试。", f"No eligible images for ‘{q}’. Try another term or retry later.")


def fetch_ordinary_search(q, page=1, translate_api=None):
    """Use the user query with Commons, without a translation service."""
    q = (q or "").strip()
    available = S.search_sources_available()
    items = dedupe_items(S.source_search("w", q, n=S.source_weight("w", 36), page=page)) if available else []
    srcs = ["Wikimedia Commons"] if items else []
    return {"ok": available, "items": items, "srcs": srcs,
            "search_src": " + ".join(srcs) if srcs else t("空", "Empty"), "en_q": q,
            "hint": "", "need_en": False, "empty_status": _empty_search(q) if available else _unavailable(),
            "bing_count": 0}


def fetch_theme_fast(q, page=1):
    items, note = S.theme_search_items(q, page=page, include_slow=False)
    return {"items": dedupe_items(items), "src_note": note,
            "search_src": t(f"主题池 · {note}", f"Theme · {note}"),
            "sky_slow": False, "wait_slow": False,
            "empty_status": _empty_search(q) if S.search_sources_available() else _unavailable()}


def fetch_theme_slow(q, page=1):
    return {"items": [], "note": ""}


def fetch_mix_browse(seen=None, local_dir=""):
    available = S.mix_browse_available()
    items = dedupe_items(S.mixed_pool(exclude=seen)) if available else []
    local_ready = bool(local_dir and os.path.isdir(local_dir) and S.source_on("l"))
    if not items and local_ready:
        items = dedupe_items(S.local_scan(local_dir, exclude=seen, n=36))
    return {"items": items, "sky_primary": False, "append_sky": False,
            "no_source": not (available or local_ready),
            "empty_status": t("未取得符合授权条件的图片，请检查网络或稍后重试；也可浏览本地图库。", "No eligible images retrieved. Check the network, try again later, or browse your local library.") if available else _unavailable()}


def fetch_single_source(key, seen=None, local_dir=""):
    name = S.SRC_NAMES.get(key, key)
    if key == "l":
        name = t("本地", "Local")
    try:
        if key == "w":
            if not S.source_on("w") or S.source_weight("w", 36) <= 0:
                return {"items": [], "status": _unavailable(), "name": name}
            items = dedupe_items(S.source_random("w", S.source_weight("w", 36), exclude=seen))
            status = t(f"{name} · {len(items)} 张", f"{name} · {len(items)} images") if items else t("Commons 暂无符合授权条件的图片，请检查网络或稍后重试。", "No eligible Commons images. Check the network or retry later.")
            return {"items": items, "status": status, "name": name}
        if key == "l":
            if not S.source_on("l"):
                return {"items": [], "status": t("本地图源已关闭", "Local source is disabled"), "name": name}
            if not local_dir or not os.path.isdir(local_dir):
                return {"items": [], "status": t("本地图库未设置，请在设置中选择一个文件夹。", "Choose a local library folder in Settings."), "name": name}
            items = dedupe_items(S.local_scan(local_dir, exclude=seen, n=36))
            return {"items": items, "status": t(f"本地 · {len(items)} 张", f"Local · {len(items)} images"), "name": name}
        return {"items": [], "status": t("公开版不提供此图源", "This source is unavailable in the public edition"), "name": name}
    except Exception:
        return {"items": [], "status": t(f"{name} 加载失败", f"{name} could not be loaded"), "name": name}


def fetch_sky_append(seen=None, default_n=10):
    return []


def plan_page_load(req, seen=None, local_dir=""):
    """按请求快照分派本轮取数计划。"""
    req = req or {}
    mode = req.get("mode")
    if mode == "theme":
        got = fetch_theme_fast(req.get("q") or "", req.get("page") or 1)
        got["kind"] = "theme"
        got["schedule_slow"] = bool(got.get("sky_slow"))
        return got
    if mode == "search":
        got = fetch_ordinary_search(req.get("q") or "", req.get("page") or 1)
        got["kind"] = "search"
        got["schedule_slow"] = False
        return got
    src = req.get("src") or "all"
    if src != "all":
        got = fetch_single_source(src, seen=seen, local_dir=local_dir)
        got["kind"] = "single"
        return got
    got = fetch_mix_browse(seen=seen, local_dir=local_dir)
    got["kind"] = "mix"
    return got
