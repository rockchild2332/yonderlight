# -*- coding: utf-8 -*-
"""图库业务：合并去重、身份索引、异步扫描、收藏离线副本、导入导出与标签隐藏。"""
import copy
import json
import os
import queue
import re
import threading

import wp_settings as _ws
from wp_const import atomic_write
from wp_library import (
    _IMG_EXTS,
    export_metadata,
    favorite_items,
    filter_items,
    identity_keys,
    merge_favorites,
    meta_of,
    norm_path,
    pin_favorite,
    scan_library,
    tags_of,
)
from wp_net import log
from wp_provenance import verified_provenance, valid_fingerprint
from wp_settings import is_valid_fav_sid, normalize_settings

_RE_SRC_SID = re.compile(
    r"^(?:pick_([a-z][A-Za-z0-9_.\-]{0,63})_[^\W_]{1,16}|auto_([a-z][A-Za-z0-9_.\-]{0,63}))_\d+x\d+(?:_\d+)?\Z")
_RE_MON_SUFFIX = re.compile(r"(?:_\d+)?_mon\d+_\d+x\d+\Z")

_WIDGET_KEYS = ("_card", "_lbl", "_thumb_key")
_IMPORT_FIELDS = ("favorites", "fav_meta", "item_tags", "hidden_sids")
_PIN_WORKERS = 2
_PIN_QUEUE_MAX = 32
_PIN_DEFER_MAX = 256
_JOB_LOG_MAX = 32
_SCAN_LOG_MAX = 16


def save_succeeded(result):
    return result is not False


def _stem_from_name(value):
    if not value or not isinstance(value, str) or value.startswith(("http://", "https://")):
        return ""
    base = os.path.basename(value.replace("\\", "/"))
    stem, ext = os.path.splitext(base)
    return stem if ext.lower() in _IMG_EXTS else base


def source_sid_from_stem(stem):
    """从成品文件名回读来源 sid（排除本地 l 前缀）。"""
    stem = _stem_from_name(stem) if stem else ""
    if not stem:
        return ""
    m = _RE_SRC_SID.match(_RE_MON_SUFFIX.sub("", stem))
    if not m:
        return ""
    sid = m.group(1) or m.group(2) or ""
    ok = sid[:1] in _ws.FAV_PREFIXES and sid[:1] != "l" and is_valid_fav_sid(sid)
    return sid if ok else ""


def _norm_dir(path):
    return norm_path(path) or (str(path) if path else "")


def item_snapshot(item):
    """剥离界面控件引用，生成供后台线程使用的纯数据副本。"""
    if not isinstance(item, dict):
        return {}
    return {
        k: ([str(x) for x in v] if k == "_aliases" and isinstance(v, (list, tuple)) else v)
        for k, v in item.items() if k not in _WIDGET_KEYS
    }


def dedup_key(item, source_sid_fn=None):
    """计算跨库去重键。"""
    if not isinstance(item, dict):
        return ""
    fid = str(item.get("sid") or "")
    if item.get("_src") == "mine" and fid.startswith("l"):
        stem = _RE_MON_SUFFIX.sub("", item.get("_stem") or item.get("label") or "")
        keyed = verified_provenance(item).get("commons_sid", "")
        if keyed:
            return keyed
        return "file:" + os.path.join(os.path.dirname(str(item.get("full") or "")), stem)
    return fid


def merge_gallery_items(favs, mine, source_sid_fn=None):
    """合并收藏与成品目录（收藏优先、主屏先于副屏、同内容去重）。"""
    favs = [it for it in (favs or []) if isinstance(it, dict)]
    mine = [it for it in (mine or []) if isinstance(it, dict)]
    src_fn = source_sid_fn or source_sid_from_stem

    seen = {dedup_key(it, src_fn) for it in favs}
    seen_sids = {str(it.get("sid") or "") for it in favs}
    fav_paths = {p for it in favs for p in (norm_path(it.get("full")),) if p}
    merged = list(favs)
    for it in sorted(mine, key=lambda x: "_mon" in (x.get("_stem") or "")):
        k = dedup_key(it, src_fn)
        sid = str(it.get("sid") or "")
        aliases = it.get("_aliases") if isinstance(it.get("_aliases"), (list, tuple)) else ()
        paths = {p for raw in (it.get("full"), *aliases) for p in (norm_path(raw),) if p}
        if k in seen or sid in seen_sids or (paths & fav_paths):
            continue
        seen.add(k)
        if sid:
            seen_sids.add(sid)
        merged.append(it)
    merged.sort(key=lambda it: (-float(it.get("_at") or 0), str(it.get("sid") or "")))
    return merged


