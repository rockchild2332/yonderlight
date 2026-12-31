# -*- coding: utf-8 -*-
"""图库扫描、收藏离线副本、导入合并与隐藏/标签过滤。"""
import copy
import hashlib
import io
import json
import os
import threading
import time

from wp_const import DATA_DIR, atomic_write
from wp_net import http_get, log
from wp_provenance import (verified_provenance, verified_asset, valid_fingerprint,
                           content_fingerprint)
from wp_settings import (
    _as_finite_ts,
    _as_int,
    is_valid_fav_sid,
    normalize_settings,
    safe_saved_file,
)

FAV_DIR = os.path.join(DATA_DIR, "favorites")
INDEX_FILE = os.path.join(DATA_DIR, "library_index.json")
_IMG_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_FMT_EXTS = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp", "BMP": ".bmp"}
_CACHE_KEYS = ("mtime_ns", "size", "digest", "w", "h", "sid", "stem")
_MIN_WALL_BYTES = 10 * 1024
_MAX_SCAN_DEPTH = 12
_MAX_SCAN_FILES = 20000
_INDEX_LOCK = threading.Lock()
_SCAN_LOCK = threading.Lock()


def _is_junction(path):
    """检测 NTFS 目录联接点（Python 3.12+ 走 os.path.isjunction，旧版回退文件属性）。"""
    fn = getattr(os.path, "isjunction", None)
    if callable(fn):
        try:
            return bool(fn(path))
        except OSError:
            return False
    if os.name == "nt":
        try:
            attrs = getattr(os.lstat(path), "st_file_attributes", 0)
            return bool(attrs & 0x400)
        except OSError:
            return False
    return False

os.makedirs(FAV_DIR, exist_ok=True)


class PinFavoriteError(OSError):
    """离线副本保存失败。收藏本身应保留，调用方可提示后重试。"""


def norm_path(path):
    if not path or not isinstance(path, str) or path.startswith(("http://", "https://")):
        return ""
    try:
        return os.path.normcase(os.path.abspath(path))
    except Exception:
        return ""


def meta_of(st, sid):
    meta = st.get("fav_meta") if isinstance(st, dict) else None
    raw = meta.get(sid) if isinstance(meta, dict) else None
    return raw if isinstance(raw, dict) else {}


_meta_of = meta_of


def identity_keys(item):
    keys = []
    if not isinstance(item, dict):
        return keys
    raw = [item.get("sid"), item.get("_local_sid")]
    extra = item.get("_id_keys")
    if isinstance(extra, (list, tuple)):
        raw.extend(extra)
    for val in raw:
        if isinstance(val, str) and val and val not in keys:
            keys.append(val)
    return keys


def tags_of(st, sid):
    tags_map = st.get("item_tags") if isinstance(st, dict) else None
    if not isinstance(tags_map, dict):
        return []
    have = tags_map.get(sid)
    if isinstance(have, str):
        have = [have]
    if not isinstance(have, (list, tuple)):
        return []
    return [str(x) for x in have if str(x).strip()]


def favorites_dir():
    os.makedirs(FAV_DIR, exist_ok=True)
    return FAV_DIR


def saved_copy_path(sid, saved_file=None):
    name = safe_saved_file(sid, saved_file or "")
    if not name:
        if saved_file:
            return ""
        fdir = favorites_dir()
        for ext in _IMG_EXTS:
            cand = str(sid) + ext
            if safe_saved_file(sid, cand) and os.path.isfile(os.path.join(fdir, cand)):
                name = cand
                break
        if not name:
            return ""
    path = os.path.join(favorites_dir(), name)
    try:
        root = os.path.abspath(favorites_dir())
        if os.path.commonpath([root, os.path.abspath(path)]) != root:
            return ""
    except ValueError:
        return ""
    return path


