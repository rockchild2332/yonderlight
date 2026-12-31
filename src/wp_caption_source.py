"""Bounded, anonymous enrichment for the single public photo on screen."""
from collections import deque
from html.parser import HTMLParser
from http.client import HTTPException
import json
import os
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from wp_latest_jobs import LatestJobPool

_ID = r"[A-Za-z0-9_-]{11}"
_UNS = re.compile(r"/photos/(?:[A-Za-z0-9_-]{1,180}-)?(" + _ID + r")/?\Z", re.ASCII)
_PEX = re.compile(r"/photo/(?:[A-Za-z0-9-]{1,180}-)?([1-9][0-9]{0,13})/?\Z", re.ASCII)
_HEAD_LIMIT = 384 * 1024
_LIMIT = 192
_POOL = LatestJobPool(1, "wp-photo-caption")


def canonical_photo(url):
    """Drop human-readable slugs. No query, fragments, credentials, ports or non-photo paths."""
    if not isinstance(url, str) or len(url) > 320 or not re.fullmatch(
            r"https://[A-Za-z0-9./_-]+", url, re.ASCII):
        return ""
    p = urlsplit(url)
    if p.netloc in ("unsplash.com", "www.unsplash.com"):
        m = _UNS.fullmatch(p.path)
        return "https://unsplash.com/photos/" + m[1] if m else ""
    if p.netloc in ("pexels.com", "www.pexels.com"):
        m = _PEX.fullmatch(p.path)
        return "https://www.pexels.com/photo/" + m[1] + "/" if m else ""
    return ""


def _public_sid(item):
    if not isinstance(item, dict) or item.get("local_path") or item.get("_local_sid") or item.get("_offline") or item.get("_src") == "mine":
        return ""
    for field in ("full", "thumb"):
        value = item.get(field)
        if value and (not isinstance(value, str) or not value.startswith(("https://", "http://"))):
            return ""
    sid = item.get("sid")
    if not isinstance(sid, str) or len(sid) > 48:
        return ""
    return sid


def public_page(item):
    sid = _public_sid(item)
    if re.fullmatch(r"p[0-9]{1,12}", sid, re.ASCII):
        url = canonical_photo(item.get("source_page"))
        return url if url.startswith("https://unsplash.com/photos/") else ""
    if re.fullmatch("n" + _ID, sid, re.ASCII):
        return "https://unsplash.com/photos/" + sid[1:]
    if re.fullmatch(r"x[1-9][0-9]{0,13}", sid, re.ASCII):
        return "https://www.pexels.com/photo/" + sid[1:] + "/"
    return ""


def photo_token(item):
    page = public_page(item)
    if page:
        return page
    sid = _public_sid(item)
    # A saved card from an older build may not carry its catalogue's original URL.
    return sid if re.fullmatch(r"p[0-9]{1,12}", sid) and not item.get("source_page") else ""


class _Catalog:
    """Read only the existing provider index, never the user's photo library. Never fetch a list."""
    def __init__(self):
        self.snapshot = (None, {})

    def get(self, sid, path):
        if not re.fullmatch(r"p[0-9]{1,12}", sid):
            return ""
        try:
            st = os.stat(path)
            stamp = (str(path), st.st_size, st.st_mtime_ns)
            prev_stamp, pages = self.snapshot
            if stamp != prev_stamp:
                if not 0 < st.st_size <= 3 * 1024 * 1024:
                    return ""
                with open(path, "rb") as f:
                    data = f.read(3 * 1024 * 1024 + 1)
                if len(data) > 3 * 1024 * 1024:
                    return ""
                rows = json.loads(data)
                if not isinstance(rows, list) or len(rows) > 10000:
                    return ""
                pages = {}
                for row in rows:
                    if isinstance(row, dict):
                        key = "p" + str(row.get("id", ""))
                        url = public_page({"sid": key, "source_page": row.get("url")})
                        if url:
                            pages[key] = url
                self.snapshot = (stamp, pages)
            return pages.get(sid, "")
        except (ValueError, OSError, RecursionError):
            return ""


_CATALOG = _Catalog()


def _page_for_token(token):
    if token and re.fullmatch(r"p[0-9]{1,12}", token):
        from wp_sources import CATALOG_FILE
        return _CATALOG.get(token, CATALOG_FILE)
    return canonical_photo(token)


def original_page(item):
    """Manual 'open source' action: may consult the existing small provider index."""
    return _page_for_token(photo_token(item))