def _keys_add(keys, val):
    if isinstance(val, str) and val and val not in keys:
        keys.append(val)


def build_identity_index(st, mine=None):
    """构建 alias → 展示 sid 的内存身份索引。"""
    st = st if isinstance(st, dict) else {}
    canon, keys, preferred = {}, {}, {}

    def link(alias, target):
        if not alias or not target:
            return
        canon[alias] = target
        bucket = keys.setdefault(target, [])
        _keys_add(bucket, target)
        _keys_add(bucket, alias)

    for it in mine or []:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("sid") or "")
        target = verified_provenance(it).get("commons_sid") or sid
        link(sid, target)
        prev = preferred.get(target)
        stem = str(it.get("_stem") or "")
        if prev is None or ("_mon" in str(prev.get("_stem") or "") and "_mon" not in stem):
            preferred[target] = it

    favs = st.get("favorites") if isinstance(st.get("favorites"), list) else []
    for sid in favs:
        if not isinstance(sid, str) or not sid:
            continue
        meta = meta_of(st, sid)
        src = sid if not sid.startswith("l") else verified_provenance({"sid": sid, **meta}).get("commons_sid")
        target = src or canon.get(sid) or sid
        link(sid, target)
        if src:
            link(src, target)
    return {"canon": canon, "keys": keys, "mine": preferred}


def canonical_sid(item, index):
    sid = str((item or {}).get("sid") or "")
    mapped = (index or {}).get("canon", {}).get(sid)
    if mapped:
        return mapped
    return verified_provenance(item).get("commons_sid") or sid


def stamp_identity(item, index, fav_set=None):
    out = dict(item)
    if isinstance(out.get("_aliases"), (list, tuple)):
        out["_aliases"] = list(out["_aliases"])
    raw_sid = str(out.get("sid") or "")
    target = canonical_sid(out, index)
    if raw_sid.startswith("l"):
        out["_local_sid"] = raw_sid
    out["sid"] = target
    id_keys = list((index or {}).get("keys", {}).get(target) or [])
    _keys_add(id_keys, target)
    for val in identity_keys(item):
        _keys_add(id_keys, val)
    out["_id_keys"] = id_keys
    if fav_set is not None:
        out["_fav"] = any(k in fav_set for k in id_keys)
    return out


def collapse_identity_items(items):
    """同一展示 sid 折叠为单条，优先保留离线副本。"""
    seen, order = {}, []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("sid") or "")
        prev = seen.get(sid)
        if prev is None:
            seen[sid] = it
            order.append(sid)
        elif it.get("_offline") and not prev.get("_offline"):
            seen[sid] = it
    return [seen[sid] for sid in order]


def favorited_keys(st, mine=None):
    """返回收藏 sid 及其来源/本地别名集合。"""
    st = st if isinstance(st, dict) else {}
    index = build_identity_index(st, mine)
    out = set()
    for sid in (st.get("favorites") if isinstance(st.get("favorites"), list) else []):
        if not isinstance(sid, str) or not sid:
            continue
        target = index["canon"].get(sid, sid)
        out.add(sid)
        out.add(target)
        out.update(index["keys"].get(target) or [])
    return out


def related_favorite_sids(st, item, mine=None):
    st = st if isinstance(st, dict) else {}
    index = build_identity_index(st, mine)
    target = canonical_sid(item, index)
    keys = set(identity_keys(item)) | {target} | set(index["keys"].get(target) or [])
    favs = st.get("favorites") if isinstance(st.get("favorites"), list) else []
    return [sid for sid in favs if isinstance(sid, str) and sid in keys]


def bind_mine_identities(items, source_sid_fn=None):
    index = build_identity_index({}, items)
    return [stamp_identity(it, index) for it in (items or []) if isinstance(it, dict)]


