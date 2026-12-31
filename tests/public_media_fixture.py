"""Synthetic, network-free Commons items for public media regressions."""
import zlib


def item(name, sid=None):
    name = str(name)
    sid = sid or f"w{zlib.crc32(name.encode()) + 1}"
    filename = name + ".jpg"
    base = "https://upload.wikimedia.org/wikipedia/commons/a/ab/"
    thumb_base = "https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ab/"
    full = base + filename
    page = "https://commons.wikimedia.org/wiki/File:" + filename
    license_url = "https://creativecommons.org/publicdomain/zero/1.0/"
    author = "Synthetic test photographer"
    return dict(sid=sid, full=full, wall=full,
                thumb=thumb_base + filename + "/640px-" + filename,
                source_page=page, author=author, commons_verified=True,
                license_name="CC0 1.0", license_url=license_url,
                source_credit=f"{author} · Wikimedia Commons · CC0 1.0 · {page} · {license_url}",
                w=1920, h=1080, label=name, desc="Synthetic photograph")
