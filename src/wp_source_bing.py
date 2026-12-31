# -*- coding: utf-8 -*-
"""Bing 每日壁纸源：官方接口抓取、本地滚动归档、后台回填与主题检索。"""
import json
import os
import queue
import random
import re
import threading
import time

from wp_const import atomic_write
from wp_net import log

_BING_UHD = {"w": 3840, "h": 2160}

_TOPIC_STRONG = {
    "星空": ["milky way", "starry", "star trail", "star trails", "galaxy",
             "constellation", "night sky", "stars", "aurora"],
    "夜空": ["milky way", "starry", "night sky", "nighttime", "night view",
             "city at night", "night skyline", "aurora"],
    "极简": ["minimal", "minimalist", "abstract", "geometric", "pattern", "texture",
             "monochrome", "black and white"],
    "简约": ["minimal", "minimalist", "abstract", "geometric", "pattern", "texture"],
    "海洋": ["ocean", "sea", "seascape", "beach", "coast", "coral", "reef",
             "dolphin", "turtle", "whale", "shark", "island", "atoll", "wave", "harbor"],
    "山岳": ["mountain", "peak", "summit", "ridge", "cliff", "canyon", "valley",
             "highland", "hill"],
    "雪": ["snow", "frost", "glacier", "ice", "winter"],
    "森林": ["forest", "woodland", "jungle", "rainforest", "trees"],
    "湖": ["lake", "pond", "lagoon", "reservoir"],
    "城市": ["city", "skyline", "downtown", "urban", "street"],
    "沙漠": ["desert", "dune", "sahara", "arid"],
    "花": ["flower", "blossom", "bloom", "lavender", "tulip", "rose"],
    "动物": ["wildlife", "animal", "bird", "fox", "bear", "wolf", "deer", "elephant"],
    "雪山": ["snow mountain", "snowy mountain", "snowy peak", "snow-capped",
             "snow capped", "glacier peak", "himalaya", "matterhorn",
             "mount fuji", "snowfield", "snow range", "ice peak", "alps snow"],
    "雪峰": ["snowy peak", "snow-capped", "snow capped", "glacier peak",
             "summit snow", "ice peak"],
    "日照金山": ["golden mountain sunrise", "alpenglow", "sunrise peak"],
    "冰川": ["glacier", "iceberg", "ice field", "crevasse"],
    "雪林": ["snowy forest", "snow forest", "winter forest", "birch snow"],
    "海岸": ["coastline", "seaside", "sea cliff", "coast road",
             "rocky shore", "sea stack"],
    "夜景": ["city night", "night skyline", "city lights", "night view",
             "after dark", "nighttime city"],
    "草原": ["grassland", "prairie", "meadow", "savanna", "steppe"],
    "梯田": ["rice terrace", "rice paddy", "terraced field"],
    "樱花": ["cherry blossom", "sakura", "cherry tree"],
    "星": ["milky way", "starry", "star", "galaxy", "constellation", "aurora"],
    "夜": ["night sky", "night view", "nighttime", "city at night", "milky way", "starry"],
    "海": ["ocean", "sea", "seascape", "beach", "coast", "coral", "reef",
           "dolphin", "turtle", "whale", "island", "wave", "harbor"],
    "山": ["mountain", "peak", "summit", "ridge", "cliff", "canyon", "valley", "hill"],
}


def _split_bing_copyright(cr):
    """拆分 Bing 版权行「描述 (© 作者/图库)」为未截断的 (描述, 作者)。"""
    text = str(cr or "")
    sep = "(©" if "(©" in text else ("（©" if "（©" in text else "(©")
    desc, _, rest = text.partition(sep)
    author = rest.replace(")", "").replace("）", "").split("/")[0].strip() or "Bing"
    return " ".join(desc.split()), author


def _safe_sid_component(raw):
    """白名单清洗日期或标识，防止非法文件名字符并截断至 63 字符。"""
    s = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(raw or ""))
    return s.replace("..", "_")[:63]


