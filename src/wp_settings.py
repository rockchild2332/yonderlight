# -*- coding: utf-8 -*-
"""settings.json 读写（线程安全落盘、坏档保护、.bak 恢复与只读快照缓存）。"""
import copy
import json
import os
import re
import shutil
import time

from wp_const import (
    DATA_DIR,
    SETTINGS_FILE,
    SETTINGS_LOCK,
    WALL_DIR_DEFAULT,
    atomic_write,
)
from wp_net import log

BACKUP_FILE = SETTINGS_FILE + ".bak"
LIBRARY_STATE_FILE = os.path.join(DATA_DIR, "library_state.json")
LIBRARY_BACKUP_FILE = LIBRARY_STATE_FILE + ".bak"
COLD_STATE_KEYS = (
    "favorites", "fav_meta", "hidden_sids", "item_tags",
    "wall_history", "seen", "search_history",
)
UI_SCHEMES = ("parchment", "vinyl")
UI_LANG_MODES = ("auto", "zh", "en")
FAV_PREFIXES = ("w", "l")
_RE_FAV_SID = re.compile(r"^[a-z][A-Za-z0-9_.\-]{0,63}\Z")

_SAVE_BLOCKED = False
_CORRUPT_HOLD = False
_CORRUPT_PRESERVED = False
_RECOVERY_ARMED = False
_MAIN_CORRUPT = False
_LOAD_SOURCE = "defaults"
_BAK_WRITE_FAILED = False
_PRESERVED_COPIES = []

_SNAPSHOT_CACHE = None
_SNAPSHOT_KEY = None
_COLD_SNAPSHOT_CACHE = None
_COLD_SNAPSHOT_KEY = None
_LAST_COLD_SIG = None

ROTATION_MODES = ("online", "favorites", "local", "mixed", "schedule")
_SAVED_FILE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_TAG_MAX_LEN = 32
_TAGS_PER_SID = 16


def is_valid_fav_sid(sid):
    """校验 sid 整串形态与前缀白名单，拒绝 .. 与非法字符。"""
    sid = str(sid)
    if not _RE_FAV_SID.match(sid) or ".." in sid:
        return False
    if sid.startswith("w"):
        return bool(re.fullmatch(r"w[1-9][0-9]{0,12}", sid))
    return sid.startswith("l") and len(sid) > 1 and "l" in FAV_PREFIXES


def _default_settings():
    return {
        "favorites": [], "fav_meta": {}, "interval_min": 60, "auto_rotate": False,
        "tab": "mix", "net_mode": "auto", "last_rotate": 0, "last_query": "",
        "next_rotate_attempt": 0,
        "wall_history": [], "wall_dir": WALL_DIR_DEFAULT, "theme_mode": "light",
        "local_dir": "", "theme_sched_on": False,
        "startup_show": False,
        "theme_sched_rules": [],
        "sources": {},
        "rotation_mode": "online",
        "hidden_sids": [],
        "item_tags": {},
        "ui_scheme": "parchment",
        "ui_lang": "auto",
        "win_geom": None,
    }


def _resolve_cold_paths():
    """推导冷数据档路径；若测试将 SETTINGS_FILE 切到临时目录则自动跟随。"""
    s_dir = os.path.dirname(os.path.abspath(SETTINGS_FILE))
    c_dir = os.path.dirname(os.path.abspath(LIBRARY_STATE_FILE))
    if c_dir != s_dir:
        cold = os.path.join(s_dir, "library_state.json")
        return cold, cold + ".bak"
    return LIBRARY_STATE_FILE, LIBRARY_BACKUP_FILE


def _cold_stat_key(cold_path, cold_bak):
    """生成冷档与备份文件的 stat 指纹，用于热档重读时免重复读盘。"""
    p_abs = os.path.abspath(cold_path)
    b_abs = os.path.abspath(cold_bak)
    return (
        p_abs, os.path.exists(cold_path), _stat_sig(cold_path),
        b_abs, os.path.exists(cold_bak), _stat_sig(cold_bak),
    )


