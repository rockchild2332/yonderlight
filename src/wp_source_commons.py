# -*- coding: utf-8 -*-
"""Wikimedia Commons: conservative licensed landscape discovery via Action API.

No provider key, third-party image proxy, HTML scraping or local-image access.
Only files whose Commons metadata explicitly identifies CC0 or public-domain
status, supplies creator and source page, and has no known usage restrictions
are accepted. Commons metadata is not a legal guarantee; preserve provenance.
"""
from collections import OrderedDict
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import json
import os
import random
import re
import threading
import time
import unicodedata
from urllib.parse import unquote, urlencode, urlsplit

from wp_const import APP_VERSION
from wp_net import http_get, log

API_URL = "https://commons.wikimedia.org/w/api.php"
CC0_URL = "https://creativecommons.org/publicdomain/zero/1.0/"
PD_URL = "https://creativecommons.org/publicdomain/mark/1.0/"
PD_HELP_URL = "https://commons.wikimedia.org/wiki/Help:Public_domain"
# A verified PUBLIC project URL/contact can be supplied before distribution.
# Never derive this from the user's account, documents, or settings.
PUBLIC_CONTACT = "https://github.com/rockchild2332/yonderlight"
_MAX_JSON = 2 * 1024 * 1024
_MAX_IMAGE_BYTES = 50 * 1024 * 1024
_MAX_IMAGE_PIXELS = 80_000_000
_MAX_PAGE = 20
_MAX_RESULTS = 30
_FETCH_LIMIT = 40
_CACHE_MAX = 64
_CACHE_TTL = 300.0
_EMPTY_TTL = 30.0
_MIN_INTERVAL = 1.25
_REQUEST_LOCK = threading.Lock()
_STATE_LOCK = threading.Lock()
_CACHE = OrderedDict()
_LAST_REQUEST = -1e9
_COOLDOWN_UNTIL = 0.0
# Starter gallery: File: titles verified on official Commons file pages as CC0.
# No image bytes are bundled and no grant is inferred from this list: each
# request must still pass current API metadata, creator, size and identity checks.
_CURATED_TITLES = (
    "File:Landscape with clouds.jpg",
    "File:Lake Mountain Landscape.jpg",
    "File:Forest sky.jpg",
    "File:Cloud forest undergrowth.jpg",
    "File:Mountain silhouette at sunset in Rio de Janeiro, Brazil.jpg",
    "File:Mountain Silhouette.JPG",
    "File:A lush, verdant landscape featuring a dense forest of tall trees and vibrant greenery against a cloudy, overcast sky.jpg",
    "File:Sand dunes landscape before sunset, Lençóis Maranhenses.jpg",
    "File:Ocean Beach - San Francisco, CA - 01.jpg",
    "File:Beach oman.jpg",
    "File:Rocky beach coast.jpg",
    "File:Beach0113.jpg",
    "File:MilkyWayGlacierNational.jpg",
    "File:St. Anthony Sand Dunes 02.jpg",
    "File:Landscape-sky-clouds-cloudy (23697695983).jpg",
    "File:Mountains-sunset-clouds-silhouette (23958528099).jpg",
    "File:Landscape-mountains-sky-sunset (24300570116).jpg",
)
_MIMES = ("image/jpeg", "image/png", "image/webp")


