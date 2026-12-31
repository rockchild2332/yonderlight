# -*- coding: utf-8 -*-
"""Exact interactive image cache; never use a remote cache for a local file."""
from collections import OrderedDict
import hashlib
import os
import re
import stat
import threading
import time
from urllib.parse import urlsplit, urlunsplit

from wp_net import RequestCancelled
from wp_provenance import verified_asset

_SID = re.compile(r"[a-z][A-Za-z0-9_.-]{0,63}\Z", re.ASCII)
_CACHE_NAME = re.compile(r"([a-z][A-Za-z0-9_.-]{0,63})@(1920|(?:lb|hero)-[0-9a-f]{16})\.jpg\Z", re.ASCII)
_TEMP_NAME = re.compile(r"(.+\.jpg)\.tmp\.([0-9]+)\.([0-9]+)\Z", re.ASCII)
_MAX_READ = 50 * 1024 * 1024
_CHUNK = 128 * 1024
_FAILURE_TTL = 45.0
_FAILURE_MAX = 256
_FAILURES = OrderedDict()
_FAILURE_LOCK = threading.Lock()


def _remote_url(url):
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return False
    try:
        p = urlsplit(url)
        _ = p.port  # malformed ports are not valid remote requests
        return bool(p.hostname) and p.scheme in ("http", "https")
    except ValueError:
        return False


def _local_path_text(value):
    if not isinstance(value, (str, os.PathLike)):
        return ""
    text = os.fspath(value)
    if (not isinstance(text, str) or not text.strip() or "\x00" in text
            or text.startswith(("\\\\", "//"))
            or "://" in text or text.lower().startswith(("http:", "https:", "file:"))):
        return ""
    return text


def local_image_path(item, url):
    """Return a selected local path without checking existence or falling back online."""
    picked = _local_path_text(url)
    if picked:
        return picked
    item = item if isinstance(item, dict) else {}
    return _local_path_text(item.get("local_path"))


def classify_image_request(item, url):
    """Inspect the actual resolved path before considering a provider SID.

    Canonicalized local gallery entries and offline favorites can share a remote
    SID. A local marker without a local path must never fall back online.
    """
    item = item if isinstance(item, dict) else {}
    if local_image_path(item, url):
        return "local"
    sid = item.get("sid")
    marked_local = bool(
        item.get("local_path") or item.get("_local_sid") or item.get("_offline")
        or item.get("_src") == "mine" or (isinstance(sid, str) and sid.startswith("l"))
    )
    if _remote_url(url):
        return "missing_local" if marked_local else ("remote" if verified_asset(item, url) else "invalid_remote")
    return "missing_local" if marked_local else "invalid_remote"

def _valid_sid(sid):
    return isinstance(sid, str) and bool(_SID.fullmatch(sid)) and ".." not in sid and not sid.endswith(".")


def _linked(path):
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path)


def _safe_directory(directory):
    """Reject directory redirection, including a linked parent."""
    path = os.path.abspath(directory)
    cur = path
    while True:
        if _linked(cur):
            return False
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return True


def _cache_directory():
    # Keep the existing wp_sources setting/monkeypatch contract without an import cycle.
    from wp_sources import PREVIEW_CACHE
    return PREVIEW_CACHE


def _safe_cache_path(sid, suffix):
    if not _valid_sid(sid):
        raise ValueError("invalid preview cache identifier")
    root = os.path.abspath(_cache_directory())
    if not _safe_directory(root):
        raise ValueError("unsafe preview cache directory")
    os.makedirs(root, exist_ok=True)
    if not _safe_directory(root):
        raise ValueError("unsafe preview cache directory")
    path = os.path.join(root, sid + suffix)
    if os.path.commonpath([root, os.path.abspath(path)]) != root or _linked(path):
        raise ValueError("unsafe preview cache path")
    if os.path.lexists(path) and not os.path.isfile(path):
        raise ValueError("preview cache path not a regular file")
    return path


def _request_identity(url):
    p = urlsplit(url)
    query = p.query
    # These imgix client/analytics identifiers do not change the pixels.
    # Preserve the raw spelling, order and values of EVERY other transform.
    if p.hostname == "images.unsplash.com":
        query = "&".join(q for q in query.split("&")
                         if q.partition("=")[0] not in ("ixid", "ixlib"))
    # A fragment is not transmitted by HTTP.
    return urlunsplit((p.scheme, p.netloc, p.path, query, ""))


def lightbox_cache_path(item, url):
    """A valid, final remote URL gives the exact request cache key."""
    if classify_image_request(item, url) != "remote":
        return ""
    digest = hashlib.sha256(_request_identity(url).encode("utf-8")).hexdigest()[:16]
    return _safe_cache_path((item or {}).get("sid") if isinstance(item, dict) else None, "@lb-" + digest + ".jpg")