def _read_cold_state(cold_path, cold_bak):
    """读取冷数据档并返回 (cold_dict, cold_status)，占用/损坏态绝不写入缓存。"""
    global _COLD_SNAPSHOT_CACHE, _COLD_SNAPSHOT_KEY
    ckey = _cold_stat_key(cold_path, cold_bak)
    if _COLD_SNAPSHOT_CACHE is not None and _COLD_SNAPSHOT_KEY == ckey:
        return copy.deepcopy(_COLD_SNAPSHOT_CACHE), "cached"
    main_exists = os.path.exists(cold_path)
    bak_exists = os.path.exists(cold_bak)
    if not main_exists and not bak_exists:
        _COLD_SNAPSHOT_CACHE = {}
        _COLD_SNAPSHOT_KEY = ckey
        return {}, "missing"
    if main_exists:
        try:
            d = _read_settings_json(cold_path)
            if isinstance(d, dict):
                _COLD_SNAPSHOT_CACHE = copy.deepcopy(d)
                _COLD_SNAPSHOT_KEY = ckey
                return d, "main"
        except Exception as e:
            log(f"library_state load fail ({os.path.basename(cold_path)}): {e}")
            if _is_occupied_error(e):
                return {}, "occupied"
    if bak_exists:
        try:
            d = _read_settings_json(cold_bak)
            if isinstance(d, dict):
                _COLD_SNAPSHOT_CACHE = copy.deepcopy(d)
                _COLD_SNAPSHOT_KEY = ckey
                return d, "backup"
        except Exception as e:
            log(f"library_state load fail ({os.path.basename(cold_bak)}): {e}")
            if _is_occupied_error(e):
                return {}, "occupied"
    return {}, "corrupt"


def _stat_sig(path):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _settings_stat_key():
    cold_path, cold_bak = _resolve_cold_paths()
    return (
        SETTINGS_FILE,
        BACKUP_FILE,
        cold_path,
        cold_bak,
        _stat_sig(SETTINGS_FILE),
        _stat_sig(BACKUP_FILE),
        _stat_sig(cold_path),
        _stat_sig(cold_bak),
        tuple(FAV_PREFIXES),
    )


def _store_snapshot_unlocked(data, key):
    global _SNAPSHOT_CACHE, _SNAPSHOT_KEY
    _SNAPSHOT_CACHE = copy.deepcopy(data)
    _SNAPSHOT_KEY = key


def _read_settings_json(path):
    for _i in range(3):
        try:
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            break
        except PermissionError:
            if _i == 2:
                raise
            time.sleep(0.3)
    if not isinstance(d, dict):
        raise ValueError(f"settings 根不是对象：{type(d).__name__}")
    return d


def _as_bool(v, default=False):
    if isinstance(v, bool):
        return v
    if v in (1, "1", "true", "True", "yes", "on"):
        return True
    if v in (0, "0", "false", "False", "no", "off", None, ""):
        return False
    return default


def _as_finite_ts(v, default=0.0):
    try:
        if isinstance(v, bool):
            return default
        f = float(v)
    except (TypeError, ValueError):
        return default
    if f != f or f == float("inf") or f == float("-inf") or f < 0:
        return default
    return f


def _as_int(v, default, lo=None, hi=None):
    try:
        if isinstance(v, bool):
            return default
        n = int(v)
    except (TypeError, ValueError):
        return default
    if lo is not None and n < lo:
        n = lo
    if hi is not None and n > hi:
        n = hi
    return n


def safe_saved_file(sid, name):
    """校验收藏离线副本文件名：仅接受与 sid 同名的纯文件名。"""
    if not is_valid_fav_sid(sid) or not isinstance(name, str):
        return ""
    raw = name.strip()
    if not raw:
        return ""
    base = os.path.basename(raw.replace("\\", "/"))
    if base != raw or "/" in raw or "\\" in raw or ":" in raw:
        return ""
    stem, ext = os.path.splitext(base)
    if stem != str(sid) or ext.lower() not in _SAVED_FILE_EXTS or ".." in base:
        return ""
    return base


