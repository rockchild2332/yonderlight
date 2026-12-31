# -*- coding: utf-8 -*-
"""Bounded, source-aware loading for the Vinyl filmstrip."""
import threading

import wp_sources as sources
from wp_provenance import asset_identity
from wp_const import CS
from wp_net import _PROXY_SEM, RequestCancelled, http_get
from wp_interactive_image import (
    _fit_cover_rounded, cancellable_slot, check_cancelled,
    decode_rgb, interactive_download, load_local_preview_rgb, write_active,
)
from wp_preview_cache import classify_image_request, local_image_path, read_active

_DEFAULT_HTTP_GET = http_get
_THUMB_BYTES = 2 * 1024 * 1024
_THUMB_PIXELS = 2_000_000


def film_identity(item):
    """Resolve the artwork before consulting any SID-based remote thumbnail."""
    url = sources.full_url(item, 1920, 1200)
    kind = classify_image_request(item, url)
    sid = str(item.get("sid") or "")
    if kind == "local":
        path = local_image_path(item, url)
        return kind, sid, path
    thumb = str(sources.thumb_url(item) or "")
    if classify_image_request(item, thumb) == "remote":
        return "remote", sid, thumb
    return ("invalid_remote" if kind == "remote" else kind), sid, ""


def load_film_frame(identity, size, event):
    """Decode and fit a single frame; local files are never remotely fetched/cached."""
    kind, sid, url = identity
    check_cancelled(event)
    if kind != "local" and kind != "remote":
        return None
    if kind == "local":
        rgb = load_local_preview_rgb(
            url, (max(640, size[0] * 2), max(360, size[1] * 2)), event, shrink=False)
    else:
        if not asset_identity(url):
            return None
        cache = sources.thumb_path(sid)
        try:
            rgb = decode_rgb(read_active(cache, event, _THUMB_BYTES), event, _THUMB_PIXELS)
        except RequestCancelled:
            raise
        except Exception:
            if not asset_identity(url):
                return None
            with cancellable_slot(_PROXY_SEM, event):
                data = interactive_download(http_get, _DEFAULT_HTTP_GET, url, event,
                                            timeout=20, retries=1)
            if not data or len(data) > _THUMB_BYTES:
                return None
            rgb = decode_rgb(data, event, _THUMB_PIXELS)
            try:
                write_active(cache, data, event)
                check_cancelled(event)
                sources._gc_thumb_cache()
            except RequestCancelled:
                raise
            except Exception:
                pass
    check_cancelled(event)
    raw = _fit_cover_rounded(rgb, size, max(3, int(5 * CS)), bg_rgb=None)
    check_cancelled(event)
    return raw


class FilmstripJobs:
    """UI thread owns the identity maps; workers receive immutable job identities."""
    def _cancel_film_jobs(self, keep=()):
        keep = set(keep)
        if not keep:
            self._clear_film_retry()
            self._film_retry_signature, self._film_retry_count = None, 0
        for identity, (event, pool) in list(self._film_inflight.items()):
            if identity not in keep:
                event.set()
                pool.cancel_pending(("vinyl_film", event))
                self._film_inflight.pop(identity, None)

    def _clear_film_retry(self):
        job = getattr(self, "_film_retry_job", None)
        self._film_retry_job = None
        if job is not None:
            try:
                self.app.root.after_cancel(job)
            except Exception:
                pass

    def _retry_film_jobs(self):
        self._film_retry_job = None
        if self._items and not getattr(self, "_artwork_paused", False):
            self._prefetch_filmstrip()

    def _prune_film_cache(self, anchor_idx):
        if len(self._film_raw) <= self._FILM_CACHE_MAX:
            return
        pos_map = {film_identity(it): i for i, it in enumerate(self._items) if it}
        ranked = sorted(self._film_raw, key=lambda key: abs(pos_map.get(key, -9999) - anchor_idx), reverse=True)
        for key in ranked[:len(self._film_raw) - self._FILM_CACHE_MAX]:
            self._film_raw.pop(key, None)

    def _prefetch_filmstrip(self, center_idx=None):
        """Load only current viewport/nearby items, cancelling superseded jobs."""
        if not self._items or getattr(self, "_artwork_paused", False):
            self._cancel_film_jobs()
            return
        app = self.app
        pool = getattr(app, "_thumb_pool", None)
        if pool is None:
            from wp_grid_helpers import ThumbPool
            if not hasattr(self, "_film_fallback_pool"):
                self._film_fallback_pool = ThumbPool(2)
            pool = self._film_fallback_pool
        fw, fh, gap = self._film_metrics()
        try:
            rw = self._film_cv.winfo_width() if self._film_cv is not None else 0
        except Exception:
            rw = 0
        vw, step = max(200, rw if rw > 10 else 600), fw + gap
        vis_i0 = max(0, self._film_scroll_x // step)
        vis_i1 = min(len(self._items), (self._film_scroll_x + vw) // step + 2)
        center = (vis_i0 + vis_i1) // 2 if center_idx is None else max(0, min(len(self._items) - 1, int(center_idx)))
        lo = max(0, vis_i0 - self._FILM_WINDOW_PAD)
        hi = min(len(self._items), vis_i1 + self._FILM_WINDOW_PAD)
        keys = [film_identity(self._items[i]) for i in sorted(range(lo, hi), key=lambda k: abs(k - center))]
        self._cancel_film_jobs(keys)
        signature = (vis_i0, vis_i1, tuple(keys), fw, fh)
        if signature != getattr(self, "_film_retry_signature", None):
            self._film_retry_signature = signature
            self._film_retry_count = 0
            self._clear_film_retry()
        rejected = False
        for key in keys:
            if not key[1] or key[0] not in ("remote", "local") or key in self._film_raw or key in self._film_inflight:
                continue
            event = threading.Event()
            self._film_inflight[key] = (event, pool)

            def load(identity=key, token=event, size=(fw, fh), anchor=center):
                raw = None
                try:
                    raw = load_film_frame(identity, size, token)
                except Exception:
                    pass
                if token.is_set():
                    return

                def commit():
                    current = self._film_inflight.get(identity)
                    if token.is_set() or current is None or current[0] is not token:
                        return
                    self._film_inflight.pop(identity, None)
                    if raw is None or raw.size != size:
                        return
                    self._film_raw[identity] = raw
                    self._prune_film_cache(anchor)
                    self._redraw_filmstrip()

                app._ui(commit)

            if not pool.submit(load, key=("vinyl_film", event)):
                self._film_inflight.pop(key, None)
                rejected = True
        if rejected and getattr(self, "_film_retry_job", None) is None and self._film_retry_count < 10:
            self._film_retry_count += 1
            try:
                self._film_retry_job = self.app.root.after(
                    min(1200, 150 * 2 ** (self._film_retry_count - 1)), self._retry_film_jobs)
            except Exception:
                pass
        elif not rejected:
            self._clear_film_retry()
            self._film_retry_count = 0