# Photo services often emit an advert or keyword list instead of a photo caption.
_JUNK = re.compile(r"https?://|www\.|(?:^|\s)@[A-Za-z0-9_]|[<>]|"
                   r"download|royalty.free|high.quality|high.resolution|stock (?:photo|image)|"
                   r"free (?:photo|image|picture)|on (?:unsplash|pexels)|beautiful free|"
                   r"premium (?:photo|image)|explore .*photos|subscribe|sign (?:up|in)|"
                   r"buy .*(?:print|image)|more (?:photos|images)|(?:photo|image|photograph) by |"
                   r"are you (?:a )?human|verify (?:you|that)|captcha|temporarily unavailable|"
                   r"^\s*(?:unsplash\+?|pexels|just a moment|access denied|not found|forbidden)\s*[!.…]*$",
                   re.I)


def clean_phrase(value):
    if not isinstance(value, str) or len(value) > 1200:
        return ""
    s = " ".join(value.split())
    # Common provider suffix on og:title (metadata, not part of photographer's text).
    s = re.sub(r"\s+(?:[-–—|·]\s*)?(?:(?:HD|Free|Premium)\s+){0,2}(?:[a-z]+\s+){0,2}"
               r"(?:Photo|Picture|Image)(?:graph)?(?:\s+by .{1,45})?\s+on\s+(?:Unsplash|Pexels)\s*$",
               "", s, flags=re.I)
    s = re.sub(r"\s+[-–—|·]\s*(?:Unsplash|Pexels)(?:\.com)?\s*$", "", s, flags=re.I).strip(" |–—")
    if not 6 <= len(s) <= 450 or _JUNK.search(s) or len(s.split(",")) > 5:
        return ""
    return s[:240].rstrip()


class _Head(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.metadata = {}
        self.done = False
        self.ldblocks = []
        self._in_ld = False

    def handle_data(self, data):
        if self._in_ld and not self.done and len(data) <= 64000 and len(self.ldblocks) < 4:
            self.ldblocks.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.done = True
        if self.done:
            return
        a = dict(attrs)
        if tag == "script":
            self._in_ld = (a.get("type") or "").lower() == "application/ld+json"
        if tag != "meta":
            return
        k = (a.get("property") or a.get("name") or "").lower()
        if k in ("og:title", "og:description", "description", "og:url"):
            self.metadata.setdefault(k, a.get("content") or "")

    def handle_endtag(self, tag):
        if tag == "head":
            self.done = True
        if tag == "script":
            self._in_ld = False


def _photo_schema(block, page):
    # Do not use a profile, a gallery, recommendations, or the first image in a list.
    try:
        obj = json.loads(block)
    except (ValueError, RecursionError):
        return ""
    if not isinstance(obj, dict):
        return ""
    candidates = obj.get("@graph", [obj])
    if not isinstance(candidates, list):
        return ""
    for data in candidates[:32]:
        if not isinstance(data, dict) or data.get("@type") not in ("ImageObject", "Photograph"):
            continue
        entity = data.get("mainEntityOfPage")
        if isinstance(entity, dict):
            entity = entity.get("@id")
        # Require the actual public photo ID, not just an image CDN, to establish ownership.
        ids = (entity, data.get("url"), data.get("@id"))
        if not any(canonical_photo(v) == page for v in ids):
            continue
        for field in ("caption", "description", "name"):
            value = clean_phrase(data.get(field))
            if value:
                return value
    return ""


def extract_phrase(body, expected):
    page = canonical_photo(expected)
    if not page:
        return ""
    parser = _Head()
    parser.feed(body[:_HEAD_LIMIT].decode("utf-8", "replace"))
    fields = parser.metadata
    if fields.get("og:url") and canonical_photo(fields["og:url"]) != page:
        return ""
    for raw in parser.ldblocks:
        value = _photo_schema(raw, page)
        if value:
            return value
    # A reachable photo URL can still return a generic consent, search or error page.
    # Only independently photo-bound schema can be trusted without a matching og:url.
    if canonical_photo(fields.get("og:url")) != page:
        return ""
    for key in ("og:description", "description", "og:title"):
        value = clean_phrase(fields.get(key))
        if value:
            return value
    return ""


class _PhotoRedirect(urllib.request.HTTPRedirectHandler):
    max_redirections = 2
    max_repeats = 1

    def __init__(self, page):
        super().__init__()
        self.page = page

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if canonical_photo(newurl) != self.page:
            raise urllib.error.URLError("not this public photo")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_phrase(page):
    """No cookies, API keys, referer, image bytes, or local/user identifiers."""
    if not page or canonical_photo(page) != page:
        return ""
    from wp_net import maybe_refresh_proxy_config, _get_ssl_ctx
    # Recheck the configured proxy on the existing background worker. Keep a
    # dedicated opener: the main HTTP client permits general redirects.
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler(maybe_refresh_proxy_config() or {}),
        urllib.request.HTTPSHandler(context=_get_ssl_ctx()), _PhotoRedirect(page))
    req = urllib.request.Request(page, headers={"User-Agent": "EchoWallpaper/2 (public photo caption)",
                                               "Accept": "text/html", "Accept-Encoding": "identity"})
    deadline = time.monotonic() + 6
    with opener.open(req, timeout=3) as rsp:
        if (canonical_photo(rsp.geturl()) != page or rsp.getcode() != 200
                or rsp.headers.get_content_type() != "text/html"
                or rsp.headers.get("Content-Encoding", "identity").lower() != "identity"):
            return ""
        data = bytearray()
        while time.monotonic() < deadline and len(data) < _HEAD_LIMIT:
            old = len(data)
            part = rsp.read1(min(16384, _HEAD_LIMIT - old))
            if not part:
                break
            data.extend(part)
            if b"</head" in data[max(0, old-8):].lower():
                break
        return extract_phrase(data, page)