def _validate_image_bytes(data):
    """真实解码图片。HTML/空内容/截断文件一律拒绝，成功返回 (ext, w, h)。"""
    if not data or not isinstance(data, (bytes, bytearray)):
        raise PinFavoriteError("未离线保存，可重试: 空内容")
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            w, h = im.size
            fmt = (im.format or "").upper()
    except PinFavoriteError:
        raise
    except Exception as e:
        raise PinFavoriteError(f"未离线保存，可重试: 不是有效图片 ({e})") from e
    if w <= 0 or h <= 0:
        raise PinFavoriteError("未离线保存，可重试: 图片尺寸无效")
    ext = _FMT_EXTS.get(fmt)
    if not ext:
        raise PinFavoriteError(f"未离线保存，可重试: 不支持的图片格式 {fmt or '?'}")
    return ext, int(w), int(h)


def _image_size(path_or_bytes):
    try:
        from PIL import Image
        src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
        with Image.open(src) as im:
            w, h = im.size
            try:
                exif = im.getexif()
                orient = exif.get(274) if exif else None
            except Exception:
                orient = None
            if orient in (5, 6, 7, 8):
                w, h = h, w
            return w, h
    except Exception:
        return 0, 0


def _file_digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _local_sid(path):
    return "l" + hashlib.md5(os.path.normcase(os.path.abspath(path)).encode("utf-8")).hexdigest()[:10]


def _load_index():
    try:
        with open(INDEX_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("dirs"), dict):
            return data
    except Exception:
        pass
    return {"version": 1, "dirs": {}}


def _save_index(index):
    raw = json.dumps(index, ensure_ascii=False, indent=1)
    raw.encode("utf-8")
    with atomic_write(INDEX_FILE, "w", encoding="utf-8") as f:
        f.write(raw)


def _stat_key(path):
    st = os.stat(path)
    mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
    return st, int(mtime_ns), int(st.st_size)


def _as_positive_int(v):
    n = _as_int(v, 0)
    return n if n > 0 else 0


def _cache_entry_reusable(cached, mtime_ns, size):
    if not isinstance(cached, dict):
        return False
    if cached.get("mtime_ns") != mtime_ns or cached.get("size") != size:
        return False
    for key in ("digest", "sid", "stem"):
        val = cached.get(key)
        if not isinstance(val, str) or not val:
            return False
    return _as_positive_int(cached.get("w")) > 0 and _as_positive_int(cached.get("h")) > 0


def _index_entry(path, cached):
    st, mtime_ns, size = _stat_key(path)
    if _cache_entry_reusable(cached, mtime_ns, size):
        entry = dict(cached)
        entry["mtime"] = st.st_mtime
        entry["w"] = _as_positive_int(entry.get("w"))
        entry["h"] = _as_positive_int(entry.get("h"))
        return entry, True
    digest = _file_digest(path)
    w, h = _image_size(path)
    if w <= 0 or h <= 0:
        return None, False
    return {
        "mtime_ns": mtime_ns,
        "mtime": st.st_mtime,
        "size": size,
        "digest": digest,
        "w": int(w),
        "h": int(h),
        "sid": _local_sid(path),
        "stem": os.path.splitext(os.path.basename(path))[0],
    }, False


def _item_from_entry(path, entry):
    raw_stem = entry.get("stem")
    stem = raw_stem if isinstance(raw_stem, str) and raw_stem else os.path.splitext(os.path.basename(path))[0]
    try:
        mtime = float(entry.get("mtime") or 0)
    except (TypeError, ValueError):
        mtime = 0.0
    sid = entry.get("sid")
    digest = entry.get("digest")
    return {
        "sid": sid if isinstance(sid, str) and sid else _local_sid(path),
        "label": stem[:32] or "壁纸",
        "_stem": stem,
        "author": "",
        "thumb": "",
        "full": path,
        "w": _as_positive_int(entry.get("w")),
        "h": _as_positive_int(entry.get("h")),
        "_mtime": mtime,
        "_at": mtime,
        "_src": "mine",
        "_digest": digest if isinstance(digest, str) else "",
        "_aliases": [path],
    }