def _normalize_tag(tag):
    if not isinstance(tag, (str, int, float)) or isinstance(tag, bool):
        return ""
    t = str(tag).strip()
    if not t or len(t) > _TAG_MAX_LEN or any(ord(ch) < 32 for ch in t):
        return ""
    return t


def _normalize_tag_list(val):
    if isinstance(val, str):
        val = [val]
    if not isinstance(val, (list, tuple)):
        return []
    out, seen = [], set()
    for item in val:
        t = _normalize_tag(item)
        if not t:
            continue
        key = t.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
        if len(out) >= _TAGS_PER_SID:
            break
    return out


def _normalize_fav_meta_entry(sid, meta):
    if not isinstance(meta, dict):
        log(f"fav_meta[{sid}] 类型非法（{type(meta).__name__}），已回落空对象")
        meta = {}
    else:
        meta = dict(meta)
    if "at" in meta:
        ts = _as_finite_ts(meta.get("at"), default=None)
        if ts is None or ts == 0.0:
            meta.pop("at", None)
        else:
            meta["at"] = ts
    for dim in ("w", "h"):
        if dim in meta:
            meta[dim] = _as_int(meta.get(dim), 0, lo=0, hi=100000)
    saved = safe_saved_file(sid, meta.get("saved_file", ""))
    if saved:
        meta["saved_file"] = saved
    else:
        meta.pop("saved_file", None)
    return meta


def _normalize_history(hist):
    out = []
    if not isinstance(hist, list):
        return out
    for entry in hist:
        if not isinstance(entry, dict):
            continue
        item = dict(entry)
        if not is_valid_fav_sid(item.get("sid")):
            continue
        path = item.get("path", "")
        item["path"] = path if isinstance(path, str) else ""
        label = item.get("label", "")
        item["label"] = label if isinstance(label, str) else str(label or "")
        if "ts" in item:
            item["ts"] = _as_finite_ts(item.get("ts"), 0.0)
        screens = item.get("screens")
        if screens is not None and not isinstance(screens, dict):
            item.pop("screens", None)
        out.append(item)
    return out[-20:]


def _normalize_win_geom(val):
    """归一化主窗口位置/尺寸/最大化记忆（非法值回落 None）。"""
    if not isinstance(val, dict):
        return None
    w = _as_int(val.get("w"), 0, lo=0, hi=16384)
    h = _as_int(val.get("h"), 0, lo=0, hi=16384)
    if w < 320 or h < 240:
        return None
    rx, ry = val.get("x"), val.get("y")
    if isinstance(rx, bool) or isinstance(ry, bool):
        return None
    try:
        x = max(-32768, min(32768, int(rx)))
        y = max(-32768, min(32768, int(ry)))
    except (TypeError, ValueError):
        return None
    return {"w": w, "h": h, "x": x, "y": y, "maxed": _as_bool(val.get("maxed"), False)}


def _normalize_sched_rules(rules):
    out = []
    if not isinstance(rules, list):
        return out
    for r in rules:
        if not isinstance(r, dict):
            continue
        item = dict(r)
        try:
            item["from"] = int(r.get("from", 0))
            item["to"] = int(r.get("to", 0))
        except (TypeError, ValueError) as e:
            log(f"theme_sched_rules 脏规则已跳过: {e}")
            continue
        q = r.get("query", "")
        item["query"] = q.strip() if isinstance(q, str) else str(q or "").strip()
        out.append(item)
    return out


def _corrupt_sidecar(path):
    dst = path + ".corrupt"
    n = 1
    while os.path.exists(dst):
        dst = path + f".corrupt.{n}"
        n += 1
    return dst