class _PlainText(HTMLParser):
    """Extract text only; foreign links/markup are never rendered."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks, self.ignored = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template"):
            self.ignored += 1
        elif not self.ignored and tag in ("br", "p", "div", "li"):
            self.chunks.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template"):
            self.ignored = max(0, self.ignored - 1)
        elif not self.ignored and tag in ("p", "div", "li"):
            self.chunks.append(" ")

    def handle_data(self, data):
        if not self.ignored:
            self.chunks.append(data)


def _plain(value, limit=160):
    if not isinstance(value, str) or len(value) > 16384:
        return ""
    p = _PlainText()
    try:
        p.feed(value)
        p.close()
    except (ValueError, AssertionError):
        return ""
    return " ".join("".join(c for c in "".join(p.chunks)
                           if unicodedata.category(c) not in ("Cc", "Cf") or c in "\n\r\t").split())[:limit]


def _value(meta, key):
    row = meta.get(key)
    if not isinstance(row, dict):
        return ""
    val = row.get("value")
    return val if isinstance(val, str) else str(val) if isinstance(val, bool) else ""


def _url_parts(value, host, *, allow_http_metadata=False):
    if not isinstance(value, str) or not 0 < len(value) <= 2048:
        return None
    # Reject URL parser discrepancies, encoded separator ambiguity, and userinfo.
    if any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in value):
        return None
    try:
        p = urlsplit(value)
        allowed = ("https", "http") if allow_http_metadata else ("https",)
        if (p.scheme not in allowed or p.hostname != host or p.username is not None
                or p.password is not None or p.port not in (None, 443 if p.scheme == "https" else 80)
                or p.query or p.fragment):
            return None
        # Avoid accepting '%2f', '%5c', '%00', traversal or double-encoded separators.
        parts = [unquote(part, errors="strict") for part in p.path.split("/")]
        if any(part in (".", "..") or any(c in part for c in ("/", "\\", "\x00", "%"))
               or any(unicodedata.category(c) in ("Cc", "Cf") for c in part) for part in parts):
            return None
        return p, parts
    except (TypeError, ValueError, UnicodeError):
        return None


def _source_identity(value, title):
    checked = _url_parts(value, "commons.wikimedia.org")
    if not checked:
        return False
    _, parts = checked
    return (len(parts) == 3 and parts[:2] == ["", "wiki"]
            and parts[2].startswith("File:")
            and parts[2].replace("_", " ") == title.replace("_", " "))


def _canonical_image_url(value, *, thumb=False):
    """Remove only Commons Action API's fixed referral tracking suffix.

    Wikimedia began adding these tags to imageinfo URLs. No other query or
    fragment is accepted; all network and persisted media URLs remain clean.
    """
    if not isinstance(value, str) or not 0 < len(value) <= 2048:
        return ""
    if "?" not in value:
        return value
    url, query = value.split("?", 1)
    expected = (
        "utm_source=commons.wikimedia.org&utm_campaign=imageinfo&utm_content="
        + ("thumbnail" if thumb else "original")
    )
    return url if query == expected else ""


def _upload_identity(value, *, thumb=False):
    # WMF T427465/T439443: as of 2026 the official thumbnail CDN moved to
    # thumb.wikimedia.org. Originals remain on upload.wikimedia.org.
    checked = _url_parts(value, "upload.wikimedia.org")
    if checked is None and thumb:
        checked = _url_parts(value, "thumb.wikimedia.org")
    if not checked:
        return None
    _, parts = checked
    if thumb:
        if len(parts) != 8 or parts[:4] != ["", "wikipedia", "commons", "thumb"]:
            return None
        h1, h2, name, variant = parts[4:]
        if not re.fullmatch(r"[0-9]{1,4}px-.+", variant):
            # Modern Wikimedia may serve a different width from the requested 640px.
            return None
        if not 1 <= int(variant.split("px-", 1)[0]) <= 1400:
            return None
        if variant.split("px-", 1)[1].casefold() != name.casefold():
            # JPEG/PNG/WebP thumbnails may legitimately gain a suffix (e.g. .jpg).
            if variant.split("px-", 1)[1].casefold() not in (name.casefold()+".jpg", name.casefold()+".png", name.casefold()+".webp"):
                return None
    else:
        if len(parts) != 6 or parts[:3] != ["", "wikipedia", "commons"]:
            return None
        h1, h2, name = parts[3:]
    if (not re.fullmatch(r"[a-f0-9]", h1) or not re.fullmatch(r"[a-f0-9]{2}", h2)
            or h2[0] != h1 or not name or not name.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
        return None
    return h1, h2, name


def _license(meta):
    """Only explicit no-attribution CC0/PD grants; fail closed on uncertainty."""
    name = _plain(_value(meta, "LicenseShortName"), 64).casefold()
    rights = _plain(_value(meta, "Copyrighted"), 32).casefold()
    required = _plain(_value(meta, "AttributionRequired"), 32).casefold()
    no = ("false", "no", "0")
    yes = ("true", "yes", "1")
    code = _plain(_value(meta, "License"), 64).casefold()
    if rights not in no + yes or required not in no:
        return None
    # Do not infer permission merely from the absence of a copyright line.
    if _value(meta, "Restrictions").strip() or _value(meta, "DeletionReason").strip():
        return None
    url = _value(meta, "LicenseUrl").strip()
    cc = _url_parts(url, "creativecommons.org", allow_http_metadata=True)
    cc_path = cc[0].path.rstrip("/") if cc else ""
    # Commons can report Copyrighted=True for a work whose holder dedicated
    # it to the public domain, while CC0 additionally grants an irrevocable
    # fallback license. Require every independent CC0 signal explicitly.
    if code in ("cc0", "cc-zero") and name in ("cc0", "cc0 1.0", "cc-zero") and (
            cc_path == "/publicdomain/zero/1.0" or re.fullmatch(r"/publicdomain/zero/1\.0/deed\.[a-zA-Z-]{1,20}", cc_path)):
        return "CC0 1.0", CC0_URL
    elif name == "public domain" and rights in no and code in ("pd", "pdm", "public-domain"):
        if (cc_path == "/publicdomain/mark/1.0" or
                re.fullmatch(r"/publicdomain/mark/1\.0/deed\.[a-zA-Z-]{1,20}", cc_path)):
            return "Public domain", PD_URL
        commons = _url_parts(url, "commons.wikimedia.org", allow_http_metadata=True)
        if commons and commons[0].path.rstrip("/") == "/wiki/Help:Public_domain":
            return "Public domain", PD_HELP_URL
    return None


def _int(value):
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _to_item(page):
    """Validate a single Action API page and its source/license, fail closed."""
    if not isinstance(page, dict) or page.get("missing") is not None or page.get("ns") != 6:
        return None
    pid, title = _int(page.get("pageid")), page.get("title")
    if not 0 < pid <= 9_999_999_999_999 or not isinstance(title, str) or not title.startswith("File:"):
        return None
    infos = page.get("imageinfo")
    if not isinstance(infos, list) or not infos or not isinstance(infos[0], dict):
        return None
    info = infos[0]
    w, h, size = (_int(info.get(k)) for k in ("width", "height", "size"))
    if (info.get("mime") not in _MIMES or not 1920 <= w or not 1080 <= h
            or not 1.15 <= w / h <= 4 or w * h > _MAX_IMAGE_PIXELS
            or not 0 < size <= _MAX_IMAGE_BYTES):
        return None
    tw, th = (_int(info.get(k)) for k in ("thumbwidth", "thumbheight"))
    if not 1 <= tw <= 1400 or not 1 <= th <= 1400 or tw * th > 2_000_000:
        return None
    tmime = info.get("thumbmime")
    if tmime is not None and tmime not in _MIMES:
        return None
    full = _canonical_image_url(info.get("url", ""))
    thumb = _canonical_image_url(info.get("thumburl", ""), thumb=True)
    source = info.get("descriptionurl", "")
    identity = _upload_identity(full)
    if not identity or identity != _upload_identity(thumb, thumb=True) or not _source_identity(source, title):
        return None
    if identity[2].replace("_", " ") != title[5:].replace("_", " "):
        return None
    meta = info.get("extmetadata")
    if not isinstance(meta, dict):
        return None
    license_info = _license(meta)
    author = _plain(_value(meta, "Artist"), 180)
    if not license_info or not author or author.casefold() in ("unknown", "anonymous", "not known", "n/a", "none", "unknown author"):
        return None
    license_name, license_url = license_info
    label = re.sub(r"\.(?:jpg|jpeg|png|webp)$", "", title[5:], flags=re.I).replace("_", " ")
    label = _plain(label, 128)
    if not label:
        return None
    # 'desc' intentionally empty: use the local poetic mood fallback instead of
    # borrowing prose from a separately licensed metadata description page.
    credit = f"{author} · Wikimedia Commons · {license_name} · {source} · {license_url}"
    return {
        "sid": "w" + str(pid), "label": label, "author": author, "source_page": source,
        "thumb": thumb, "full": full, "wall": full, "w": w, "h": h, "desc": "",
        "license_name": license_name, "license_url": license_url, "source_credit": credit,
        "commons_verified": True,
    }


def _query_text(query):
    if not isinstance(query, str):
        return None
    q = " ".join(query.strip().split())[:160]
    # Do not send paths, e-mail addresses, URLs or pasted private identifiers.
    if re.search(r"[\\/@]|(?:[A-Za-z]:)|(?:\bhttps?:)|(?:\bfile:)", q, re.I):
        return None
    if any(unicodedata.category(c) in ("Cc", "Cf") for c in q):
        return None
    # Treat user input as regular words, not advanced search operators; keep CJK.
    q = " ".join(re.sub(r"[^\w\s\-'’]", " ", q).split())
    return q or "landscape scenery"


def _public_ua():
    contact = (PUBLIC_CONTACT or os.environ.get("YONDERLIGHT_COMMONS_CONTACT", "")).strip()
    if len(contact) <= 180 and contact and not re.search(r"[\r\n()]", contact):
        # This variable is explicit release configuration, not any account lookup.
        # Only public HTTPS project URL or intentionally configured email format.
        if re.fullmatch(r"https://[A-Za-z0-9._~:/?%#=&+\-]+", contact) or re.fullmatch(r"[^\s@]+@[^\s@]+\.[A-Za-z]{2,}", contact):
            return f"Yonderlight/{APP_VERSION} ({contact})"
    return f"Yonderlight/{APP_VERSION} (wallpaper browser; Wikimedia Commons)"


def _retry_after(exc):
    headers = getattr(exc, "headers", {}) or {}
    raw = headers.get("Retry-After", "")
    try:
        if str(raw).isdigit():
            return min(7 * 86400, max(60, int(raw)))
        if raw:
            return min(7 * 86400, max(60, parsedate_to_datetime(str(raw)).timestamp() - time.time()))
    except (ValueError, TypeError, OverflowError):
        pass
    return 300 if getattr(exc, "code", 0) == 429 else 60


def _remember(key, results):
    with _STATE_LOCK:
        _CACHE[key] = (time.monotonic() + (_CACHE_TTL if results else _EMPTY_TTL),
                       tuple(dict(i) for i in results))
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


def _cached(key):
    with _STATE_LOCK:
        row = _CACHE.get(key)
        if row and row[0] > time.monotonic():
            _CACHE.move_to_end(key)
            return [dict(i) for i in row[1]]
        if row:
            _CACHE.pop(key, None)
    return None


def _request_catalog(query, page, *, curated=False):
    global _LAST_REQUEST, _COOLDOWN_UNTIL
    key = ("curated",) if curated else ("search", query.casefold(), page)
    cached = _cached(key)
    if cached is not None:
        return cached
    # Do not build an unbounded queue when a user scrolls/searches repeatedly.
    if not _REQUEST_LOCK.acquire(timeout=0.75):
        return _cached(key) or []
    try:
        cached = _cached(key)
        if cached is not None:
            return cached
        with _STATE_LOCK:
            now = time.monotonic()
            if now < _COOLDOWN_UNTIL:
                return []
            wait = max(0.0, _LAST_REQUEST + _MIN_INTERVAL - now)
        if wait:
            time.sleep(min(wait, _MIN_INTERVAL))
        with _STATE_LOCK:
            _LAST_REQUEST = time.monotonic()
        params = {
            "action": "query", "format": "json", "formatversion": 2, "maxlag": 5,

            "prop": "imageinfo", "iiprop": "url|size|mime|thumbmime|extmetadata",
            "iiurlwidth": 640, "iiextmetadatalanguage": "en",
            "iiextmetadatafilter": "License|LicenseShortName|LicenseUrl|Copyrighted|AttributionRequired|Restrictions|Artist|DeletionReason",
        }
        if curated:
            # Direct metadata lookup is cheap and does not invoke CirrusSearch.
            params["titles"] = "|".join(_CURATED_TITLES)
        else:
            params.update({
                "generator": "search", "gsrnamespace": 6, "gsrlimit": _FETCH_LIMIT,
                "gsroffset": (page - 1) * _FETCH_LIMIT,
                "gsrsearch": f'{query} filetype:bitmap filew:>1919 fileh:>1079 incategory:"CC-Zero"',
            })
        url = API_URL + "?" + urlencode(params)
        try:
            raw = http_get(url, timeout=8, retries=0, _dns_retry=0, _proxy_retry=0,
                           headers={"User-Agent": _public_ua(), "Accept": "application/json"})
            if not isinstance(raw, (bytes, bytearray)) or len(raw) > _MAX_JSON:
                raise ValueError("Commons response exceeds JSON limit")
            decoded = json.loads(raw.decode("utf-8"))
            if not isinstance(decoded, dict) or decoded.get("error") or decoded.get("errors"):
                raise ValueError("Commons API returned an error")
            pages = decoded.get("query", {}).get("pages", [])
            if not isinstance(pages, list) or len(pages) > (len(_CURATED_TITLES) if curated else _FETCH_LIMIT):
                raise ValueError("Commons returned invalid page list")
        except Exception as exc:
            with _STATE_LOCK:
                _COOLDOWN_UNTIL = max(_COOLDOWN_UNTIL, time.monotonic() + _retry_after(exc))
            close = getattr(exc, "close", None)
            if close:
                try:
                    close()
                except Exception:
                    pass
            log("Wikimedia Commons metadata unavailable; retry cooldown")
            return []
        results, seen = [], set()
        titles = {t.replace("_", " "): i for i, t in enumerate(_CURATED_TITLES)} if curated else None
        ordered = {}
        for raw_page in pages:
            if titles is not None:
                raw_title = raw_page.get("title") if isinstance(raw_page, dict) else None
                if not isinstance(raw_title, str) or raw_title.replace("_", " ") not in titles:
                    continue
            item = _to_item(raw_page)
            if item and item["sid"] not in seen:
                seen.add(item["sid"])
                if titles is None:
                    results.append(item)
                else:
                    ordered[titles[raw_title.replace("_", " ")]] = item
        if titles is not None:
            results = [ordered[i] for i in sorted(ordered)]
        _remember(key, results)
        return [dict(i) for i in results]
    finally:
        _REQUEST_LOCK.release()


def commons_search(query="", n=12, page=1):
    q = _query_text(query)
    count = min(_MAX_RESULTS, max(0, _int(n)))
    page = min(_MAX_PAGE, max(1, _int(page)))
    if q is None or not count:
        return []
    if not query.strip():
        if (page - 1) * count >= len(_CURATED_TITLES):
            return []
        pool = _request_catalog("", 1, curated=True)
        return pool[(page - 1) * count:page * count]
    # A keyword query must not quietly substitute unrelated curated images.
    return _request_catalog(q, page)[:count]


def commons_random(n=12, exclude=None):
    count = min(_MAX_RESULTS, max(0, _int(n)))
    if not count:
        return []
    pool = _request_catalog("", 1, curated=True)
    if not pool:
        return []
    excluded = set(exclude or ())
    fresh = [i for i in pool if i["sid"] not in excluded]
    seen = [i for i in pool if i["sid"] in excluded]
    random.shuffle(fresh)
    random.shuffle(seen)
    return (fresh + seen)[:count]


def commons_status():
    with _STATE_LOCK:
        return "冷却中" if time.monotonic() < _COOLDOWN_UNTIL else "就绪"
