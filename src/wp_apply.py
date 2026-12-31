# -*- coding: utf-8 -*-
"""统一的下载、成品生成与多屏应用链（手动设图与自动轮换共用）。"""
import os
import threading
import time

import wp_history
from wp_provenance import verified_provenance, valid_fingerprint, content_fingerprint

APPLY_LOCK = threading.Lock()

KIND_MANUAL = "manual"
KIND_AUTO = "auto"
TIMEOUT_MANUAL = 60
TIMEOUT_AUTO = 45


def fill_size_template(url, w, h):
    """仅替换 URL 中的 {w}/{h} 占位符，避免破坏其它花括号。"""
    if not url:
        return url
    s = str(url)
    if "{w}" not in s and "{h}" not in s:
        return s
    return s.replace("{w}", str(int(w))).replace("{h}", str(int(h)))


def resolve_download_url(item, w, h, *, full_url_fn=None):
    """解析最终下载地址或本地路径。"""
    item = item if isinstance(item, dict) else {}
    from wp_preview_cache import classify_image_request, local_image_path
    full = str(item.get("full") or "")
    url = fill_size_template(full, w, h) if full.startswith(("http://", "https://")) else full
    if not url:
        try:
            if callable(full_url_fn):
                url = full_url_fn(item, w, h)
            else:
                from wp_sources import full_url
                url = full_url(item, w, h)
        except Exception:
            url = ""
    kind = classify_image_request(item, url)
    if kind == "local":
        return local_image_path(item, url)
    return url if kind == "remote" else ""


def _norm(path):
    if not path:
        return ""
    try:
        return os.path.normcase(os.path.abspath(path))
    except Exception:
        return str(path)


def collect_protected_paths(st, extra=None):
    """收集历史、收藏及其副屏路径，禁止新成品覆盖。"""
    out = set()

    def add(p):
        n = _norm(p) if p and isinstance(p, str) and (
            os.path.isabs(p) or os.sep in p or (len(p) > 1 and p[1] == ":")) else ""
        if n:
            out.add(n)
        elif p and isinstance(p, str) and os.path.isfile(p):
            out.add(_norm(p))

    if isinstance(st, dict):
        hist = st.get("wall_history")
        if isinstance(hist, list):
            for e in hist:
                if isinstance(e, dict):
                    add(e.get("path"))
                    screens = e.get("screens")
                    if isinstance(screens, dict):
                        for v in screens.values():
                            add(v)
                elif e:
                    add(str(e))
        meta = st.get("fav_meta")
        if isinstance(meta, dict):
            for info in meta.values():
                if not isinstance(info, dict):
                    continue
                for key in ("full", "wall", "thumb", "path", "saved_file"):
                    val = info.get(key)
                    if key == "saved_file" and val:
                        try:
                            from wp_const import DATA_DIR
                            add(os.path.join(DATA_DIR, "favorites",
                                             os.path.basename(str(val))))
                        except Exception:
                            pass
                    else:
                        add(val)
                screens = info.get("screens")
                if isinstance(screens, dict):
                    for v in screens.values():
                        add(v)
    if extra:
        for p in extra:
            add(p)
    return out


def _can_overwrite(path, protected):
    n = _norm(path)
    if n and n in protected:
        return False
    return bool(wp_history.can_overwrite_generated(path))


def allocate_output_path(desired, protected):
    """为新成品分配不冲突的输出路径，不覆盖既有文件。"""
    if not os.path.exists(desired) and _can_overwrite(desired, protected):
        return desired
    root, ext = os.path.splitext(desired)
    n = 2
    while True:
        cand = "%s_%d%s" % (root, n, ext or ".jpg")
        if not os.path.exists(cand) and _can_overwrite(cand, protected):
            return cand
        n += 1
        if n > 100000:
            cand = "%s_%s%s" % (root, os.urandom(8).hex(), ext or ".jpg")
            if not os.path.exists(cand) and _can_overwrite(cand, protected):
                return cand


def _safe_sid(sid):
    return "".join(ch for ch in str(sid or "").strip() if ch.isalnum() or ch in "._-")[:64]


def _safe_author(author):
    safe = "".join(ch for ch in str(author or "") if ch.isalnum())[:16]
    return safe or "x"


def default_output_name(item, w, h, kind):
    item = item if isinstance(item, dict) else {}
    sid = _safe_sid(item.get("sid")) or str(int(time.time()))
    if kind == KIND_AUTO:
        tag = _safe_sid(sid if item.get("sid") else str(int(time.time()))) or str(int(time.time()))
        return "auto_%s_%dx%d.jpg" % (tag, int(w), int(h))
    return "pick_%s_%s_%dx%d.jpg" % (sid, _safe_author(item.get("author")), int(w), int(h))