def _is_corrupt_json_file(path):
    """判断已存在配置文件是否损坏（无法解析为合法 JSON 对象）。"""
    if not os.path.isfile(path):
        return False
    try:
        _read_settings_json(path)
        return False
    except Exception:
        return True


def preserve_corrupt_settings():
    """复制当前冷热坏档为 .corrupt 副本，同一轮保护只复制一次。"""
    global _CORRUPT_PRESERVED, _PRESERVED_COPIES
    if _CORRUPT_PRESERVED and _PRESERVED_COPIES:
        return list(_PRESERVED_COPIES)
    cold_path, cold_bak = _resolve_cold_paths()
    targets = [SETTINGS_FILE, BACKUP_FILE]
    for cp in (cold_path, cold_bak):
        if _is_corrupt_json_file(cp):
            targets.append(cp)
    copies = []
    for src in targets:
        if not os.path.isfile(src):
            continue
        dst = _corrupt_sidecar(src)
        try:
            shutil.copy2(src, dst)
        except OSError:
            for done in copies:
                try:
                    os.remove(done)
                except OSError:
                    pass
            raise
        copies.append(dst)
    _PRESERVED_COPIES = list(copies)
    if copies:
        _CORRUPT_PRESERVED = True
    return copies


def _is_occupied_error(exc):
    if isinstance(exc, FileNotFoundError):
        return False
    return isinstance(exc, (PermissionError, OSError))


def settings_write_status():
    """返回 (是否禁止写盘, 原因: ''/'occupied'/'corrupt')。"""
    if _SAVE_BLOCKED:
        return True, "occupied"
    if _CORRUPT_HOLD:
        return True, "corrupt"
    return False, ""


def settings_load_status():
    """返回加载来源: main / backup / defaults / corrupt / occupied。"""
    return _LOAD_SOURCE


def settings_backup_warning():
    if _BAK_WRITE_FAILED:
        return "主档已保存，但备份更新失败"
    return ""


def allow_settings_write_after_backup():
    """在保留坏档副本后武装一次性重建授权（占用态不可解开）。"""
    global _RECOVERY_ARMED
    with SETTINGS_LOCK:
        if _SAVE_BLOCKED:
            log("settings recovery refused: 主档仍处于占用保护态")
            return False
        if not _CORRUPT_HOLD:
            log("settings recovery refused: 当前不是双档损坏态")
            return False
        try:
            copies = preserve_corrupt_settings()
        except OSError as e:
            log(f"settings recovery refused: 坏档副本保留失败 {e}")
            return False
        cold_path, cold_bak = _resolve_cold_paths()
        any_cfg_exists = any(
            os.path.isfile(p) for p in (SETTINGS_FILE, BACKUP_FILE, cold_path, cold_bak)
        )
        if not copies and any_cfg_exists:
            log("settings recovery refused: 坏档副本未能保留")
            return False
        _RECOVERY_ARMED = True
        log(f"settings recovery armed after preserving corrupt copies: {copies}")
        return True


def rebuild_settings_after_backup(s):
    """用户确认保留坏档后的唯一重建写盘入口。"""
    global _RECOVERY_ARMED
    if not allow_settings_write_after_backup():
        return False
    try:
        ok = save_settings(s, recover=True)
    except Exception as e:
        log(f"settings rebuild failed: {e}")
        ok = False
    if not ok:
        with SETTINGS_LOCK:
            _RECOVERY_ARMED = False
        log("settings rebuild failed: 保护已恢复，可重试")
    return ok


