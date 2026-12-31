# -*- coding: utf-8 -*-
"""按组壁纸历史、按屏回退、成品归属登记与保守清理。"""
import hashlib
import json
import os
import threading
import time

from wp_const import DATA_DIR, atomic_write
from wp_net import log
from wp_provenance import verified_provenance
import wp_wall

HIST_MAX = 20
CLEANUP_KEEP = 40
_REG_NAME = "generated_walls.json"
_REG_LOCK = threading.RLock()
_HIST_LOCK = threading.RLock()
LAST_RESTORE_FAIL = []
_SNAP_KEYS = ("path", "existed", "ours", "sha256", "size")


def restore_incomplete():
    """最近一次 restore 是否仍有失败屏。"""
    try:
        return bool(LAST_RESTORE_FAIL)
    except Exception:
        return False


def _registry_path():
    return os.path.join(DATA_DIR, _REG_NAME)


def _norm(path):
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.abspath(path))
    except Exception:
        return ""


def _real(path):
    try:
        return os.path.normcase(os.path.realpath(path))
    except Exception:
        return _norm(path)


def _is_remote_ref(path):
    if not path or not isinstance(path, str):
        return False
    s = path.strip()
    if s.lower().startswith(("http://", "https://", "ftp://", "data:", "file:")):
        return True
    return "://" in s


def _inside_dir(directory, path):
    if not directory or not path or _is_remote_ref(path):
        return False
    root = _real(directory)
    target = _real(path)
    if not root or not target:
        return False
    try:
        return os.path.commonpath([root, target]) == root
    except ValueError:
        return False


def file_fingerprint(path):
    """计算文件内容指纹（size + sha256）。"""
    if not path or not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    size = 0
    try:
        with open(path, "rb") as f:
            while True:
                chunk = f.read(1 << 16)
                if not chunk:
                    break
                size += len(chunk)
                h.update(chunk)
        return {"size": size, "sha256": h.hexdigest()}
    except OSError:
        return None


def _load_registry():
    p = _registry_path()
    if not os.path.exists(p):
        return {}
    if not os.path.isfile(p):
        return None
    data = None
    for i in range(3):
        try:
            with open(p, encoding="utf-8") as f:
                data = json.load(f)
            break
        except FileNotFoundError:
            return {}
        except PermissionError as e:
            if i == 2:
                log(f"generated registry load fail: {e}")
                return None
            time.sleep(0.05 * (i + 1))
        except Exception as e:
            log(f"generated registry load fail: {e}")
            return None
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, dict):
        log("generated registry load fail: files 字段不是对象")
        return None
    out = {}
    for k, v in files.items():
        if not isinstance(k, str) or not k or not isinstance(v, dict):
            continue
        path = v.get("path")
        sha = v.get("sha256")
        size = v.get("size")
        ts = v.get("ts", 0)
        if not isinstance(path, str) or not path or _norm(k) != _norm(path):
            continue
        if not isinstance(sha, str) or not sha:
            continue
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            continue
        if ts is None:
            ts = 0
        if isinstance(ts, bool) or not isinstance(ts, (int, float)):
            continue
        out[_norm(k)] = {"path": path, "size": size, "sha256": sha, "ts": ts,
                         **verified_provenance(v)}
    return out


def _save_registry(reg):
    payload = {"files": {}}
    for k, v in (reg or {}).items():
        payload["files"][v.get("path") or k] = {
            "path": v.get("path") or k,
            "size": v.get("size"),
            "sha256": v.get("sha256"),
            "ts": v.get("ts") or 0,
            **verified_provenance(v),
        }
    raw = json.dumps(payload, ensure_ascii=False, indent=0)
    with atomic_write(_registry_path(), "w", encoding="utf-8") as f:
        f.write(raw)


def _entry_matches(path, rec):
    fp = file_fingerprint(path)
    if not fp or not rec:
        return False
    return fp.get("sha256") == rec.get("sha256") and fp.get("size") == rec.get("size")


def snapshot_target(path):
    """写入成品前采集目标状态快照，供 register_generated 校验归属。"""
    ap = os.path.abspath(path) if path else ""
    existed = bool(ap and os.path.isfile(ap))
    ours = False
    with _REG_LOCK:
        if existed:
            reg = _load_registry()
            rec = reg.get(_norm(ap)) if isinstance(reg, dict) else None
            ours = bool(rec and _entry_matches(ap, rec))
    fp = file_fingerprint(ap) if existed else None
    return {
        "path": ap,
        "existed": existed,
        "ours": ours,
        "sha256": (fp or {}).get("sha256"),
        "size": (fp or {}).get("size"),
    }


