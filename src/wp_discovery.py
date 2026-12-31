# -*- coding: utf-8 -*-
"""发现与搜索业务层（纯数据逻辑，不依赖界面控件）。"""
import os

import wp_sources as S
import wp_source_pexels  # noqa: F401
import wp_source_unsplash  # noqa: F401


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
    return S.drop_hidden_items(items)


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
    return (S.source_on("k") and S.source_weight("k", default_weight) > 0
            and not S._sk_cooling())


def key_search_sources(default_n=24):
    """返回普通搜索可用的 (源, 权重) 列表。"""
    out = []
    for s in S.enabled_sources():
        if not (s.get("needs_key") and s.get("search_fn")):
            continue
        w = S.source_weight(s["prefix"], default_n)
        if w > 0:
            out.append((s, w))
    return out


def ordinary_search_needs_english():
    return S.ordinary_search_needs_english()


def fetch_ordinary_search(q, page=1, translate_api=None):
    """普通搜索：Bing 本地归档 + 已启用 KEY 源（共享翻译缓存）。"""
    q = (q or "").strip()
    page = int(page or 1)
    if not S.search_sources_available():
        return {
            "ok": False,
            "items": [],
            "srcs": [],
            "search_src": "空",
            "en_q": q,
            "hint": "",
            "need_en": False,
            "empty_status": "当前没有可用于搜索的图源，请到「设置 → 图源」打开 Bing 或配置其他搜索源",
            "bing_count": 0,
        }
    bing_on = S.source_on("b") and S.source_weight("b", 36) > 0
    bing_all = S.bing_search_items(q) if bing_on else []
    bing_hits = bing_all[(page - 1) * 36: page * 36]
    need_en = ordinary_search_needs_english()
    en_q = S._theme_en_query(q, translate_api=translate_api) if need_en else q
    hint = (f"→英译「{en_q}」"
            if need_en and en_q != (q or "landscape scenery")
            and not en_q.startswith("wallpaper ") else "")
    items = list(bing_hits)
    srcs = ["Bing 归档"] if bing_hits else []
    if need_en:
        for s, w in key_search_sources():
            _r = S.source_search(s["prefix"], en_q, n=w, page=page)
            if _r:
                items += _r
                srcs.append(S.SRC_NAMES.get(s["prefix"], s["prefix"]))
    items = dedupe_items(items)
    return {
        "ok": True,
        "items": items,
        "srcs": srcs,
        "search_src": " + ".join(srcs) if srcs else "空",
        "en_q": en_q,
        "hint": hint,
        "need_en": need_en,
        "empty_status": f"「{q}」暂无结果，换个词或点「换一批」",
        "bing_count": len(bing_hits),
    }


def fetch_theme_fast(q, page=1):
    """主题首屏快源取数，并返回是否需要异步补全慢源。"""
    items, src_note = S.theme_search_items(q, page=page, include_slow=False)
    items = dedupe_items(items)
    slow = sky_slow_available()
    return {
        "items": items,
        "src_note": src_note,
        "search_src": f"主题池 · {src_note}",
        "sky_slow": slow,
        "wait_slow": (not items) and slow,
        "empty_status": f"「{q}」暂无更多结果，换个主题或词试试",
    }


def fetch_theme_slow(q, page=1):
    en_q = S._theme_en_query(q)
    items, note = S.theme_slow_search(en_q, page=page)
    return {"items": dedupe_items(items), "note": note or ""}


def fetch_mix_browse(seen=None):
    """「全部」融合浏览，快源全空时允许 SkyPixel 单独出图。"""
    if not S.mix_browse_available():
        return {
            "items": [],
            "sky_primary": False,
            "append_sky": False,
            "empty_status": "当前没有可用的图源，请到「设置 → 图源」打开至少一个图源",
            "no_source": True,
        }
    items = dedupe_items(S.mixed_pool(exclude=seen))
    sky_primary = False
    if (not items and S.source_on("k") and S.source_weight("k", 10) > 0
            and not S._sk_cooling()):
        items = dedupe_items(S.skypixel_random_items(
            S.source_weight("k", 24), exclude=seen))
        sky_primary = True
    append_sky = (not sky_primary and S.source_on("k")
                  and S.source_weight("k", 10) > 0
                  and not S._sk_cooling())
    empty_status = ("当前没有可用的图源，请到「设置 → 图源」打开至少一个图源"
                    if not S.mix_browse_available()
                    else "加载失败：所有图源都没能取到图，请检查网络或点「换一批」")
    return {
        "items": items,
        "sky_primary": sky_primary,
        "append_sky": append_sky,
        "empty_status": empty_status,
        "no_source": False,
    }


def fetch_single_source(key, seen=None, local_dir=""):
    """单源主动浏览。"""
    name = S.SRC_NAMES.get(key, key)
    try:
        if key == "p":
            items = dedupe_items(S.picsum_discover(36, exclude=seen))
            return {"items": items,
                    "status": f"Picsum · {len(items)} 张", "name": name}
        if key == "b":
            items = dedupe_items(S.bing_random_items(36, exclude=seen))
            return {"items": items,
                    "status": f"Bing · {len(items)} 张", "name": name}
        if key == "k":
            items = dedupe_items(S.skypixel_random_items(24, exclude=seen))
            return {"items": items,
                    "status": f"天镜 · {len(items)} 张", "name": name}
        if key in ("x", "n"):
            if S.source_status(key) == "未配置":
                return {"items": [],
                        "status": f"{name} 未配置 API KEY：请到「设置 → 图源与 API KEY」填写",
                        "name": name}
            items = dedupe_items(S.source_random(key, 36, exclude=seen))
            status = (f"{name} · {len(items)} 张" if items
                      else f"{name} 暂无结果，点「换一批」重试")
            return {"items": items, "status": status, "name": name}
        if key == "l":
            if not local_dir or not os.path.isdir(local_dir):
                return {"items": [],
                        "status": "本地图库未设置：请到「设置 → 本地图库目录」选择一个文件夹",
                        "name": name}
            items = dedupe_items(S.local_scan(local_dir, exclude=seen, n=36))
            return {"items": items, "status": f"本地 · {len(items)} 张", "name": name}
        return {"items": [], "status": f"{name} 暂无结果", "name": name}
    except Exception as ex:
        return {"items": [], "status": f"{name} 加载失败: {str(ex)[:90]}", "name": name}


def fetch_sky_append(seen=None, default_n=10):
    """「全部」页浏览态的 SkyPixel 增量补全。"""
    if not S.source_on("k"):
        return []
    n_k = S.source_weight("k", default_n)
    if n_k <= 0 or S._sk_cooling():
        return []
    return dedupe_items(S.skypixel_random_items(n_k, exclude=seen))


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
    got = fetch_mix_browse(seen=seen)
    got["kind"] = "mix"
    return got