def normalize_settings(s, raw=None):
    """就地归一化设置字段并保留未知键。"""
    raw = raw if isinstance(raw, dict) else {}
    for _k, _def in (("favorites", []), ("fav_meta", {}),
                     ("wall_history", []), ("theme_sched_rules", []),
                     ("sources", {}), ("seen", []),
                     ("hidden_sids", []), ("item_tags", {})):
        if not isinstance(s.get(_k), type(_def)):
            log(f"settings 字段 {_k} 类型非法（{type(s.get(_k)).__name__}），已回落默认值")
            s[_k] = list(_def) if isinstance(_def, list) else dict(_def)
    if isinstance(s.get("seen"), list):
        s["seen"] = [x for x in s["seen"] if isinstance(x, str) and is_valid_fav_sid(x)][:400]
    if isinstance(s.get("favorites"), list):
        cleaned, seen_sid, removed = [], set(), []
        for x in s["favorites"]:
            if not isinstance(x, str) or not is_valid_fav_sid(x):
                removed.append(x)
                continue
            if x in seen_sid:
                continue
            seen_sid.add(x)
            cleaned.append(x)
        if removed:
            log(f"favorites 清理非法 sid: {removed}")
        s["favorites"] = cleaned
    if isinstance(s.get("fav_meta"), dict):
        s["fav_meta"] = {k: _normalize_fav_meta_entry(k, v)
                         for k, v in s["fav_meta"].items()
                         if is_valid_fav_sid(k)}
    hidden, seen_h = [], set()
    for x in s.get("hidden_sids") or []:
        if isinstance(x, str) and is_valid_fav_sid(x) and x not in seen_h:
            seen_h.add(x)
            hidden.append(x)
    s["hidden_sids"] = hidden
    tags = {}
    if isinstance(s.get("item_tags"), dict):
        for k, v in s["item_tags"].items():
            if not is_valid_fav_sid(k):
                continue
            lst = _normalize_tag_list(v)
            if lst:
                tags[str(k)] = lst
    s["item_tags"] = tags
    s["wall_history"] = _normalize_history(s.get("wall_history"))
    s["theme_sched_rules"] = _normalize_sched_rules(s.get("theme_sched_rules"))
    s["interval_min"] = _as_int(s.get("interval_min"), 60, lo=1, hi=24 * 60)
    s["auto_rotate"] = _as_bool(s.get("auto_rotate"), False)
    s["startup_show"] = _as_bool(s.get("startup_show"), False)
    s["last_rotate"] = _as_finite_ts(s.get("last_rotate"), 0.0)
    if not isinstance(s.get("last_query"), str):
        s["last_query"] = "" if s.get("last_query") is None else str(s.get("last_query"))
    if not isinstance(s.get("tab"), str) or not s.get("tab"):
        s["tab"] = "mix"
    if not isinstance(s.get("net_mode"), str) or not s.get("net_mode"):
        s["net_mode"] = "auto"
    if not isinstance(s.get("wall_dir"), str) or not s.get("wall_dir"):
        s["wall_dir"] = WALL_DIR_DEFAULT
    if not isinstance(s.get("local_dir"), str):
        s["local_dir"] = ""
    raw_tm = str(s.get("theme_mode") or "").strip().lower()
    raw_sc = str(raw.get("ui_scheme") or s.get("ui_scheme") or "").strip().lower()
    if raw_tm in ("dark", "graphite", "vinyl", "vinyl_dark"):
        s["theme_mode"] = "dark"
    elif raw_tm not in ("light", "parchment", "parchment_light") and raw_sc == "vinyl":
        s["theme_mode"] = "dark"
    else:
        s["theme_mode"] = "light"
    s["ui_scheme"] = "vinyl" if s["theme_mode"] == "dark" else "parchment"
    raw_lang = s.get("ui_lang")
    lang_norm = raw_lang.strip().lower() if isinstance(raw_lang, str) else ""
    s["ui_lang"] = lang_norm if lang_norm in UI_LANG_MODES else "auto"
    # Public profile never retains provider credentials or legacy settings.
    s["sources"] = {}
    for key in ("source_on", "source_weights"):
        current = s.get(key)
        s[key] = {k: v for k, v in current.items() if k in FAV_PREFIXES} if isinstance(current, dict) else {}
    mode = s.get("rotation_mode")
    sched_on = _as_bool(s.get("theme_sched_on"), False)
    if "rotation_mode" not in raw or mode not in ROTATION_MODES:
        mode = "schedule" if sched_on else "online"
    s["rotation_mode"] = mode
    s["theme_sched_on"] = (mode == "schedule")
    s["win_geom"] = _normalize_win_geom(s.get("win_geom"))
    return s