def scan_library(directory):
    """增量扫描本地图库并按文件摘要去重，原文件一律不动。"""
    if not directory or not os.path.isdir(directory):
        return []
    directory = os.path.abspath(directory)
    dir_key = os.path.normcase(directory)
    found = []
    try:
        visited = {os.path.normcase(os.path.realpath(directory))}
        for root, dirs, names in os.walk(directory, followlinks=False):
            rel = os.path.relpath(root, directory)
            depth = 0 if rel == "." else rel.count(os.sep) + 1
            if depth >= _MAX_SCAN_DEPTH:
                dirs[:] = []
            else:
                kept = []
                for d in dirs:
                    if d.startswith("."):
                        continue
                    sub = os.path.join(root, d)
                    try:
                        if os.path.islink(sub) or _is_junction(sub):
                            continue
                        rsub = os.path.normcase(os.path.realpath(sub))
                    except OSError:
                        continue
                    if rsub in visited:
                        continue
                    visited.add(rsub)
                    kept.append(d)
                dirs[:] = kept
            for fn in names:
                if fn.startswith(".") or not fn.lower().endswith(_IMG_EXTS):
                    continue
                path = os.path.abspath(os.path.join(root, fn))
                try:
                    if os.path.islink(path):
                        continue
                    _st, _mt, size = _stat_key(path)
                except OSError as e:
                    log(f"library stat fail {path}: {e}")
                    continue
                if size >= _MIN_WALL_BYTES:
                    found.append(path)
                    if len(found) >= _MAX_SCAN_FILES:
                        dirs[:] = []
                        break
            if len(found) >= _MAX_SCAN_FILES:
                break
    except Exception as e:
        log(f"library scan fail: {e}")
        return []

    with _SCAN_LOCK:
        with _INDEX_LOCK:
            dirs_map = _load_index().get("dirs") or {}
            prev = dirs_map.get(directory)
            if not isinstance(prev, dict):
                prev = dirs_map.get(dir_key)
            if not isinstance(prev, dict):
                for k, v in dirs_map.items():
                    if os.path.normcase(os.path.abspath(k)) == dir_key and isinstance(v, dict):
                        prev = v
                        break
            raw_prev = prev.get("files") if isinstance(prev, dict) and isinstance(prev.get("files"), dict) else {}
            prev_files = {}
            for k, v in raw_prev.items():
                if isinstance(k, str) and isinstance(v, dict):
                    prev_files[os.path.normcase(os.path.abspath(k))] = v
        new_files, new_files_norm, records, reused = {}, {}, [], 0
        for path in found:
            pkey = os.path.normcase(path)
            try:
                entry, hit = _index_entry(path, prev_files.get(pkey))
            except Exception as e:
                log(f"library index fail {path}: {e}")
                continue
            if entry is None:
                log(f"library skip invalid image: {path}")
                continue
            reused += int(hit)
            try:
                cached_rec = {k: entry[k] for k in _CACHE_KEYS}
                new_files[path] = cached_rec
                new_files_norm[pkey] = cached_rec
                records.append((path, entry))
            except Exception as e:
                log(f"library cache writeback skip {path}: {e}")
        with _INDEX_LOCK:
            index = _load_index()
            dirs_dict = index.setdefault("dirs", {})
            matching_keys = [
                k for k in list(dirs_dict.keys())
                if os.path.normcase(os.path.abspath(k)) == dir_key
            ]
            store_key = directory if directory in matching_keys else (
                matching_keys[0] if matching_keys else directory
            )
            old_dir_rec = dirs_dict.get(store_key)
            old_raw = (
                old_dir_rec.get("files")
                if isinstance(old_dir_rec, dict) and isinstance(old_dir_rec.get("files"), dict)
                else None
            )
            old_files_norm = (
                {os.path.normcase(os.path.abspath(k)): v for k, v in old_raw.items()
                 if isinstance(k, str) and isinstance(v, dict)}
                if old_raw is not None else None
            )
            stale_alias_keys = [k for k in matching_keys if k != store_key]
            changed = (
                old_files_norm != new_files_norm
                or bool(stale_alias_keys)
                or not os.path.isfile(INDEX_FILE)
            )
            if changed:
                for sk in stale_alias_keys:
                    dirs_dict.pop(sk, None)
                dirs_dict[store_key] = {
                    "files": new_files, "updated_at": time.time(),
                    "reused": reused, "count": len(new_files),
                }
                try:
                    _save_index(index)
                except Exception as e:
                    log(f"library index save fail: {e}")

    by_digest = {}
    from wp_history import registered_files, file_fingerprint
    generated = registered_files()
    for path, entry in records:
        try:
            digest = entry.get("digest") or path
            hash(digest)
            item = _item_from_entry(path, entry)
            record = generated.get(norm_path(path), {})
            proof = verified_provenance(record)
            if proof:
                fp = file_fingerprint(path) or {}
                if record.get("sha256") == fp.get("sha256") and record.get("size") == fp.get("size"):
                    item.update(proof)
                    item["_provenance_fingerprint"] = valid_fingerprint(fp)
        except Exception as e:
            log(f"library item skip {path}: {e}")
            continue
        old = by_digest.get(digest)
        if old is None:
            by_digest[digest] = item
            continue
        aliases = list(old.get("_aliases") or [old.get("full")])
        if path not in aliases:
            aliases.append(path)
        # 展示保留较新的一份，其余路径留给收藏回查；原文件一律不动。
        # Do not transfer provenance by an index-cache digest alone. Keep the
        # actual verified file as representative, if only one duplicate has proof.
        item_verified, old_verified = bool(verified_provenance(item)), bool(verified_provenance(old))
        newer = float(item.get("_mtime") or 0) >= float(old.get("_mtime") or 0)
        if (item_verified and not old_verified) or (item_verified == old_verified and newer):
            item["_aliases"] = aliases
            by_digest[digest] = item
        else:
            old["_aliases"] = aliases
    out = list(by_digest.values())
    out.sort(key=lambda x: (-float(x.get("_mtime") or 0), x.get("sid") or ""))
    return out


