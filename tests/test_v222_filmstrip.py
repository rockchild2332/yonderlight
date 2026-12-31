"""Offline filmstrip identities, bounded loading and stale callback isolation."""
import io
import os
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from public_media_fixture import item

with tempfile.TemporaryDirectory(prefix="wp_filmstrip_") as td:
    os.environ["WP_DATA_DIR"] = os.environ["APPDATA"] = td
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    import wp_filmstrip as film
    import wp_sources as sources

    def jpeg(color):
        b = io.BytesIO()
        Image.new("RGB", (100, 70), color).save(b, "JPEG")
        return b.getvalue()

    def red_dominant(image):
        r, g, b, a = image.getpixel((30, 20))
        return r > g and r > b and a == 255

    def green_dominant(image):
        r, g, b, a = image.getpixel((30, 20))
        return g > r and g > b and a == 255

    red, green = jpeg((220, 10, 10)), jpeg((10, 220, 10))
    local_path = Path(td) / "local.jpg"
    local_path.write_bytes(green)
    remote = item("Filmstrip", sid="w234")
    mapped = dict(remote, full=str(local_path), _local_sid="l123", _offline=True)
    missing = dict(remote, _offline=True)
    rkey, lkey, mkey = map(film.film_identity, (remote, mapped, missing))
    assert rkey[0] == "remote" and lkey[0] == "local" and mkey[0] == "missing_local"
    assert len({rkey, lkey, mkey}) == 3
    cache = Path(sources.thumb_path(remote["sid"]))
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_bytes(red)
    with patch.object(film, "http_get", side_effect=AssertionError("local/cached path used network")) as net:
        assert green_dominant(film.load_film_frame(lkey, (60, 40), threading.Event()))
        assert red_dominant(film.load_film_frame(rkey, (60, 40), threading.Event()))
        assert film.load_film_frame(mkey, (60, 40), threading.Event()) is None
        assert not net.called and cache.read_bytes() == red
    print("PASS same SID local/remote/missing source isolated")
    cache.write_bytes(b"corrupt")
    with patch.object(film, "http_get", return_value=red) as fetch:
        assert red_dominant(film.load_film_frame(rkey, (60, 40), threading.Event()))
        assert fetch.call_count == 1 and fetch.call_args.args == (remote["thumb"],) and cache.read_bytes() == red
    print("PASS corrupt remote thumbnail repaired only from remote")
    cache.unlink()
    with patch.object(film, "http_get", return_value=b"x" * (2 * 1024 * 1024 + 1)):
        assert film.load_film_frame(rkey, (60, 40), threading.Event()) is None
        assert not cache.exists()
    print("PASS oversized thumbnail rejected before cache")

    class Queue:
        def __init__(self):
            self.jobs = {}
        def submit(self, fn, key):
            self.jobs[key] = fn
            return True
        def cancel_pending(self, key):
            return self.jobs.pop(key, None) is not None

    class Harness(film.FilmstripJobs):
        _FILM_WINDOW_PAD = 1
        _FILM_CACHE_MAX = 5
        def __init__(self):
            self.queue = Queue()
            self.callbacks = []
            self.app = SimpleNamespace(_thumb_pool=self.queue, _ui=self.callbacks.append)
            self._items = [remote]
            self._film_cv = None
            self._film_scroll_x = self._idx = 0
            self._film_inflight = {}
            self._film_raw = {}
            self.draws = 0
        def _film_metrics(self):
            return 60, 40, 5
        def _redraw_filmstrip(self):
            self.draws += 1

    h = Harness()
    h._prefetch_filmstrip()
    old_event, _ = h._film_inflight[rkey]
    stale = h.queue.jobs.pop(("vinyl_film", old_event))
    with patch.object(film, "load_film_frame", return_value=Image.new("RGBA", (60, 40))):
        stale()
    assert len(h.callbacks) == 1
    h._items = [mapped]
    h._prefetch_filmstrip()
    assert old_event.is_set() and rkey not in h._film_inflight and lkey in h._film_inflight
    h.callbacks.pop()()
    assert not h._film_raw and not h.draws
    event, _ = h._film_inflight[lkey]
    h.queue.jobs.pop(("vinyl_film", event))()
    h.callbacks.pop()()
    assert green_dominant(h._film_raw[lkey]) and rkey not in h._film_raw and h.draws == 1
    h._film_raw.clear()
    h._items = [remote]
    h._prefetch_filmstrip()
    event, _ = h._film_inflight[rkey]
    h._cancel_film_jobs()
    assert event.is_set() and not h.queue.jobs and not h._film_inflight
    print("PASS stale commit suppressed and queued fetch cancelled")
    h = Harness()
    h._items = [item(f"Frame{i}", sid=f"w{i+1}") for i in range(1000)]
    h._film_scroll_x = 500 * 65
    h._prefetch_filmstrip()
    visible = {int(k[1][1:])-1 for k in h._film_inflight}
    assert 500 in visible and min(visible) >= 499 and max(visible) < 520
    assert len(visible) < 25 and 0 not in visible
    h._cancel_film_jobs()
    print("PASS thousand-item distant scroll queues visible neighborhood only")
print("RESULT ALL PASS")