def _inside_dir(path, directory):
    if not path or not directory:
        return False
    try:
        root = os.path.normcase(os.path.abspath(directory))
        target = os.path.normcase(os.path.abspath(path))
        return os.path.commonpath([root, target]) == root
    except (ValueError, OSError):
        return False


def _reuse_primary(item, w, h, wall_dir):
    """仅复用成品目录内且分辨率完全匹配的主成品，不写入外部原图目录。"""
    item = item if isinstance(item, dict) else {}
    full = str(item.get("full") or "")
    if item.get("_src") != "mine" or not full or not os.path.isfile(full):
        return ""
    if not _inside_dir(full, wall_dir):
        return ""
    try:
        iw, ih = int(item.get("w") or 0), int(item.get("h") or 0)
    except (TypeError, ValueError):
        return ""
    return full if (iw, ih) == (int(w), int(h)) else ""


def _secondary_collision(primary_path, protected):
    if not primary_path:
        return False
    folder = os.path.dirname(os.path.abspath(primary_path))
    stem = os.path.splitext(os.path.basename(primary_path))[0]
    if not folder or not os.path.isdir(folder):
        return False
    prefix = stem + "_mon"
    try:
        names = os.listdir(folder)
    except OSError:
        return False
    for name in names:
        if name.startswith(prefix) and name.lower().endswith(".jpg"):
            if not _can_overwrite(os.path.join(folder, name), protected):
                return True
    return False


def _snapshot(path):
    return wp_history.snapshot_target(path)


def _resolve_apply_fitted(apply_fitted):
    if callable(apply_fitted):
        return apply_fitted
    from wp_wall import apply_fitted as wall_apply_fitted
    return wall_apply_fitted


def _default_fetch(url, timeout, retries):
    from wp_net import http_get
    return http_get(url, timeout=timeout, retries=retries)


def _default_prepare(data, w, h, path):
    from wp_wall import prepare_wallpaper
    return prepare_wallpaper(data, w, h, path)


def _default_screen_size():
    from wp_wall import screen_res
    return screen_res()


def _is_local_source(item, url):
    item = item if isinstance(item, dict) else {}
    if item.get("_offline"):
        return True
    full = str(item.get("full") or "")
    if full and not full.startswith(("http://", "https://")):
        return True
    return bool(url and not str(url).startswith(("http://", "https://")))


def _default_count_download(sid):
    # Wikimedia Commons has no third-party download callback.
    return None


def _partial_note():
    try:
        from wp_wall import partial_fail_note
        return partial_fail_note() or ""
    except Exception:
        return ""


def _fail(error, **extra):
    return {
        "ok": False,
        "path": extra.get("path") or "",
        "label": extra.get("label") or "",
        "sid": extra.get("sid") or "",
        "screens": extra.get("screens") or {},
        "generated": extra.get("generated") or [],
        "snapshots": extra.get("snapshots") or {},
        "note": extra.get("note") or "",
        "error": error,
        "reused": bool(extra.get("reused")),
        "url": extra.get("url") or "",
        "provenance": verified_provenance(extra.get("provenance")),
    }