def can_overwrite_generated(path):
    """目标不存在，或仍为已登记且指纹匹配的产物时允许覆盖。"""
    if not path:
        return False
    if not os.path.exists(path):
        return True
    if not os.path.isfile(path):
        return False
    with _REG_LOCK:
        reg = _load_registry()
        rec = reg.get(_norm(path)) if isinstance(reg, dict) else None
        return bool(rec and _entry_matches(path, rec))


def _snapshot_complete(snapshot, path):
    if not isinstance(snapshot, dict) or any(k not in snapshot for k in _SNAP_KEYS):
        return False
    if not isinstance(snapshot.get("path"), str) or not snapshot.get("path"):
        return False
    if _norm(snapshot.get("path")) != _norm(path):
        return False
    if not isinstance(snapshot.get("existed"), bool) or not isinstance(snapshot.get("ours"), bool):
        return False
    existed = snapshot["existed"]
    sha = snapshot.get("sha256")
    size = snapshot.get("size")
    if existed:
        if not isinstance(sha, str) or not sha:
            return False
        if isinstance(size, bool) or not isinstance(size, int) or size < 0:
            return False
    else:
        if sha is not None or size is not None or snapshot.get("ours"):
            return False
    return True


def register_generated(path, snapshot=None, *, provenance=None):
    """核验写前快照并登记本程序生成的成品，不认领既有用户文件。"""
    if not path or not os.path.isfile(path):
        return False
    ap = os.path.abspath(path)
    fp = file_fingerprint(ap)
    if not fp:
        return False
    with _REG_LOCK:
        reg = _load_registry()
        if reg is None:
            log("register_generated skipped: 成品登记表暂不可读，拒绝覆盖")
            return False
        key = _norm(ap)
        prev = reg.get(key)
        if snapshot is None:
            if prev and _entry_matches(ap, prev):
                prev = dict(prev)
                prev.update(fp)
                prev["path"] = ap
                prev["ts"] = time.time()
                prev.update(verified_provenance(provenance))
                reg[key] = prev
                _save_registry(reg)
                return True
            return False
        if not _snapshot_complete(snapshot, ap):
            return False
        existed = snapshot["existed"]
        ours = snapshot["ours"]
        if existed and not ours:
            return False
        if existed and ours:
            if (not prev or prev.get("sha256") != snapshot.get("sha256")
                    or prev.get("size") != snapshot.get("size")):
                return False
        reg[key] = {
            "path": ap,
            "size": fp["size"],
            "sha256": fp["sha256"],
            "ts": time.time(),
            **verified_provenance(provenance),
        }
        _save_registry(reg)
        return True


def registered_files():
    with _REG_LOCK:
        reg = _load_registry()
        return {k: dict(v) for k, v in (reg or {}).items()}


def _ensure_hist(st):
    if not isinstance(st, dict):
        raise TypeError("settings 必须是 dict")
    hist = st.get("wall_history")
    if not isinstance(hist, list):
        hist = []
        st["wall_history"] = hist
    return hist


def _clean_screens(screens):
    out = {}
    if not isinstance(screens, dict):
        return out
    for k, v in screens.items():
        if k is not None and isinstance(v, str) and v:
            out[str(k)] = v
    return out


def record(st, path, label, sid, screens, *, provenance=None):
    """写入一组内存历史（最多保留 20 组，不落盘）。"""
    with _HIST_LOCK:
        hist = _ensure_hist(st)
        p = os.path.abspath(path) if path else ""
        scr = _clean_screens(screens)
        entry = {
            "path": p,
            "label": label or (os.path.basename(p) if p else ""),
            "ts": time.time(),
            "sid": sid or "",
            "screens": scr,
            **verified_provenance(provenance),
        }
        if hist:
            last = hist[-1] if isinstance(hist[-1], dict) else {}
            same_path = last.get("path") == p
            same_screens = _clean_screens(last.get("screens")) == scr
            if same_path and (same_screens or not scr):
                last["label"] = entry["label"] or last.get("label", "")
                if sid:
                    last["sid"] = sid
                if scr:
                    last["screens"] = scr
                last["ts"] = entry["ts"]
                last.update(verified_provenance(provenance))
                return entry
        hist.append(entry)
        del hist[:-HIST_MAX]
        return entry


def history_for_gui(st):
    """返回旧到新排序的标准化历史列表。"""
    hist = st.get("wall_history") if isinstance(st, dict) else None
    if not isinstance(hist, list):
        return []
    out = []
    for e in hist:
        if not isinstance(e, dict):
            continue
        path = e.get("path") or ""
        out.append({
            "path": path,
            "label": e.get("label") or (os.path.basename(path) if path else ""),
            "ts": e.get("ts") or 0,
            "sid": e.get("sid") or "",
            "screens": _clean_screens(e.get("screens")),
            **verified_provenance(e),
        })
    return out


def _current_monitors():
    try:
        ms = wp_wall.list_monitors()
    except Exception:
        ms = []
    return ms or []