def _merge_hot_cold(s, d, cold_d, hot_src=None, cold_src=None):
    """合并热档与冷档：先热后冷（冷档权威）；仅当外部覆写含冷键的更新热档时保留其冷键。"""
    if isinstance(d, dict):
        s.update(d)
    hot_sig = _stat_sig(hot_src) if hot_src else None
    cold_sig = _stat_sig(cold_src) if cold_d and cold_src else None
    ext_hot_override = (
        isinstance(d, dict)
        and hot_sig is not None
        and cold_sig is not None
        and hot_sig[0] > cold_sig[0]
    )
    for k in COLD_STATE_KEYS:
        if k in cold_d:
            if ext_hot_override and k in d:
                continue
            s[k] = cold_d[k]


def read_settings_snapshot():
    """高频只读快照缓存，按 stat 指纹命中，不触碰主流程恢复状态位。"""
    with SETTINGS_LOCK:
        key = _settings_stat_key()
        if _SNAPSHOT_CACHE is not None and _SNAPSHOT_KEY == key:
            return copy.deepcopy(_SNAPSHOT_CACHE)
        d = None
        hot_src = None
        if os.path.exists(SETTINGS_FILE):
            try:
                d = _read_settings_json(SETTINGS_FILE)
                hot_src = SETTINGS_FILE
            except Exception:
                d = None
        if not isinstance(d, dict) and os.path.exists(BACKUP_FILE):
            try:
                d = _read_settings_json(BACKUP_FILE)
                hot_src = BACKUP_FILE
            except Exception:
                d = None
        s = _default_settings()
        cold_path, cold_bak = _resolve_cold_paths()
        cold_d, cold_status = _read_cold_state(cold_path, cold_bak)
        cold_src = cold_bak if cold_status == "backup" else cold_path
        _merge_hot_cold(s, d, cold_d, hot_src=hot_src, cold_src=cold_src)
        normalized = normalize_settings(s, raw=d if isinstance(d, dict) else {})
        _store_snapshot_unlocked(normalized, key)
        return copy.deepcopy(normalized)