def apply_item(item, wall_dir, *, kind=KIND_MANUAL, st=None, fetch=None,
               prepare=None, apply_fitted=None, count_download=None,
               screen_size=None, protected=None, timeout=None, retries=2,
               full_url_fn=None):
    """执行下载/读本地 → 生成或复用成品 → 多屏应用，返回标准结果字典。"""
    item = item if isinstance(item, dict) else {}
    st = st if isinstance(st, dict) else {}
    kind = KIND_AUTO if kind == KIND_AUTO else KIND_MANUAL
    label = item.get("label") or item.get("sid") or ""
    sid = str(item.get("sid") or "")
    provenance = verified_provenance(item)
    generated = []
    snapshots = {}
    reused = False
    path = ""
    url = ""

    try:
        if screen_size is None:
            w, h = _default_screen_size()
        else:
            w, h = int(screen_size[0]), int(screen_size[1])
        w, h = max(1, w), max(1, h)

        prot = collect_protected_paths(st, extra=protected)
        full = str(item.get("full") or "")
        if full:
            prot.add(_norm(full))

        url = resolve_download_url(item, w, h, full_url_fn=full_url_fn)
        if not url:
            return _fail("没有可用的下载地址", label=label, sid=sid)

        fetch_fn = fetch if callable(fetch) else _default_fetch
        to = TIMEOUT_AUTO if timeout is None and kind == KIND_AUTO else (
            TIMEOUT_MANUAL if timeout is None else timeout)
        data = fetch_fn(url, to, retries)
        if not data:
            return _fail("下载结果为空", label=label, sid=sid, url=url)
        if provenance and _is_local_source(item, url):
            actual = content_fingerprint(data)
            if not actual or actual != valid_fingerprint(item.get("_provenance_fingerprint")):
                return _fail("本地副本来源已无法验证 / Local source could not be verified",
                             label=label, sid=sid, url=url)

        reuse = _reuse_primary(item, w, h, wall_dir)
        if reuse and _secondary_collision(reuse, prot):
            reuse = ""
        prepare_fn = prepare if callable(prepare) else _default_prepare

        if reuse:
            path = reuse
            reused = True
        else:
            os.makedirs(wall_dir, exist_ok=True)
            desired = os.path.join(wall_dir, default_output_name(item, w, h, kind))
            path = allocate_output_path(desired, prot)
            snap = _snapshot(path)
            prepare_fn(data, w, h, path)
            if not os.path.isfile(path):
                failed = _fail("成品写入失败", path=path, label=label, sid=sid,
                               url=url, generated=generated, snapshots=snapshots)
                register_round_files(failed)
                return failed
            generated.append(os.path.abspath(path))
            if snap is not None:
                snapshots[os.path.abspath(path)] = snap

        apply_fn = _resolve_apply_fitted(apply_fitted)
        screens = apply_fn(data, path)
        if not isinstance(screens, dict):
            screens = {}
        screens = {str(k): v for k, v in screens.items() if v}

        if not screens:
            failed = _fail("设壁纸失败：没有显示器应用成功", path=path, label=label,
                           sid=sid, url=url, generated=generated,
                           snapshots=snapshots, reused=reused, screens={}, provenance=provenance)
            register_round_files(failed)
            cleanup_after_save(wall_dir, st)
            return failed

        primary_abs = os.path.abspath(path) if path else ""
        seen_gen = {_norm(p) for p in generated}
        for sp in screens.values():
            if not sp:
                continue
            ap = os.path.abspath(sp)
            if reused and _norm(ap) == _norm(primary_abs):
                continue
            if _norm(ap) in seen_gen or not os.path.isfile(ap):
                continue
            generated.append(ap)
            seen_gen.add(_norm(ap))

        note = _partial_note()
        if not _is_local_source(item, url):
            count_fn = count_download if callable(count_download) else _default_count_download
            try:
                count_fn(sid)
            except Exception:
                pass

        return {
            "ok": True,
            "path": primary_abs or path,
            "label": label,
            "sid": sid,
            "screens": screens,
            "generated": generated,
            "snapshots": snapshots,
            "note": note,
            "error": "",
            "reused": reused,
            "url": url,
            "provenance": provenance,
        }
    except Exception as ex:
        failed = _fail(str(ex)[:200], path=path, label=label, sid=sid, url=url,
                       generated=generated, snapshots=snapshots, reused=reused, provenance=provenance)
        register_round_files(failed)
        return failed


def apply_manual(item, wall_dir, **kw):
    kw["kind"] = KIND_MANUAL
    return apply_item(item, wall_dir, **kw)


def apply_auto(item, wall_dir, **kw):
    kw["kind"] = KIND_AUTO
    return apply_item(item, wall_dir, **kw)


def register_round_files(result):
    """按写前快照登记本轮新生成的成品文件。"""
    if not isinstance(result, dict):
        return result
    snaps = result.get("snapshots") or {}
    provenance = verified_provenance(result.get("provenance"))
    for path in result.get("generated") or []:
        if not path:
            continue
        snap = snaps.get(path) or snaps.get(os.path.abspath(path))
        if snap is None and not provenance:
            continue
        try:
            if provenance:
                wp_history.register_generated(path, snap, provenance=provenance)
            else:
                wp_history.register_generated(path, snap)
        except Exception:
            pass
    return result


def cleanup_after_save(wall_dir, st):
    """仅在设置成功落盘后清理未引用的超额成品。"""
    try:
        wp_history.cleanup(wall_dir, st)
    except Exception:
        pass


def finalize_success(result, st, wall_dir):
    """登记本轮新成品并记录内存历史（清理留给保存成功后执行）。"""
    if not isinstance(result, dict) or not result.get("ok"):
        register_round_files(result)
        return result
    register_round_files(result)
    wp_history.record(
        st,
        result.get("path") or "",
        result.get("label") or "",
        result.get("sid") or "",
        result.get("screens") or {},
        **({"provenance": result["provenance"]} if verified_provenance(result.get("provenance")) else {}),
    )
    return result
