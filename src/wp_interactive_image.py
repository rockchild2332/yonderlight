# -*- coding: utf-8 -*-
"""Interactive image rendering and cooperation helpers (no UI or global cancellation)."""
import contextlib
import io
import os
import stat
from PIL import Image, ImageOps
from wp_net import RequestCancelled
from wp_render import _rounded_mask
from wp_const import atomic_write


def check_cancelled(event):
    if event.is_set():
        raise RequestCancelled("interactive image request superseded")


@contextlib.contextmanager
def cancellable_slot(semaphore, event):
    # Avoid holding a worker in a semaphore wait after the artwork has changed.
    while True:
        check_cancelled(event)
        if semaphore.acquire(timeout=0.05):
            break
    try:
        check_cancelled(event)
        yield
    finally:
        semaphore.release()


def interactive_download(download, default_download, url, event, **kwargs):
    """Old injected download signatures remain valid; production honors cancel_event."""
    check_cancelled(event)
    if download is default_download:
        kwargs["cancel_event"] = event
    data = download(url, **kwargs)
    check_cancelled(event)
    return data


def write_active(path, data, event, writer=atomic_write):
    # Abort atomic_write before commit if superseded during the write.
    check_cancelled(event)
    # Production atomic_write checks again after close/flush, immediately before replace.
    opts = {"before_replace": lambda: check_cancelled(event)} if writer is atomic_write else {}
    with writer(path, **opts) as stream:
        check_cancelled(event)
        stream.write(data)
        check_cancelled(event)


def check_preview_pixels(image, limit=80_000_000):
    """Bound interactive image decode memory using dimensions before loading pixels."""
    w, h = image.size
    if w < 1 or h < 1 or w * h > limit:
        raise ValueError("image exceeds preview pixel limit")


class _LocalPreviewReader:
    """A seekable Pillow stream with cancellation and a compressed-file bound."""
    def __init__(self, stream, limit, check):
        self.stream, self.limit, self.check = stream, limit, check

    def _read(self, reader, size):
        self.check()
        remaining = self.limit - self.tell()
        data = reader(remaining + 1 if size < 0 else min(size, remaining + 1))
        self.check()
        if len(data) > remaining:
            raise OSError("image file exceeds preview byte limit")
        return data

    def read(self, size=-1):
        return self._read(self.stream.read, size)

    def readline(self, size=-1):
        return self._read(self.stream.readline, size)

    def tell(self):
        return self.stream.tell()

    def seek(self, offset, whence=0):
        self.check()
        pos = self.stream.seek(offset, whence)
        if not 0 <= pos <= self.limit:
            raise OSError("image seek exceeds preview byte limit")
        return pos

    def close(self):
        pass  # surrounding with block owns the descriptor


def load_local_preview_rgb(path, size=(640, 720), event=None, *, shrink=True):
    """Decode local previews directly from file; no JPEG round trip or remote cache."""
    from wp_preview_cache import _MAX_READ
    def check():
        if event is not None:
            check_cancelled(event)
    check()
    if not os.path.isfile(path):
        raise OSError("image file missing or not a regular file")
    with open(path, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_READ:
            raise OSError("not a regular preview file or exceeds preview byte limit")
        with Image.open(_LocalPreviewReader(stream, _MAX_READ, check)) as im:
            check_preview_pixels(im)
            im.draft("RGB", size)
            ImageOps.exif_transpose(im, in_place=True)
            if shrink:
                im.thumbnail(size)
            rgb = im.convert("RGB")
        if os.fstat(stream.fileno()).st_size > _MAX_READ:
            raise OSError("image file exceeds preview byte limit")
    check()
    return rgb


def local_thumb_bytes(path, width, height, event):
    """Same EXIF and JPEG thumbnail recipe without the old helper's early disk write."""
    check_cancelled(event)
    with Image.open(path) as im:
        check_preview_pixels(im)
        fixed = ImageOps.exif_transpose(im)
        fixed.thumbnail((width, height * 2))
        img = fixed if fixed.mode in ("RGB", "L") else fixed.convert("RGB")
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=82)
        result = buf.getvalue()
    check_cancelled(event)
    return result


def decode_rgb(data, event, pixel_limit=80_000_000, *, orient=False):
    check_cancelled(event)
    with Image.open(io.BytesIO(data)) as im:
        check_preview_pixels(im, pixel_limit)
        rgb = (ImageOps.exif_transpose(im) if orient else im).convert("RGB")
    check_cancelled(event)
    return rgb


def _fit_cover_rounded(img_rgb, size, radius, bg_rgb=None):
    """按 cover 方式裁切缩放并贴上抗锯齿圆角蒙版；bg_rgb=None 时输出透明四角 RGBA。"""
    W, H = max(2, int(size[0])), max(2, int(size[1]))
    pic = img_rgb if img_rgb.mode == "RGB" else img_rgb.convert("RGB")
    iw, ih = pic.size
    scale = max(W / max(1, iw), H / max(1, ih))
    nw, nh = max(W, int(iw * scale)), max(H, int(ih * scale))
    x0, y0 = (nw - W) // 2, (nh - H) // 2
    # Small images preserve exact legacy interpolation; large covers avoid huge intermediate rasters.
    if iw * ih <= 300_000 and nw * nh <= 800_000:
        pic = pic.resize((nw, nh), Image.LANCZOS).crop((x0, y0, x0 + W, y0 + H))
    else:
        src_box = (x0 * iw / nw, y0 * ih / nh, min(iw, (x0 + W) * iw / nw), min(ih, (y0 + H) * ih / nh))
        pic = pic.resize((W, H), Image.LANCZOS, box=src_box)
    mask = _rounded_mask((W, H), radius=radius)
    if bg_rgb is None:
        rgba = pic.convert("RGBA")
        rgba.putalpha(mask)
        return rgba
    out = Image.new("RGB", (W, H), bg_rgb)
    out.paste(pic, (0, 0), mask)
    return out