def gallery_display_items(st, mine, tag=""):
    """生成图库页展示列表（融合收藏与成品缓存，再按隐藏与标签过滤）。"""
    st = st if isinstance(st, dict) else {}
    mine = [it for it in (mine or []) if isinstance(it, dict)]
    index = build_identity_index(st, mine)
    fav_set = {x for x in (st.get("favorites") or []) if isinstance(x, str)}
    favs = collapse_identity_items(
        [stamp_identity(it, index, fav_set) for it in favorite_items(st)])
    mine_bound = [stamp_identity(it, index, fav_set) for it in mine]
    for fav in favs:
        pref = index["mine"].get(fav.get("sid"))
        full = str(fav.get("full") or "")
        if pref and not fav.get("_invalid_offline") and (not full or full.startswith(("http://", "https://"))):
            fav["full"] = pref.get("full") or full
            fav["thumb"] = pref.get("thumb") or pref.get("full") or fav.get("thumb")
            fav.update(verified_provenance(pref))
            if valid_fingerprint(pref.get("_provenance_fingerprint")):
                fav["_provenance_fingerprint"] = pref["_provenance_fingerprint"]
            fav["_offline"] = True
        fav["_fav"] = True
    return filter_items(merge_gallery_items(favs, mine_bound), st, tag=tag or "")


def gallery_pool_items(st, mine):
    return gallery_display_items(st, mine, tag="")


def cached_mine_count(mine):
    return len(mine or [])


def _dedup_tags(seq):
    seen, out = set(), []
    for t in seq:
        s = str(t).strip()
        if not s:
            continue
        key = s.casefold()
        if key not in seen:
            seen.add(key)
            out.append(s)
    return out


def all_tags(st):
    tags_map = st.get("item_tags") if isinstance(st, dict) else None
    if not isinstance(tags_map, dict):
        return []
    out = _dedup_tags(t for sid in tags_map for t in tags_of(st, sid))
    out.sort(key=lambda x: x.casefold())
    return out


def tags_for_item(st, item):
    keys = identity_keys(item) or [str((item or {}).get("sid") or "")]
    return _dedup_tags(t for key in keys for t in tags_of(st, key))


def set_item_tags(st, sid, tags):
    if not isinstance(st, dict) or not is_valid_fav_sid(sid):
        return False
    cur = st.setdefault("item_tags", {})
    if not isinstance(cur, dict):
        cur = st["item_tags"] = {}
    raw = tags if isinstance(tags, (list, tuple)) else str(tags or "").replace("，", ",").split(",")
    cleaned = [
        t for t in _dedup_tags(raw)
        if len(t) <= 32 and not any(ord(ch) < 32 for ch in t)
    ][:16]
    if cleaned:
        cur[sid] = cleaned
    else:
        cur.pop(sid, None)
    normalize_settings(st, raw=st)
    return True


def hide_sid(st, sid):
    if not isinstance(st, dict) or not is_valid_fav_sid(sid):
        return False
    hidden = st.setdefault("hidden_sids", [])
    if not isinstance(hidden, list):
        hidden = st["hidden_sids"] = []
    if sid not in hidden:
        hidden.append(sid)
    normalize_settings(st, raw=st)
    return True


def unhide_sid(st, sid):
    if not isinstance(st, dict):
        return False
    hidden = st.get("hidden_sids")
    if not isinstance(hidden, list):
        st["hidden_sids"] = []
        return False
    if sid in hidden:
        st["hidden_sids"] = [x for x in hidden if x != sid]
        normalize_settings(st, raw=st)
        return True
    return False


def hidden_entries(st):
    st = st if isinstance(st, dict) else {}
    hidden = st.get("hidden_sids") if isinstance(st.get("hidden_sids"), list) else []
    out = []
    for sid in hidden:
        if not isinstance(sid, str):
            continue
        lbl = meta_of(st, sid).get("label")
        out.append({"sid": sid, "label": lbl if isinstance(lbl, str) and lbl else sid})
    return out


def offline_needed(st):
    return [it for it in favorite_items(st) if not it.get("_offline")]


def apply_import_fields(st, candidate):
    if not isinstance(st, dict) or not isinstance(candidate, dict):
        return False
    for key in _IMPORT_FIELDS:
        if key in candidate:
            st[key] = copy.deepcopy(candidate[key])
    normalize_settings(st, raw=st)
    return True


def snapshot_import_fields(st):
    st = st if isinstance(st, dict) else {}
    return {k: copy.deepcopy(st.get(k)) for k in _IMPORT_FIELDS}


def restore_import_fields(st, snap):
    if not isinstance(st, dict) or not isinstance(snap, dict):
        return
    for k, v in snap.items():
        st[k] = copy.deepcopy(v)