def lookup_library_path(path):
    if not path:
        return None
    ap = os.path.abspath(path)
    pkey = os.path.normcase(ap)
    with _INDEX_LOCK:
        index = _load_index()
    for info in (index.get("dirs") or {}).values():
        files = info.get("files") if isinstance(info, dict) else None
        if not isinstance(files, dict):
            continue
        if pkey in files:
            rec = dict(files[pkey])
            rec["path"] = ap
            return rec
        for k, v in files.items():
            if isinstance(k, str) and os.path.normcase(os.path.abspath(k)) == pkey:
                rec = dict(v)
                rec["path"] = ap
                return rec
    return None


def _fav_at(meta, index):
    ts = _as_finite_ts(meta.get("at"), default=None)
    return ts if ts else float(index + 1)


def _fav_copy_index():
    from wp_preview_cache import _safe_directory
    index = {}
    if not _safe_directory(FAV_DIR):
        return index
    try:
        with os.scandir(FAV_DIR) as entries:
            for entry in entries:
                try:
                    if entry.is_file(follow_symlinks=False):
                        index[os.path.normcase(entry.name)] = entry.path
                except OSError:
                    continue
    except OSError:
        return {}
    return index


def _lookup_fav_copy(sid, saved, index):
    if not isinstance(index, dict):
        return ""
    if saved:
        name = safe_saved_file(sid, saved)
        if name:
            path = index.get(os.path.normcase(name), "")
            if path:
                return path
    for ext in _IMG_EXTS:
        cand = str(sid) + ext
        if safe_saved_file(sid, cand):
            path = index.get(os.path.normcase(cand), "")
            if path:
                return path
    return ""


def _str_val(mapping, key, default=""):
    val = mapping.get(key, default)
    return val if isinstance(val, str) else default


def _verified_saved_copy(path, saved_file, meta):
    """Trust only the exact pinned bytes; short-circuit size/missing/reparse files."""
    expected = valid_fingerprint(meta.get("favorite_fingerprint"))
    if not expected or not path or not saved_file or os.path.basename(path) != saved_file:
        return {}
    try:
        if os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path):
            return {}
        before = os.stat(path, follow_symlinks=False)
        if before.st_size != expected["size"]:
            return {}
        from wp_history import file_fingerprint
        actual = file_fingerprint(path)
        after = os.stat(path, follow_symlinks=False)
        if (before.st_mtime_ns, before.st_ctime_ns, before.st_ino, before.st_size) != (
                after.st_mtime_ns, after.st_ctime_ns, after.st_ino, after.st_size):
            return {}
        return expected if actual == expected else {}
    except OSError:
        return {}