def hero_cache_path(item, url, cap=(1920, 1200)):
    """Exact hero cache, kept distinct from the full lightbox response."""
    if classify_image_request(item, url) != "remote":
        return ""
    # Fixed-URL sources are stored at the requested hero cap, unlike the raw lightbox key.
    digest = hashlib.sha256((_request_identity(url) + f"\0{int(cap[0])}x{int(cap[1])}").encode("utf-8")).hexdigest()[:16]
    return _safe_cache_path(item.get("sid"), "@hero-" + digest + ".jpg")


def legacy_preview_path(item, url):
    """Hero's old cache is a remote-only placeholder for the lightbox."""
    if classify_image_request(item, url) != "remote":
        return ""
    return _safe_cache_path((item or {}).get("sid") if isinstance(item, dict) else None, "@1920.jpg")


def _check(event):
    if event is not None and event.is_set():
        raise RequestCancelled("image file read cancelled")


def read_active(path, event, limit=_MAX_READ):
    """Cancellable, bounded local/cache read; never return partial bytes."""
    limit = int(limit)
    if limit < 1:
        raise ValueError("invalid image byte limit")
    _check(event)
    if not os.path.isfile(path):
        raise OSError("image file missing or not a regular file")
    _check(event)
    with open(path, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise OSError("image is not a regular file")
        if info.st_size > limit:
            raise OSError("image file exceeds preview byte limit")
        chunks, count = [], 0
        while True:
            _check(event)
            data = stream.read(min(_CHUNK, max(1, limit - count + 1)))
            _check(event)
            if not data:
                break
            count += len(data)
            if count > limit:
                raise OSError("image file exceeds preview byte limit")
            chunks.append(data)
        _check(event)
        return b"".join(chunks)


def _failure_key(path):
    return os.path.normcase(os.path.abspath(path)) if path else ""


def _purge_failures(now):
    for key, deadline in list(_FAILURES.items()):
        if deadline <= now:
            _FAILURES.pop(key, None)


def failure_cooling(path):
    key = _failure_key(path)
    if not key:
        return False
    with _FAILURE_LOCK:
        now = time.monotonic()
        _purge_failures(now)
        return _FAILURES.get(key, 0) > now


def mark_preview_failure(path):
    key = _failure_key(path)
    if not key:
        return
    with _FAILURE_LOCK:
        now = time.monotonic()
        _purge_failures(now)
        _FAILURES.pop(key, None)
        _FAILURES[key] = now + _FAILURE_TTL
        while len(_FAILURES) > _FAILURE_MAX:
            _FAILURES.popitem(last=False)


def clear_preview_failure(path):
    key = _failure_key(path)
    if key:
        with _FAILURE_LOCK:
            _FAILURES.pop(key, None)


def _cache_name(name):
    found = _CACHE_NAME.fullmatch(name)
    return bool(found and _valid_sid(found[1]))


def gc_preview_files(directory, keep, max_bytes, *, accepted=_cache_name):
    """Soft limits over recognized regular legacy/exact files only.

    Locked files can delay enforcement. Foreign names, linked entries and
    current-process temp files are untouched.
    """
    if not _safe_directory(directory):
        return
    entries = []
    stale_temps = []
    skipped = 0
    now = time.time()
    with os.scandir(directory) as listing:
        for entry in listing:
            temp = _TEMP_NAME.fullmatch(entry.name)
            regular = accepted(entry.name)
            if not regular and not (temp and accepted(temp[1])):
                continue
            if _linked(entry.path):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                skipped += 1
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            if regular:
                entries.append((info.st_mtime_ns, entry.name, entry.path, info.st_size))
            elif temp and int(temp[2]) != os.getpid() and now - info.st_mtime >= 3600:
                stale_temps.append(entry.path)
    total = sum(e[3] for e in entries)
    remaining = len(entries)
    for stamp, _, path, size in sorted(entries):
        if remaining <= max(0, keep) and total <= max(0, max_bytes):
            break
        try:
            if _linked(path):
                continue
            current = os.lstat(path)
            # A newer atomic replacement is not the file we selected for eviction.
            if (not stat.S_ISREG(current.st_mode) or current.st_mtime_ns != stamp
                    or current.st_size != size):
                continue
            os.remove(path)
        except OSError:
            skipped += 1
            continue
        remaining -= 1
        total -= size
    for path in stale_temps:
        try:
            if not _linked(path) and stat.S_ISREG(os.lstat(path).st_mode):
                os.remove(path)
        except OSError:
            skipped += 1
    if skipped:
        from wp_net import log
        log(f"image cache cleanup deferred {skipped} locked or changed entries")
