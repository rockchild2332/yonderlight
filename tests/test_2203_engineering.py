# -*- coding: utf-8 -*-
"""Provider import independence, bounded local previews, and direct pixels."""
import io
import os
import struct
import subprocess
import sys
import tempfile
import threading
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image

SRC = Path(__file__).resolve().parents[1] / "src"
sys.path.insert(0, str(SRC))


def assert_raises(expected, func):
    try:
        func()
    except expected:
        return
    raise AssertionError(f"{expected.__name__} not raised")


with tempfile.TemporaryDirectory(prefix="wp_2203_eng_") as td:
    os.environ["APPDATA"] = os.environ["WP_DATA_DIR"] = td
    for mod, prefix, handler in (("wp_source_bing", "b", "bing_random_items"),
                                 ("wp_source_picsum", "p", "picsum_discover"),
                                 ("wp_source_skypixel", "k", "skypixel_random_items")):
        code = (f"import {mod} as provider; import wp_sources as sources; "
                f"assert sources.SOURCES[{prefix!r}]['random_fn'] is provider.{handler}")
        out = subprocess.run([sys.executable, "-B", "-c", code], cwd=SRC,
                             env=os.environ.copy(), capture_output=True, text=True, timeout=20)
        assert out.returncode == 0, (mod, out.stderr)
    print("PASS each provider imports independently, then resolves identical registry handler")

    import wp_sources as sources
    import wp_source_picsum as picsum
    import wp_grid_view as grid
    import wp_filmstrip as film
    import wp_preview_cache as cache
    import wp_interactive_image as images
    from wp_net import RequestCancelled
    with patch.object(sources, "_safe_int", return_value=246):
        assert picsum._picsum_item_from_api({"id": "1"})["w"] == 246
    print("PASS provider shared-state/monkeypatch contract")

    # PNG preserves exact RGB, local grid and filmstrip never JPEG encode or use remote SID caches.
    p = Path(td) / "local.png"
    png = Image.new("RGB", (80, 40), (13, 207, 67))
    png.save(p)
    exif = Image.Exif(); exif[274] = 6
    portrait = Path(td) / "portrait.jpg"
    png.save(portrait, "JPEG", exif=exif)
    assert images.load_local_preview_rgb(portrait).size == (40, 80)

    callbacks = []
    app = SimpleNamespace(card_w=80, card_h=40, _ui=callbacks.append)
    controller = grid.GridController(app)
    controller._cur_gen = lambda: 1
    controller.thumb_still_wanted = lambda _card: True
    mapped = {"sid": "p12", "full": str(p), "_offline": True, "_local_sid": "l12"}
    card = SimpleNamespace(_bind_gen=1, _grid_idx=None, item=mapped)
    with patch.object(Image.Image, "save", side_effect=AssertionError("must not encode")),          patch.object(grid, "load_cached_thumb", side_effect=AssertionError("remote cache")) as remote,          patch.object(grid, "http_get", side_effect=AssertionError("remote net")) as net,          patch.object(grid, "atomic_write", side_effect=AssertionError("remote write")) as write,          patch.object(grid, "build_card_normal", return_value=png) as bake,          patch.object(film, "read_active", side_effect=AssertionError("full compressed blob")) as blob:
        controller.load_thumb(mapped, card, gen=1)
        assert bake.call_count == 1 and callbacks and not remote.called and not net.called and not write.called
        assert bake.call_args.args[0].getpixel((10, 10)) == (13, 207, 67)
        frame = film.load_film_frame(film.film_identity(mapped), (60, 40), threading.Event())
        assert frame.getpixel((30,20)) == (13, 207, 67, 255) and not blob.called
    print("PASS local grid direct RGB, EXIF, filmstrip streaming without JPEG roundtrip or remote cache")

    event = threading.Event(); event.set()
    assert_raises(RequestCancelled, lambda: images.load_local_preview_rgb(p, event=event))
    with patch.object(cache, "_MAX_READ", 16):
        assert_raises(OSError, lambda: images.load_local_preview_rgb(p))
    reader = images._LocalPreviewReader(io.BytesIO(b"abcd"), 3, lambda: None)
    assert_raises(OSError, lambda: reader.read(100))
    assert_raises(OSError, lambda: reader.seek(4))
    # Tiny valid-looking header with >80 MP dimensions, never allocate the stated pixels.
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    huge = Path(td) / "huge.png"
    huge.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 10001, 8000, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", b"") + chunk(b"IEND", b""))
    assert_raises(ValueError, lambda: images.load_local_preview_rgb(huge))
    class CancelDuringRead:
        calls = 0
        def is_set(self):
            self.calls += 1
            return self.calls > 5
    token = CancelDuringRead()
    assert_raises(RequestCancelled, lambda: images.load_local_preview_rgb(p, event=token))
    assert token.calls > 5
    print("PASS local preview byte/pixel guards, seek/read bound and mid-stream cancellation")

    # Other common local formats should retain first-frame/OEXIF semantics.
    for fmt, ext in (("JPEG", "jpg"), ("PNG", "png"), ("BMP", "bmp"),
                     ("GIF", "gif"), ("TIFF", "tiff"), ("WEBP", "webp")):
        fp = Path(td) / ("sample." + ext)
        Image.new("RGB", (90, 30), (7, 123, 200)).save(fp, fmt)
        assert images.load_local_preview_rgb(fp, (45, 30)).size == (45, 15), fmt
        fp.unlink()  # Windows must release the descriptor before deletion.
    print("PASS multiple formats decode and release Windows handles")
print("RESULT ALL PASS")