def favorite_items(st):
    st = st if isinstance(st, dict) else {}
    favs = st.get("favorites") if isinstance(st.get("favorites"), list) else []
    copies = _fav_copy_index()
    out = []
    for i, sid in enumerate(favs):
        if not isinstance(sid, str) or not is_valid_fav_sid(sid):
            continue
        m = meta_of(st, sid)
        saved = safe_saved_file(sid, m.get("saved_file", ""))
        copy_path = _lookup_fav_copy(sid, saved, copies)
        offline = bool(copy_path or saved or m.get("favorite_fingerprint"))
        proof = verified_provenance({"sid": sid, **m})
        local_fp = _verified_saved_copy(copy_path, saved, m) if offline and proof else {}
        invalid = bool(offline and (not copy_path or ((proof or sid.startswith("w")) and (not proof or not local_fp))))
        if invalid:
            proof = {}
            copy_path = ""
        full = copy_path if offline else _str_val(m, "full")
        thumb = copy_path if offline else _str_val(m, "thumb")
        thumb_fb = copy_path if offline else _str_val(m, "thumb_fb")
        item = {
            "sid": sid,
            "author": _str_val(m, "author") if proof or (not invalid and not sid.startswith("w")) else "",
            "thumb": thumb,
            "full": full,
            "thumb_fb": thumb_fb,
            "label": _str_val(m, "label", sid),
            "w": m.get("w", 0) or 0,
            "h": m.get("h", 0) or 0,
            "_at": _fav_at(m, i),
            "_src": "fav",
            "_offline": offline,
            "_invalid_offline": invalid,
        }
        if local_fp and proof:
            item["_provenance_fingerprint"] = local_fp
        item.update(proof)
        if not offline and sid.startswith("w") and not verified_asset(item, full):
            item.update(full="", thumb="", thumb_fb="")
        if saved:
            item["saved_file"] = saved
        out.append(item)
    out.reverse()
    return out


def _resolve_full_url(item):
    w = int(item.get("w") or 0) or 1920
    h = int(item.get("h") or 0) or 1080
    f = item.get("full") or ""
    if isinstance(f, str) and f:
        if not f.startswith(("http://", "https://")):
            return f
        if "{w}" in f or "{h}" in f:
            return f.replace("{w}", str(int(w))).replace("{h}", str(int(h)))
        return f
    return ""


def _read_item_bytes(item):
    from wp_preview_cache import classify_image_request, local_image_path
    sid = str(item.get("sid") or "")
    url = _resolve_full_url(item)
    kind = classify_image_request(item, url)
    if kind == "local":
        url = local_image_path(item, url)
        if not os.path.isfile(url):
            raise PinFavoriteError("本地原图不存在或无法读取")
    elif kind != "remote":
        raise PinFavoriteError(f"收藏缺少可用原图地址: {sid}")
    return http_get(url)


class PinnedFavorite(str):
    """Filename-compatible worker result including proof for the bytes actually pinned."""
    def __new__(cls, name, fingerprint=None, provenance=None):
        obj = super().__new__(cls, name)
        obj.fingerprint = valid_fingerprint(fingerprint)
        obj.provenance = verified_provenance(provenance)
        return obj