def load_settings():
    """加载主配置与冷数据档，异常时回落 .bak 并维护占用/坏档保护状态。"""
    global _SAVE_BLOCKED, _CORRUPT_HOLD, _CORRUPT_PRESERVED, _RECOVERY_ARMED
    global _MAIN_CORRUPT, _LOAD_SOURCE, _PRESERVED_COPIES, _LAST_COLD_SIG
    with SETTINGS_LOCK:
        snap_key = _settings_stat_key()
        s = _default_settings()
        d = None
        hot_src = None
        bak_err = None
        main_occupied = False
        main_corrupt = False
        main_exists = os.path.exists(SETTINGS_FILE)
        bak_exists = os.path.exists(BACKUP_FILE)
        if main_exists:
            try:
                d = _read_settings_json(SETTINGS_FILE)
                hot_src = SETTINGS_FILE
            except Exception as e:
                if _is_occupied_error(e):
                    main_occupied = True
                else:
                    main_corrupt = True
                log(f"settings load fail, fallback to backup: {e}")
        if not isinstance(d, dict) and bak_exists:
            try:
                d = _read_settings_json(BACKUP_FILE)
                hot_src = BACKUP_FILE
                log("settings restored from last-good backup")
            except Exception as e2:
                bak_err = e2
                log(f"settings backup also unreadable: {e2}")
        if main_occupied or _is_occupied_error(bak_err):
            _SAVE_BLOCKED = True
            _LOAD_SOURCE = "occupied"
            log("settings 主档或备份暂时不可读：本次运行不写盘，保护原文件")
        elif isinstance(d, dict) and not main_corrupt and main_exists:
            _LOAD_SOURCE = "main"
        elif isinstance(d, dict):
            _LOAD_SOURCE = "backup"
        elif main_exists or bak_exists:
            _LOAD_SOURCE = "corrupt"
        else:
            _LOAD_SOURCE = "defaults"
        if isinstance(d, dict):
            if not _SAVE_BLOCKED:
                _CORRUPT_HOLD = False
                _RECOVERY_ARMED = False
                if main_corrupt:
                    _MAIN_CORRUPT = True
                else:
                    _MAIN_CORRUPT = False
                    _CORRUPT_PRESERVED = False
                    _PRESERVED_COPIES = []
        elif (main_exists or bak_exists) and not _SAVE_BLOCKED:
            if not _RECOVERY_ARMED:
                _CORRUPT_HOLD = True
            _MAIN_CORRUPT = False
            log("settings 主档或备份不可读：普通写入已拒绝，原坏档保留")
        else:
            if not _SAVE_BLOCKED:
                _CORRUPT_HOLD = False
                _MAIN_CORRUPT = False
        cold_path, cold_bak = _resolve_cold_paths()
        cold_status = "missing"
        if isinstance(d, dict) or (not main_exists and not bak_exists):
            cold_d, cold_status = _read_cold_state(cold_path, cold_bak)
            if cold_status == "occupied":
                _SAVE_BLOCKED = True
                _CORRUPT_HOLD = False
                _LOAD_SOURCE = "occupied"
                log("library_state 冷档被占用：本次运行不写盘，保护原文件")
            elif cold_status == "corrupt":
                if not _SAVE_BLOCKED:
                    _CORRUPT_HOLD = True
                    _MAIN_CORRUPT = False
                    _LOAD_SOURCE = "corrupt"
                    log("library_state 冷档损坏：普通写入已拒绝，原坏档保留")
            elif cold_status == "backup" and os.path.exists(cold_path):
                if not _SAVE_BLOCKED and not _CORRUPT_HOLD:
                    _MAIN_CORRUPT = True
                    _LOAD_SOURCE = "backup"
            elif (not isinstance(d, dict)) and cold_status in ("main", "cached", "backup"):
                if not _SAVE_BLOCKED and not _CORRUPT_HOLD:
                    _LOAD_SOURCE = "backup" if cold_status == "backup" else "main"
            cold_src = cold_bak if cold_status == "backup" else cold_path
            _merge_hot_cold(s, d, cold_d, hot_src=hot_src, cold_src=cold_src)
        else:
            _cd, cold_status = _read_cold_state(cold_path, cold_bak)
            if cold_status == "occupied":
                _SAVE_BLOCKED = True
                _CORRUPT_HOLD = False
                _LOAD_SOURCE = "occupied"
                log("library_state 冷档被占用：本次运行不写盘，保护原文件")
        result = normalize_settings(s, raw=d if isinstance(d, dict) else {})
        if (_LOAD_SOURCE == "main"
                and cold_status in ("main", "cached")
                and os.path.isfile(cold_path)
                and os.path.isfile(cold_bak)):
            try:
                cold_dict = {k: result[k] for k in COLD_STATE_KEYS if k in result}
                cold_raw = json.dumps(cold_dict, ensure_ascii=False, indent=1)
                _LAST_COLD_SIG = (os.path.abspath(cold_path), cold_raw)
            except Exception:
                pass
        _store_snapshot_unlocked(result, snap_key)
        return result