def _bing_entry_from_api(it):
    """官方接口条目 → 归档条目。"""
    if not isinstance(it, dict):
        return None
    base = str(it.get("urlbase") or "").strip()
    if not base:
        return None
    if not base.startswith("/"):
        base = "/" + base
    std = str(it.get("url") or "").strip()
    if not std:
        std = f"{base}_1920x1080.jpg"
    elif not std.startswith("/"):
        std = "/" + std
    start = _safe_sid_component(it.get("startdate", "") or base.strip("/").replace("/", "_"))
    cr = str(it.get("copyright") or it.get("title") or "")
    desc, author = _split_bing_copyright(cr)
    if "id=" in base:
        oid = base.split("id=", 1)[1].split("&", 1)[0].strip()
    elif "=" in base:
        oid = base.split("=", 1)[1].split("&", 1)[0].strip()
    else:
        oid = base.split("&", 1)[0].strip()
    tsep = "&" if "?" in std else "?"
    return {
        "sid": "b" + start, "date": start, "id": oid,
        "author": author[:30], "label": desc[:40], "cr": cr, "desc": desc[:180],
        "thumb": f"https://www.bing.com{std}{tsep}w=640&h=360&rs=1&c=7",
        "wall": f"https://www.bing.com{std}",
        "full": f"https://www.bing.com{base}_UHD.jpg",
        "w": _BING_UHD["w"], "h": _BING_UHD["h"],
    }


def _bing_entry_from_bingw(d):
    """bingw 单条 JSON → 归档条目（老 id 走尺寸后缀变体）。"""
    if not isinstance(d, dict):
        return None
    ub = str(d.get("urlbase") or "").strip()
    oid = ub.split("?", 1)[-1] if "?" in ub else ub
    if oid.startswith("id="):
        oid = oid[3:]
    oid = oid.split("&", 1)[0].strip()
    start = _safe_sid_component(d.get("startdate") or "")
    if not oid or not start:
        return None
    cr = str(d.get("copyright") or d.get("title") or "")
    desc, author = _split_bing_copyright(cr)
    return {
        "sid": "b" + start, "date": start, "id": oid,
        "author": author[:30], "label": desc[:40], "cr": cr, "desc": desc[:180],
        "thumb": f"https://www.bing.com/th?id={oid}_640x360.jpg",
        "wall": f"https://www.bing.com/th?id={oid}_1920x1080.jpg",
        "full": f"https://www.bing.com/th?id={oid}_UHD.jpg",
        "w": _BING_UHD["w"], "h": _BING_UHD["h"],
    }


def bing_entry_to_item(e):
    """归档条目转独立卡片副本，缺失 w/h 时按 UHD 变体兜底 4K。"""
    it = dict(e)
    if not it.get("w"):
        it["w"], it["h"] = _BING_UHD["w"], _BING_UHD["h"]
    return it


def bing_fetch(idx=0, n=15):
    """抓取 Bing 官方存档单页（服务端上限 8 张）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    url = f"https://www.bing.com/HPImageArchive.aspx?format=js&idx={idx}&n={min(n, 8)}&mkt=zh-CN"
    raw = _S.http_get(url, timeout=25)
    data = json.loads(raw.decode("utf-8", "replace"))
    images = data.get("images") if isinstance(data, dict) else []
    if not isinstance(images, list):
        images = []
    out = []
    for it in images:
        e = _bing_entry_from_api(it)
        if not e:
            continue
        out.append({
            "sid": e["sid"],
            "author": e["author"],
            "thumb": e["thumb"],
            "full": e["full"],
            "wall": e["wall"],
            "label": e["label"][:28] or "Bing",
            "cr": e["cr"],
            "desc": e["desc"],
            "w": e["w"], "h": e["h"],
        })
    return out


def bing_batch(base_idx=0, pages=5, per_page=8):
    """连续抓取多页官方存档并去重。"""
    out, seen = [], set()
    for p in range(pages):
        try:
            chunk = bing_fetch(base_idx + p * per_page, n=per_page)
        except Exception as e:
            log(f"bing batch p{p} fail {e}")
            break
        if not chunk:
            break
        for it in chunk:
            if it["sid"] not in seen:
                seen.add(it["sid"])
                out.append(it)
    return out


def bing_api_window(n=8):
    """拉取官方近窗口原始 JSON 条目（约 15 天，供归档层合并）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    out = []
    for idx in (0, 8):
        url = f"https://www.bing.com/HPImageArchive.aspx?format=js&idx={idx}&n={min(n, 8)}&mkt=zh-CN"
        try:
            raw = _S.http_get(url, timeout=25)
            data = json.loads(raw.decode("utf-8", "replace"))
            imgs = data.get("images") if isinstance(data, dict) else []
            if isinstance(imgs, list):
                out += imgs
        except Exception as ex:
            log(f"bing window idx={idx} fail: {ex}")
    return out


def bing_merge_api_items(cat, items):
    """将官方原始条目合并入归档字典，返回新增数。"""
    n = 0
    for it in items:
        e = _bing_entry_from_api(it)
        if not e:
            continue
        old = cat.get(e["sid"])
        if not (old and old.get("id") == e["id"] and old.get("date") == e["date"]):
            cat[e["sid"]] = e
            n += 1
    return n


def _filter_bing_catalog(cat):
    return {
        k: v for k, v in cat.items()
        if isinstance(v, dict) and str(v.get("date") or "").isdigit() and v.get("id")
    }