def pin_favorite(item):
    """将收藏图片原子落盘为 sid 绑定的私有离线副本。"""
    if not isinstance(item, dict):
        raise PinFavoriteError("收藏条目无效")
    sid = str(item.get("sid") or "")
    if not is_valid_fav_sid(sid):
        raise PinFavoriteError(f"非法 sid，拒绝落盘: {sid!r}")
    try:
        data = _read_item_bytes(item)
    except PinFavoriteError:
        raise
    except Exception as e:
        raise PinFavoriteError(f"未离线保存，可重试: {e}") from e
    proof = verified_provenance(item)
    fp = content_fingerprint(data) if proof else {}
    if proof:
        from wp_preview_cache import classify_image_request
        kind = classify_image_request(item, _resolve_full_url(item))
        if not fp or (kind == "local" and fp != valid_fingerprint(item.get("_provenance_fingerprint"))):
            raise PinFavoriteError("收藏来源无法验证 / Favorite source could not be verified")
    ext, _w, _h = _validate_image_bytes(data)
    name = sid + ext
    if not safe_saved_file(sid, name):
        raise PinFavoriteError(f"副本文件名未通过 sid 绑定: {name!r}")
    dest = saved_copy_path(sid, name)
    if not dest:
        raise PinFavoriteError("副本路径越界，拒绝写入")
    favorites_dir()
    try:
        with atomic_write(dest, "wb") as f:
            f.write(data)
    except Exception as e:
        raise PinFavoriteError(f"未离线保存，可重试: {e}") from e
    # 同 sid 旧扩展名副本清掉，避免目录里留下无法绑定的第二份
    fdir = favorites_dir()
    for old_ext in _IMG_EXTS:
        old = sid + old_ext
        if old != name:
            old_path = os.path.join(fdir, old)
            if os.path.isfile(old_path):
                try:
                    os.remove(old_path)
                except OSError:
                    pass
    return PinnedFavorite(name, fp, proof)


def _legal_import_text(val, maxlen=512):
    if not isinstance(val, str):
        return None
    s = val.strip()
    if not s or len(s) > maxlen or any(ord(ch) < 32 for ch in s):
        return None
    return s


def _sanitize_import_meta(sid, meta):
    if not isinstance(meta, dict):
        return {}
    out = {}
    for key, lim in (("label", 256), ("author", 128)):
        text = _legal_import_text(meta.get(key), lim)
        if text:
            out[key] = text
    # Imports are metadata only, never a trusted API result or local-path authority.
    # Preserve the claimed credit separately as inert text for export/audit.
    incoming_credit = meta.get("imported_attribution")
    incoming_credit = incoming_credit if isinstance(incoming_credit, dict) else meta
    credit = {}
    for key, lim in (("author", 180), ("source_page", 2048),
                     ("license_name", 80), ("license_url", 2048)):
        text = _legal_import_text(incoming_credit.get(key), lim)
        if text:
            credit[key] = text
    if credit and ("license_name" in credit or "source_page" in credit):
        out["imported_attribution"] = credit
    for key in ("w", "h"):
        if key in meta:
            dim = _as_int(meta.get(key), None, lo=0, hi=100000)
            if dim is not None:
                out[key] = dim
    if "at" in meta:
        at = _as_finite_ts(meta.get("at"), default=None)
        if at:
            out["at"] = at
    return out


def _fill_missing_meta(local, incoming):
    base = dict(local) if isinstance(local, dict) else {}
    if base.get("commons_verified") is True:
        return base  # do not fill a locally verified record with untrusted claims
    for key, val in _sanitize_import_meta("", incoming).items():
        if base.get(key) in (None, "", 0):
            base[key] = val
    return base


def validate_import_payload(payload):
    if not isinstance(payload, dict):
        return "文件格式不对（根不是对象）"
    checks = (
        ("favorites", list, False, "文件格式不对（缺 favorites 列表）"),
        ("fav_meta", dict, True, "文件格式不对（fav_meta 不是对象）"),
        ("item_tags", dict, True, "文件格式不对（item_tags 不是对象）"),
        ("hidden_sids", list, True, "文件格式不对（hidden_sids 不是列表）"),
    )
    for key, typ, allow_none, msg in checks:
        val = payload.get(key, typ())
        if allow_none and val is None:
            continue
        if not isinstance(val, typ):
            return msg
    return ""