def save_settings(s, recover=False):
    """深拷贝快照并按冷热分档原子落盘，冷数据未变时跳过重写。"""
    global _CORRUPT_HOLD, _CORRUPT_PRESERVED, _RECOVERY_ARMED
    global _MAIN_CORRUPT, _BAK_WRITE_FAILED, _PRESERVED_COPIES, _LAST_COLD_SIG
    global _COLD_SNAPSHOT_CACHE, _COLD_SNAPSHOT_KEY
    last_err = None
    with SETTINGS_LOCK:
        if _SAVE_BLOCKED:
            log("settings save skipped: 启动时主档被占用，写盘已保护性关闭")
            return False
        if _CORRUPT_HOLD and not (recover and _RECOVERY_ARMED):
            log("settings save skipped: 双档损坏，普通写入已拒绝，原坏档保留")
            return False
        if (_CORRUPT_HOLD and recover and _RECOVERY_ARMED) or _MAIN_CORRUPT:
            if not _CORRUPT_PRESERVED:
                try:
                    copies = preserve_corrupt_settings()
                    log(f"settings corrupt copies preserved before writeback: {copies}")
                except OSError as e:
                    log(f"settings save skipped: 坏档副本保留失败 {e}")
                    return False
        cold_path, cold_bak = _resolve_cold_paths()
        for _ in range(5):
            try:
                snapshot = copy.deepcopy(s)
                for _mem_key in ("next_rotate_attempt", "run_started_at",
                                 "rotate_inflight", "rotate_next_at", "rotate_fused"):
                    snapshot.pop(_mem_key, None)
                _rl = snapshot.get("ui_lang")
                _ln = _rl.strip().lower() if isinstance(_rl, str) else ""
                snapshot["ui_lang"] = _ln if _ln in UI_LANG_MODES else "auto"
                cold_dict = {k: snapshot[k] for k in COLD_STATE_KEYS if k in snapshot}
                hot_dict = {k: v for k, v in snapshot.items() if k not in COLD_STATE_KEYS}
                hot_raw = json.dumps(hot_dict, ensure_ascii=False, indent=1)
                hot_raw.encode("utf-8")
                cold_raw = json.dumps(cold_dict, ensure_ascii=False, indent=1)
                cold_raw.encode("utf-8")
            except (TypeError, ValueError, RuntimeError) as e:
                last_err = e
                time.sleep(0.05)
                continue
            try:
                cold_sig = (os.path.abspath(cold_path), cold_raw)
                need_cold = (
                    _LAST_COLD_SIG != cold_sig
                    or not os.path.isfile(cold_path)
                    or not os.path.isfile(cold_bak)
                )
                cold_bak_ok = True
                if need_cold:
                    with atomic_write(cold_path, "w", encoding="utf-8") as f:
                        f.write(cold_raw)
                    try:
                        with atomic_write(cold_bak, "w", encoding="utf-8") as f:
                            f.write(cold_raw)
                    except OSError as e:
                        cold_bak_ok = False
                        log(f"library_state backup write failed: {e}")
                with atomic_write(SETTINGS_FILE, "w", encoding="utf-8") as f:
                    f.write(hot_raw)
                hot_bak_ok = True
                try:
                    with atomic_write(BACKUP_FILE, "w", encoding="utf-8") as f:
                        f.write(hot_raw)
                except OSError as e:
                    hot_bak_ok = False
                    log(f"settings backup write failed after main saved: {e}")
                _BAK_WRITE_FAILED = not (hot_bak_ok and cold_bak_ok)
                if need_cold:
                    _LAST_COLD_SIG = cold_sig if cold_bak_ok else None
                _COLD_SNAPSHOT_CACHE = copy.deepcopy(cold_dict)
                _COLD_SNAPSHOT_KEY = _cold_stat_key(cold_path, cold_bak)
                _CORRUPT_HOLD = False
                _CORRUPT_PRESERVED = False
                _RECOVERY_ARMED = False
                _MAIN_CORRUPT = False
                _PRESERVED_COPIES = []
                cached = _default_settings()
                cached.update(snapshot)
                normalize_settings(cached, raw=snapshot)
                _store_snapshot_unlocked(cached, _settings_stat_key())
                return True
            except OSError as e:
                last_err = e
                time.sleep(0.02)
        if recover:
            _RECOVERY_ARMED = False
        log(f"settings save FAILED after retries: {last_err}")
        return False
