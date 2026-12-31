# -*- coding: utf-8 -*-
"""Public edition: narrow Commons provenance and asset identity checks."""
import hashlib
import re
import unicodedata
from urllib.parse import urlsplit, unquote

_CC0 = "https://creativecommons.org/publicdomain/zero/1.0/"
_PD = "https://creativecommons.org/publicdomain/mark/1.0/"
_PD_HELP = "https://commons.wikimedia.org/wiki/Help:Public_domain"
_LICENSES = {"CC0 1.0": (_CC0,), "Public domain": (_PD, _PD_HELP)}
_MAX_PROVENANCE_BYTES = 50 * 1024 * 1024


def valid_fingerprint(raw):
    if not isinstance(raw, dict):
        return {}
    size, sha = raw.get("size"), raw.get("sha256")
    if (not isinstance(size, int) or isinstance(size, bool) or not 0 < size <= _MAX_PROVENANCE_BYTES
            or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)):
        return {}
    return {"size": size, "sha256": sha}


def content_fingerprint(data):
    if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= _MAX_PROVENANCE_BYTES:
        return {}
    return {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _parts(url, host):
    if not isinstance(url, str) or not 0 < len(url) <= 2048:
        return None
    if any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in url):
        return None
    try:
        u = urlsplit(url)
        if (u.scheme != "https" or u.hostname != host or u.username is not None
                or u.password is not None or u.port not in (None, 443) or u.query or u.fragment):
            return None
        pieces = [unquote(x, errors="strict") for x in u.path.split("/")]
        if any(x in (".", "..") or any(y in x for y in ("/", "\\", "%"))
               or any(unicodedata.category(c) in ("Cc", "Cf") for c in x) for x in pieces):
            return None
        return pieces
    except (ValueError, UnicodeError):
        return None


def asset_identity(url):
    """Identity shared by exact Commons original and supported raster thumbnail."""
    pieces = _parts(url, "upload.wikimedia.org")
    is_original_host = bool(pieces)
    if not pieces:
        pieces = _parts(url, "thumb.wikimedia.org")
    if not pieces:
        return None
    if is_original_host and len(pieces) == 6 and pieces[:3] == ["", "wikipedia", "commons"]:
        h1, h2, name = pieces[3:]
    elif len(pieces) == 8 and pieces[:4] == ["", "wikipedia", "commons", "thumb"]:
        h1, h2, name, variant = pieces[4:]
        m = re.fullmatch(r"([0-9]{1,4})px-(.+)", variant)
        if not m or not 1 <= int(m[1]) <= 1400 or m[2].casefold() not in (
                name.casefold(), name.casefold()+".jpg", name.casefold()+".png", name.casefold()+".webp"):
            return None
    else:
        return None
    if not re.fullmatch(r"[0-9a-f]", h1) or not re.fullmatch(r"[0-9a-f]{2}", h2) or h2[0] != h1:
        return None
    if not name.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return None
    return h1, h2, name


def verified_provenance(item):
    """Canonical source credit, or {} when provenance is absent/unverified."""
    if not isinstance(item, dict) or item.get("commons_verified") is not True:
        return {}
    sid = item.get("commons_sid") or item.get("sid", "")
    if not isinstance(sid, str) or not re.fullmatch(r"w[1-9][0-9]{0,12}", sid):
        return {}
    actual_sid = item.get("sid")
    if isinstance(actual_sid, str) and actual_sid.startswith("w") and actual_sid != sid:
        return {}
    page = item.get("source_page")
    parts = _parts(page, "commons.wikimedia.org")
    if not parts or len(parts) != 3 or parts[:2] != ["", "wiki"] or not parts[2].startswith("File:"):
        return {}
    if not parts[2][5:].lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
        return {}
    author = item.get("author")
    name, url = item.get("license_name"), item.get("license_url")
    if not isinstance(author, str) or not 0 < len(author.strip()) <= 180:
        return {}
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in author):
        return {}
    if not isinstance(name, str) or url not in _LICENSES.get(name, ()):
        return {}
    return {"commons_verified": True, "commons_sid": sid, "author": author.strip(),
            "source_page": page, "license_name": name, "license_url": url,
            "source_credit": f"{author.strip()} · Wikimedia Commons · {name} · {page} · {url}"}


def verified_asset(item, url):
    """Require a verified remote item, exact locator and matching source filename."""
    proof = verified_provenance(item)
    if not proof or item.get("sid") != proof["commons_sid"]:
        return False
    if url not in tuple(item.get(k) for k in ("full", "thumb", "wall", "thumb_fb")):
        return False
    identity = asset_identity(url)
    page = _parts(proof["source_page"], "commons.wikimedia.org")
    if not identity or identity[2].replace("_", " ") != page[2][5:].replace("_", " "):
        return False
    full_parts = _parts(item.get("full"), "upload.wikimedia.org")
    if not full_parts or len(full_parts) != 6 or full_parts[:3] != ["", "wikipedia", "commons"]:
        return False
    original = asset_identity(item.get("full"))
    return original is not None and identity == original