def merge_favorites(st, payload):
    """合并导入收藏，返回 (候选配置, 新增数, 重复数, 无效数)，不改入参。"""
    base = copy.deepcopy(st) if isinstance(st, dict) else {}
    normalize_settings(base, raw=base)
    if not isinstance(payload, dict):
        return base, 0, 0, 0
    favs = payload.get("favorites", [])
    meta = payload.get("fav_meta", {})
    if not isinstance(favs, list):
        return base, 0, 0, 1
    if not isinstance(meta, dict):
        log(f"merge_favorites: fav_meta 类型非法（{type(meta).__name__}），忽略元数据")
        meta = {}
    have = set(base.get("favorites") or [])
    added = dup = invalid = 0
    seen_in_payload = set()
    for raw_sid in favs:
        if not isinstance(raw_sid, str) or not is_valid_fav_sid(raw_sid):
            invalid += 1
            continue
        if raw_sid in seen_in_payload:
            dup += 1
            continue
        seen_in_payload.add(raw_sid)
        incoming = meta.get(raw_sid)
        if raw_sid in have:
            dup += 1
            if isinstance(incoming, dict):
                base["fav_meta"][raw_sid] = _fill_missing_meta(
                    base["fav_meta"].get(raw_sid), incoming)
            continue
        base["favorites"].append(raw_sid)
        have.add(raw_sid)
        if isinstance(incoming, dict):
            base["fav_meta"][raw_sid] = _sanitize_import_meta(raw_sid, incoming)
        added += 1
    tags = payload.get("item_tags")
    if isinstance(tags, dict):
        cur_tags = base.setdefault("item_tags", {})
        if not isinstance(cur_tags, dict):
            cur_tags = base["item_tags"] = {}
        for sid, lst in tags.items():
            # 有效 sid 即可保留标签，含未收藏的本地成品；已有标签不覆盖。
            if is_valid_fav_sid(sid) and sid not in cur_tags:
                cur_tags[sid] = lst
    hidden = payload.get("hidden_sids")
    if isinstance(hidden, list):
        cur_h = base.setdefault("hidden_sids", [])
        if not isinstance(cur_h, list):
            cur_h = base["hidden_sids"] = []
        have_h = set(cur_h)
        for sid in hidden:
            if isinstance(sid, str) and is_valid_fav_sid(sid) and sid not in have_h:
                cur_h.append(sid)
                have_h.add(sid)
    normalize_settings(base, raw=base)
    return base, added, dup, invalid


def export_metadata(st):
    st = copy.deepcopy(st) if isinstance(st, dict) else {}
    normalize_settings(st, raw=st)
    meta = {}
    copies = _fav_copy_index()
    for sid, m in (st.get("fav_meta") or {}).items():
        if not isinstance(m, dict):
            continue
        item = _sanitize_import_meta(sid, m)
        proof = verified_provenance({"sid": sid, **m})
        saved = safe_saved_file(sid, m.get("saved_file", ""))
        copy_path = _lookup_fav_copy(sid, saved, copies)
        if proof and (copy_path or saved or m.get("favorite_fingerprint")):
            if not _verified_saved_copy(copy_path, saved, m):
                proof = {}
                item.pop("author", None)  # the former credit remains inert only
        if proof:
            item.pop("imported_attribution", None)
            item.update(proof)
        if saved:
            item["saved_file"] = saved
        else:
            item.pop("saved_file", None)
        meta[sid] = item
    return {
        "app": "Yonderlight",
        "kind": "favorites-metadata",
        "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "favorites": list(st.get("favorites") or []),
        "fav_meta": meta,
        "hidden_sids": list(st.get("hidden_sids") or []),
        "item_tags": copy.deepcopy(st.get("item_tags") or {}),
    }


def import_metadata(st, payload):
    return merge_favorites(st, payload)


def filter_items(items, st, tag=""):
    st = st if isinstance(st, dict) else {}
    raw_hidden = st.get("hidden_sids")
    hidden = {x for x in raw_hidden if isinstance(x, str)} if isinstance(raw_hidden, list) else set()
    want = tag.strip().casefold() if isinstance(tag, str) else ""
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        keys = identity_keys(it)
        if any(k in hidden for k in keys):
            continue
        if want:
            folded = {t.casefold() for key in keys for t in tags_of(st, key)}
            if want not in folded:
                continue
        out.append(it)
    return out