class Resolver:
    """Accessed on a single background worker only. Cache stores public URL, phrase, expiry."""
    def __init__(self, path=None, fetch=fetch_phrase, clock=time.time):
        self.path, self.fetch, self.clock = path, fetch, clock
        self.entries = None
        self.calls, self.pause, self.retry_after = {}, {}, {}

    def _load(self):
        self.entries = {}
        try:
            if self.path is None:
                from wp_const import DATA_DIR
                self.path = os.path.join(DATA_DIR, "public_caption_cache.json")
            with open(self.path, "rb") as stream:
                data = stream.read(256 * 1024 + 1)
            if len(data) > 256 * 1024:
                return
            rows = json.loads(data)
            if not isinstance(rows, dict):
                return
            now = self.clock()
            for k, v in list(rows.items())[-_LIMIT:]:
                # In 2.20.2 an empty two-field record might mean a network failure.
                # Retain verified phrases, but only trust marked authoritative negatives.
                if (canonical_photo(k) == k and k and isinstance(v, list) and len(v) in (2, 3)
                        and isinstance(v[0], (int, float)) and now < v[0] <= now + 7 * 86400
                        and isinstance(v[1], str) and
                        ((v[1] and clean_phrase(v[1]) == v[1]) or
                         (not v[1] and len(v) == 3 and v[2] == "empty"))):
                    self.entries[k] = v
        except (OSError, ValueError, RecursionError, TypeError):
            pass

    def _save(self):
        try:
            from wp_const import atomic_write
            with atomic_write(self.path, "w", encoding="utf-8") as f:
                json.dump(self.entries, f, ensure_ascii=False)
        except (OSError, ValueError, TypeError):
            pass

    def _short_retry(self, page, now):
        # In-memory only; recovery after disconnect need not wait a full hour.
        self.retry_after.pop(page, None)
        self.retry_after[page] = now + 60
        if len(self.retry_after) > _LIMIT:
            del self.retry_after[next(iter(self.retry_after))]
        return ""

    def lookup(self, page):
        if not page or canonical_photo(page) != page:
            return ""
        if self.entries is None:
            self._load()
        now = self.clock()
        rec = self.entries.get(page)
        if rec and rec[0] > now:
            return rec[1]
        if self.retry_after.get(page, 0) > now:
            return ""
        self.retry_after.pop(page, None)
        host = urlsplit(page).hostname
        hist = self.calls.setdefault(host, deque(maxlen=24))
        while hist and now - hist[0] >= 3600:
            hist.popleft()
        if (self.pause.get(host, 0) > now or len(hist) >= 24 or (hist and now - hist[-1] < 2)):
            return ""
        hist.append(now)
        try:
            phrase = clean_phrase(self.fetch(page))
        except urllib.error.HTTPError as ex:
            code = ex.code
            if code in (403, 429, 503):
                retry = str(ex.headers.get("Retry-After", "")) if ex.headers else ""
                self.pause[host] = now + max(3600, min(86400, int(retry)) if re.fullmatch(r"\d{1,7}", retry) else 3600)
            ex.close()
            if code not in (404, 410):
                return self._short_retry(page, now)
            phrase = ""
        except (OSError, ValueError, EOFError, RuntimeError, HTTPException):
            return self._short_retry(page, now)
        self.entries.pop(page, None)
        self.entries[page] = ([now + 7 * 86400, phrase] if phrase else [now + 3600, "", "empty"])
        if len(self.entries) > _LIMIT:
            del self.entries[next(iter(self.entries))]
        self._save()
        return phrase


_DEFAULT = Resolver()


def request_photo_phrase(token, owner, callback):
    old_picsum = isinstance(token, str) and bool(re.fullmatch(r"p[0-9]{1,12}", token))
    if not token or (not old_picsum and canonical_photo(token) != token) or not callable(callback):
        return False
    def job():
        phrase = _DEFAULT.lookup(_page_for_token(token))
        if phrase:
            callback(phrase)
    _POOL.submit(owner, job)
    return True


def cancel_pending(owner):
    _POOL.cancel(owner)