def _note_join(parts):
    return "".join(p for p in parts if p)


def restore(entry):
    """按屏恢复一组历史，返回中文提示后缀；整组不可恢复时抛异常。"""
    if not isinstance(entry, dict):
        raise ValueError("历史条目无效，无法回退")
    screens = _clean_screens(entry.get("screens"))
    path = entry.get("path") or ""
    monitors = _current_monitors()
    current_ids = [m.get("id") for m in monitors if m.get("id")]

    missing_img = 0
    missing_mon = 0
    degraded = 0
    apply_map = {}

    if screens:
        fallback = path if path and os.path.isfile(path) else ""
        if not fallback:
            for sp in screens.values():
                if sp and os.path.isfile(sp):
                    fallback = sp
                    break
        for mid, sp in screens.items():
            if current_ids and mid not in current_ids:
                missing_mon += 1
                continue
            if sp and os.path.isfile(sp):
                apply_map[mid] = os.path.abspath(sp)
                continue
            missing_img += 1
            if fallback:
                apply_map[mid] = os.path.abspath(fallback)
                degraded += 1
        extra = 0
        for mid in current_ids:
            if mid not in screens and mid not in apply_map:
                extra += 1
                if fallback:
                    apply_map[mid] = os.path.abspath(fallback)
        if not apply_map:
            if path and os.path.isfile(path):
                apply_map = {mid: os.path.abspath(path) for mid in current_ids} or {
                    "": os.path.abspath(path)
                }
                missing_img = 0
                degraded = 0
            else:
                raise RuntimeError("历史图片均已缺失，无法回退")
    else:
        if not path or not os.path.isfile(path):
            raise RuntimeError("历史图片已缺失，无法回退")
        ap = os.path.abspath(path)
        apply_map = {mid: ap for mid in current_ids} if current_ids else {"": ap}
        extra = 0
        degraded = 0

    global LAST_RESTORE_FAIL
    LAST_RESTORE_FAIL = []
    with wp_wall._SET_LOCK:
        wp_wall.LAST_PARTIAL_FAIL = []
        if list(apply_map.keys()) == [""] or not current_ids:
            ok = wp_wall.set_wallpaper_smart(next(iter(apply_map.values())))
            if not ok:
                raise RuntimeError("回退失败：系统未能设置壁纸")
        else:
            n = wp_wall.set_wallpaper_per_monitor(apply_map)
            failed = list(wp_wall.LAST_PARTIAL_FAIL or [])
            if n <= 0:
                fallback = path if path and os.path.isfile(path) else next(iter(apply_map.values()))
                wp_wall.LAST_PARTIAL_FAIL = []
                ok = wp_wall.set_wallpaper_smart(fallback)
                if not ok:
                    raise RuntimeError("回退失败：所有显示器均未能恢复")
                still = list(wp_wall.LAST_PARTIAL_FAIL or [])
                if still:
                    LAST_RESTORE_FAIL = still
            elif n < len(apply_map) or failed:
                if not failed:
                    failed = list(apply_map)
                retry_src = path if path and os.path.isfile(path) else None
                if not retry_src:
                    for sp in apply_map.values():
                        if sp and os.path.isfile(sp):
                            retry_src = sp
                            break
                still = list(failed)
                if retry_src:
                    retry = {mid: os.path.abspath(retry_src) for mid in failed}
                    m2 = wp_wall.set_wallpaper_per_monitor(retry)
                    still = [mid for mid in failed if mid in (wp_wall.LAST_PARTIAL_FAIL or [])]
                    if m2 < len(failed) and not still:
                        still = list(failed)
                    wp_wall.LAST_PARTIAL_FAIL = still
                LAST_RESTORE_FAIL = list(still)

    parts = []
    if missing_mon:
        parts.append(f"（缺少 {missing_mon} 块历史显示器，已跳过）")
    if degraded:
        parts.append(f"（缺少 {degraded} 张历史图片，已降级）")
    elif missing_img:
        parts.append(f"（缺少 {missing_img} 张历史图片，未能降级）")
    if screens and extra:
        parts.append(f"（新增 {extra} 块显示器，已套用本组主图）")
    parts.append(wp_wall.partial_fail_note())
    return _note_join(parts)


def _entry_files_exist(entry):
    if not isinstance(entry, dict):
        return False
    screens = _clean_screens(entry.get("screens"))
    if screens and any(p and os.path.isfile(p) for p in screens.values()):
        return True
    p = entry.get("path") or ""
    return bool(p and os.path.isfile(p))