def prepare_import(st, payload):
    return merge_favorites(st, payload)


def write_export_file(path, st):
    payload = export_metadata(st)
    raw = json.dumps(payload, ensure_ascii=False, indent=1)
    raw.encode("utf-8")
    with atomic_write(path, "w", encoding="utf-8") as f:
        f.write(raw)
    return payload


def newly_imported_sids(before, after):
    old = set(before or [])
    return [sid for sid in (after or []) if sid not in old]


def pin_batch_note(stats):
    stats = stats if isinstance(stats, dict) else {}
    specs = (
        ("queued", "立即 {} 张"),
        ("already", "已在队列 {} 张"),
        ("deferred", "等补位 {} 张"),
        ("rejected", "{} 张未接收，请稍后点「重试离线保存」"),
    )
    return "；".join(fmt.format(n) for key, fmt in specs if (n := int(stats.get(key) or 0)))


class GalleryIndex:
    """成品目录后台单飞索引，连续刷新仅保留最新待办。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._mine = None
        self._seq = 0
        self._scanning = False
        self._wall_dir = ""
        self._cache_dir = ""
        self._pending = None
        self.scan_calls = 0
        self.scan_threads = []

    def bump(self):
        with self._lock:
            self._seq += 1
            return self._seq

    def current_seq(self):
        with self._lock:
            return self._seq

    def invalidate(self, wall_dir=""):
        with self._lock:
            self._seq += 1
            self._mine = None
            self._cache_dir = ""
            self._wall_dir = wall_dir or ""
            self._pending = None
            return self._seq

    def cached_mine(self, wall_dir=None):
        with self._lock:
            if self._mine is None:
                return None
            if wall_dir is not None and self._cache_dir and _norm_dir(wall_dir) != _norm_dir(self._cache_dir):
                return None
            return [dict(it) for it in self._mine]

    def set_cached_mine(self, items, wall_dir=""):
        with self._lock:
            self._mine = [dict(it) for it in (items or [])]
            if wall_dir:
                self._cache_dir = wall_dir

    def _remember_thread(self):
        self.scan_threads.append(threading.current_thread().name)
        if len(self.scan_threads) > _SCAN_LOG_MAX:
            del self.scan_threads[:-_SCAN_LOG_MAX]

    def start_scan(self, wall_dir, seq, on_done, scan_fn=None):
        scan = scan_fn or scan_library
        with self._lock:
            self._wall_dir = wall_dir or ""
            if self._scanning:
                self._pending = (wall_dir, seq, on_done, scan)
                return None
            self._scanning = True
        return self._spawn(wall_dir, seq, on_done, scan)

    def _spawn(self, wall_dir, seq, on_done, scan):
        def work():
            err, items = None, []
            self._remember_thread()
            self.scan_calls += 1
            try:
                items = scan(wall_dir) if wall_dir else []
            except Exception as e:
                err = e
                log(f"gallery scan fail: {e}")
            with self._lock:
                stale = seq != self._seq or (
                    self._wall_dir and wall_dir
                    and _norm_dir(self._wall_dir) != _norm_dir(wall_dir))
                if not stale and err is None:
                    self._mine = [dict(it) for it in items]
                    self._cache_dir = wall_dir or ""
                self._scanning = False
                pending, self._pending = self._pending, None
            try:
                on_done(seq, items, err)
            except Exception as e:
                log(f"gallery scan callback fail: {e}")
            if pending:
                p_dir, p_seq, p_done, p_scan = pending
                with self._lock:
                    if p_seq < self._seq:
                        return
                    if self._scanning:
                        if self._pending is None or p_seq > self._pending[1]:
                            self._pending = pending
                        return
                    self._scanning = True
                self._spawn(p_dir, p_seq, p_done, p_scan)

        t = threading.Thread(target=work, name="wp-gallery-scan", daemon=True)
        t.start()
        return t


class PinQueue:
    """有界后台 pin_favorite 队列，按 sid 串行并通过代数防取消回写。"""

    def __init__(self, workers=_PIN_WORKERS, maxsize=_PIN_QUEUE_MAX):
        self._q = queue.Queue(maxsize=maxsize)
        self._pending = set()
        self._lock = threading.Lock()
        self._gen = {}
        self._sid_locks = {}
        self._deferred = []
        self.jobs = []
        self.last_reject = ""
        for i in range(max(1, int(workers))):
            threading.Thread(target=self._loop, name=f"wp-pin-{i}", daemon=True).start()

    def current_gen(self, sid):
        with self._lock:
            return int(self._gen.get(str(sid or ""), 0) or 0)

    def _bump_gen(self, sid):
        n = int(self._gen.get(sid, 0) or 0) + 1
        self._gen[sid] = n
        return n

    def _is_stale_locked(self, sid, gen):
        return int(self._gen.get(sid, 0) or 0) != int(gen)

    def deferred_count(self):
        with self._lock:
            return len(self._deferred)

    def cancel(self, sid):
        sid = str(sid or "")
        if not sid:
            return
        with self._lock:
            self._bump_gen(sid)
            self._pending.discard(sid)
            self._deferred = [row for row in self._deferred if row[2] != sid]

    def _remember_job(self, snap):
        self.jobs.append(snap)
        if len(self.jobs) > _JOB_LOG_MAX:
            del self.jobs[:-_JOB_LOG_MAX]

    def _try_put(self, snap, on_done, sid, gen):
        try:
            self._q.put_nowait((snap, on_done, sid, gen))
            return True
        except queue.Full:
            return False

    def enqueue(self, item, on_done):
        snap = item_snapshot(item)
        sid = str(snap.get("sid") or "")
        self.last_reject = ""
        if not sid or not is_valid_fav_sid(sid):
            self.last_reject = "invalid"
            return False
        with self._lock:
            if sid in self._pending or any(row[2] == sid for row in self._deferred):
                self.last_reject = "pending"
                return False
            gen = self._bump_gen(sid)
            self._pending.add(sid)
            if self._try_put(snap, on_done, sid, gen):
                self._remember_job(snap)
                return True
            self._pending.discard(sid)
            if len(self._deferred) < _PIN_DEFER_MAX:
                self._deferred.append((snap, on_done, sid, gen))
                self.last_reject = "deferred"
                log(f"pin queue full, deferred {sid}")
                return False
            self.last_reject = "full"
            log(f"pin queue full, skip {sid}")
            return False

    def _fill_deferred(self):
        with self._lock:
            while self._deferred and self._q.qsize() < self._q.maxsize:
                snap, on_done, sid, gen = self._deferred.pop(0)
                if self._is_stale_locked(sid, gen) or sid in self._pending:
                    continue
                if not self._try_put(snap, on_done, sid, gen):
                    self._deferred.insert(0, (snap, on_done, sid, gen))
                    return
                self._pending.add(sid)
                self._remember_job(snap)

    def _loop(self):
        while True:
            snap, on_done, sid, gen = self._q.get()
            name, err, stale = None, None, False
            with self._lock:
                sid_lock = self._sid_locks.setdefault(sid, threading.Lock())
            with sid_lock:
                try:
                    with self._lock:
                        stale = self._is_stale_locked(sid, gen)
                    if stale:
                        err = "cancelled"
                    else:
                        name = pin_favorite(snap)
                        with self._lock:
                            stale = self._is_stale_locked(sid, gen)
                        if stale:
                            err, name = "cancelled", None
                except Exception as e:
                    err = e
            with self._lock:
                if not self._is_stale_locked(sid, gen):
                    self._pending.discard(sid)
            try:
                on_done(sid, name, err, stale, gen)
            except TypeError:
                try:
                    on_done(sid, name, err, stale)
                except Exception as e:
                    log(f"pin callback fail: {e}")
            except Exception as e:
                log(f"pin callback fail: {e}")
            self._fill_deferred()


def apply_pin_result(st, sid, saved_file):
    """主线程回填离线副本文件名，已取消收藏时忽略。"""
    if not isinstance(st, dict) or not sid or not saved_file:
        return False
    favs = st.get("favorites")
    if not isinstance(favs, list) or sid not in favs:
        return False
    meta = st.setdefault("fav_meta", {})
    if not isinstance(meta, dict):
        meta = st["fav_meta"] = {}
    entry = meta.get(sid)
    if not isinstance(entry, dict):
        entry = meta[sid] = {}
    entry["saved_file"] = str(saved_file)
    proof = verified_provenance(getattr(saved_file, "provenance", None))
    fp = valid_fingerprint(getattr(saved_file, "fingerprint", None))
    entry.pop("favorite_fingerprint", None)
    if proof and fp:
        entry.update(proof)
        entry["favorite_fingerprint"] = fp
    normalize_settings(st, raw=st)
    return True