def bing_load_catalog():
    """加载本地 Bing 归档（优先命中内存缓存，主档缺失或损坏时回读 .bak）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    path = _S.BING_CATALOG_FILE
    bak_path = path + ".bak"
    main_exists = os.path.exists(path)
    if not main_exists and not os.path.exists(bak_path):
        return {}
    try:
        st = os.stat(path) if main_exists else None
        if st is not None:
            with _S.BING_CAT_LOCK:
                mem = _S._BING_CAT_MEM
                if mem:
                    if (len(mem) == 4 and mem[0] == path
                            and mem[1] == st.st_mtime and mem[2] == st.st_size):
                        return dict(mem[3])
                    if len(mem) == 3 and mem[0] == st.st_mtime and mem[1] == st.st_size:
                        return dict(mem[2])
        cat = None
        from_bak = False
        if main_exists:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    cat = json.load(f)
            except Exception as e:
                log(f"bing catalog read fail, trying backup: {e}")
        if not isinstance(cat, dict) and os.path.exists(bak_path):
            try:
                with open(bak_path, "r", encoding="utf-8") as f:
                    cat = json.load(f)
                if isinstance(cat, dict) and cat:
                    from_bak = True
                    log("bing catalog restored from last-good backup")
            except Exception:
                cat = None
        if isinstance(cat, dict):
            cat = _filter_bing_catalog(cat)
            if not from_bak and st is not None:
                with _S.BING_CAT_LOCK:
                    _S._BING_CAT_MEM = (path, st.st_mtime, st.st_size, cat)
            return dict(cat)
    except Exception as e:
        log(f"bing catalog read fail (archive ignored this run): {e}")
    return {}


def bing_save_catalog(cat):
    """原子落盘 Bing 归档与 .bak 备份，成功后同步刷新内存缓存。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    _KEEP = ("sid", "date", "id", "author", "label", "cr", "desc",
             "thumb", "wall", "full", "w", "h")
    with _S.BING_CAT_LOCK:
        _snap = dict(cat)
    clean = {k: {kk: vv for kk, vv in v.items() if kk in _KEEP}
             for k, v in _snap.items() if isinstance(v, dict)}
    if not clean:
        return
    try:
        raw = json.dumps(clean, ensure_ascii=False)
    except (TypeError, ValueError) as e:
        log(f"bing catalog serialize fail {e}")
        return
    BING_CATALOG_FILE = _S.BING_CATALOG_FILE
    with _S.BING_CAT_LOCK:
        try:
            if raw:
                try:
                    with atomic_write(BING_CATALOG_FILE + ".bak", "w", encoding="utf-8") as _bf:
                        _bf.write(raw)
                except OSError:
                    pass
            with atomic_write(BING_CATALOG_FILE, "w", encoding="utf-8") as f:
                f.write(raw)
            try:
                st = os.stat(BING_CATALOG_FILE)
                _S._BING_CAT_MEM = (BING_CATALOG_FILE, st.st_mtime, st.st_size, _filter_bing_catalog(clean))
            except OSError:
                _S._BING_CAT_MEM = None
        except Exception as e:
            log(f"bing catalog save fail {e}")