def undo(st):
    """回退至上一组可恢复历史，成功才截断历史栈。"""
    with _HIST_LOCK:
        hist = _ensure_hist(st)
        snapshot = [dict(e) if isinstance(e, dict) else e for e in hist]
        if len(hist) < 2:
            raise RuntimeError("没有更早的壁纸可回退")
        skipped = 0
        prev = None
        prev_idx = None
        for i in range(len(hist) - 2, -1, -1):
            e = hist[i]
            if _entry_files_exist(e):
                prev = e
                prev_idx = i
                break
            skipped += 1
        if prev is None:
            raise RuntimeError("更早的壁纸文件已被清理，无法回退")
        try:
            note = restore(prev)
        except Exception:
            st["wall_history"] = snapshot
            raise
        if restore_incomplete():
            st["wall_history"] = snapshot
            raise RuntimeError("部分显示器未能恢复，可重试")
        del hist[prev_idx + 1:]
        extra = f"（跳过了 {skipped} 张已被清理的）" if skipped else ""
        return extra + (note or "")


def restore_group(st, entry):
    """按组恢复指定历史，成功才截断该组之后的历史栈。"""
    with _HIST_LOCK:
        hist = _ensure_hist(st)
        snapshot = [dict(e) if isinstance(e, dict) else e for e in hist]
        try:
            note = restore(entry)
        except Exception:
            st["wall_history"] = snapshot
            raise
        if restore_incomplete():
            st["wall_history"] = snapshot
            raise RuntimeError("部分显示器未能恢复，可重试")
        idx = None
        path = (entry or {}).get("path") if isinstance(entry, dict) else None
        ts = (entry or {}).get("ts") if isinstance(entry, dict) else None
        for i, e in enumerate(hist):
            if isinstance(e, dict) and e.get("path") == path and (e.get("ts") or 0) == (ts or 0):
                idx = i
                break
        if idx is not None:
            del hist[idx + 1:]
        elif isinstance(entry, dict):
            record(st, entry.get("path"), entry.get("label"),
                   entry.get("sid"), entry.get("screens") or {})
        return note or ""


def _collect_refs(st, wall_dir):
    refs = set()

    def add(p):
        if not p or not isinstance(p, str) or _is_remote_ref(p):
            return
        cand = p if os.path.isabs(p) else os.path.join(wall_dir, p)
        if not _is_remote_ref(cand) and _inside_dir(wall_dir, cand):
            refs.add(_real(cand))

    if not isinstance(st, dict):
        return refs
    hist = st.get("wall_history")
    if isinstance(hist, list):
        for e in hist:
            if not isinstance(e, dict):
                continue
            add(e.get("path"))
            screens = e.get("screens")
            if isinstance(screens, dict):
                for v in screens.values():
                    add(v)
    meta = st.get("fav_meta")
    if isinstance(meta, dict):
        for info in meta.values():
            if not isinstance(info, dict):
                continue
            for key in ("full", "wall", "thumb", "saved_file", "path"):
                add(info.get(key))
            screens = info.get("screens")
            if isinstance(screens, dict):
                for v in screens.values():
                    add(v)
    return refs


def cleanup(wall_dir, st, keep=CLEANUP_KEEP):
    """清理超额且未被历史/收藏引用的已登记成品（删前核验内容指纹）。"""
    if not wall_dir or not os.path.isdir(wall_dir):
        return []
    try:
        keep = int(keep)
    except Exception:
        keep = CLEANUP_KEEP
    if keep < 0:
        keep = CLEANUP_KEEP

    deleted = []
    with wp_wall._SET_LOCK:
        with _REG_LOCK:
            refs = _collect_refs(st, wall_dir)
            reg = _load_registry()
            if reg is None:
                log("cleanup skipped: 成品登记表暂不可读，中止清理与写回")
                return []
            pending = []
            stale_keys = []
            dirty = False
            for key, rec in list(reg.items()):
                path = rec.get("path") or key
                if not _inside_dir(wall_dir, path):
                    continue
                if not os.path.isfile(path):
                    stale_keys.append(key)
                    continue
                if _real(path) in refs:
                    continue
                try:
                    mtime = os.path.getmtime(path)
                except OSError:
                    mtime = 0
                pending.append((mtime, path, key))
            for key in stale_keys:
                reg.pop(key, None)
                dirty = True
            pending.sort(key=lambda x: x[0])
            locked_kept = 0
            while len(pending) + locked_kept > keep and pending:
                _mt, path, key = pending.pop(0)
                rec = reg.get(key)
                if not rec or not _inside_dir(wall_dir, path) or not os.path.isfile(path):
                    reg.pop(key, None)
                    dirty = True
                    continue
                if not _entry_matches(path, rec):
                    reg.pop(key, None)
                    dirty = True
                    continue
                try:
                    os.remove(path)
                    deleted.append(path)
                    reg.pop(key, None)
                    dirty = True
                except OSError as e:
                    log(f"cleanup remove fail {path}: {e}")
                    locked_kept += 1
            if dirty:
                _save_registry(reg)
    return deleted