def bing_archive_update(recent):
    """增量更新 Bing 归档，库存不足或过旧时后台单飞回填历史。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    cat = bing_load_catalog()
    added = bing_merge_api_items(cat, recent)
    try:
        dates = [int(str(e.get("date") or "")) for e in cat.values()
                 if str(e.get("date") or "").isdigit()]
        newest = max(dates) if dates else 0
    except Exception:
        newest = 0
    cutoff = int(time.strftime("%Y%m%d", time.localtime(time.time() - 2 * 86400)))
    if newest < cutoff or len(cat) < 400:
        with _S.BING_CAT_LOCK:
            if _S._BING_BACKFILL_RUNNING:
                should_start = False
            else:
                _S._BING_BACKFILL_RUNNING = True
                should_start = True
        if should_start:
            def backfill():
                def one(i):
                    try:
                        raw = _S.http_get(f"{_S.BINGW_URL}/?index={i}&format=json",
                                          timeout=15, retries=1)
                        d = json.loads(raw.decode("utf-8", "replace"))
                        if isinstance(d, list):
                            d = d[0] if d else {}
                        return _bing_entry_from_bingw(d)
                    except Exception:
                        return None

                idx_q = queue.Queue()
                for i in range(500):
                    idx_q.put(i)
                done_q = queue.Queue()
                stop = threading.Event()

                def _w():
                    while not stop.is_set():
                        try:
                            i = idx_q.get_nowait()
                        except queue.Empty:
                            return
                        done_q.put((i, one(i)))

                def _flush_merged(new_entries):
                    latest = bing_load_catalog()
                    merged = dict(cat)
                    merged.update(latest)
                    for sid, ent in new_entries.items():
                        merged.setdefault(sid, ent)
                    bing_save_catalog(merged)
                    return len(merged)

                threads = [threading.Thread(target=_w, name=f"wp-bing-w{k}",
                                            daemon=True) for k in range(4)]
                for t in threads:
                    t.start()
                try:
                    got, last_save, fails, seen = 0, 0, 0, 0
                    backfilled = {}
                    deadline = time.monotonic() + 180.0
                    while seen < 500:
                        try:
                            _i, e = done_q.get(timeout=0.5)
                        except queue.Empty:
                            if stop.is_set() or not any(t.is_alive() for t in threads):
                                break
                            continue
                        seen += 1
                        if time.monotonic() > deadline:
                            log("bing backfill stopped: 总预算 180s 用尽")
                            break
                        if e:
                            fails = 0
                            with _S.BING_CAT_LOCK:
                                if cat.setdefault(e["sid"], e) is e:
                                    backfilled[e["sid"]] = e
                                    got += 1
                        else:
                            fails += 1
                            if fails > 20:
                                log(f"bing backfill aborted: {fails} consecutive fails")
                                break
                        if got - last_save >= 150:
                            _flush_merged(backfilled)
                            last_save = got
                    total = _flush_merged(backfilled)
                    log(f"bing archive backfill done, new={got} total={total}")
                except Exception as e:
                    log(f"bing backfill fail {e}")
                finally:
                    stop.set()
                    with _S.BING_CAT_LOCK:
                        _S._BING_BACKFILL_RUNNING = False
            threading.Thread(target=backfill, daemon=True).start()
    bing_save_catalog(cat)
    return len(cat), added


def bing_random_items(n=14, exclude=None):
    """从本地归档随机抽 n 张（优先未看池再用已看池补齐；空档时回退实时抓取）。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    exclude = set(exclude or [])
    n = max(0, int(n or 0))
    if n <= 0:
        return []
    cat = bing_load_catalog()
    if not cat:
        try:
            batch = _S.drop_hidden_items(bing_batch(0, 2, 8))
        except Exception:
            return []
        fresh = [it for it in batch if it.get("sid") not in exclude]
        seen_pool = [it for it in batch if it.get("sid") in exclude]
        picks = fresh[:n]
        if len(picks) < n and seen_pool:
            picks.extend(seen_pool[: n - len(picks)])
        return picks[:n]
    all_items = _S.drop_hidden_items([bing_entry_to_item(e) for e in cat.values()])
    fresh = [it for it in all_items if it["sid"] not in exclude]
    seen_pool = [it for it in all_items if it["sid"] in exclude]
    picks = random.sample(fresh, min(n, len(fresh))) if fresh else []
    if len(picks) < n and seen_pool:
        picks.extend(random.sample(seen_pool, min(n - len(picks), len(seen_pool))))
    return picks


def bing_search_items(query):
    """在本地 Bing 归档中检索：中文原文子串优先，英文与主题词走词边界匹配。"""
    import wp_sources as _S  # resolved lazily to keep provider imports independent
    cat = bing_load_catalog()
    q = (query or "").strip()
    if not q or not cat:
        return []
    has_cjk = _S.query_has_cjk(q)
    en_terms = []
    strong = _TOPIC_STRONG.get(q)
    if strong:
        en_terms.extend(w.strip() for w in strong if w and w.strip())
    else:
        if not has_cjk:
            en_terms.append(q)
        try:
            tr = _S.cn_translate_query(q)
            if not tr.startswith("wallpaper "):
                for w in tr.split():
                    if len(w) >= 3:
                        en_terms.append(w)
        except Exception:
            pass
    seen_term, terms = set(), []
    for w in en_terms:
        k = w.lower()
        if k not in seen_term:
            seen_term.add(k)
            terms.append(w)
    exact, expand, seen = [], [], set()
    for e in cat.values():
        raw = f"{e.get('label', '')} {e.get('cr', '')}"
        item = bing_entry_to_item(e)
        sid = item.get("sid")
        if has_cjk and q in raw:
            if sid not in seen:
                seen.add(sid)
                exact.append(item)
            continue
        if any(_S.english_word_hit(raw, w) for w in terms):
            if sid not in seen:
                seen.add(sid)
                expand.append(item)
        elif (not has_cjk) and _S.english_word_hit(raw, q):
            if sid not in seen:
                seen.add(sid)
                expand.append(item)
    return _S.drop_hidden_items(exact + expand)
