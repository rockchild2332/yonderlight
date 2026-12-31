"""Fail-closed public-edition transport boundary. No network I/O in this module."""
import re
from urllib.parse import parse_qs, unquote, urljoin, urlsplit

API_HOST = "commons.wikimedia.org"
MEDIA_HOST = "upload.wikimedia.org"
THUMB_HOST = "thumb.wikimedia.org"
_PUBLIC_HOSTS = frozenset((API_HOST, MEDIA_HOST, THUMB_HOST))
API_LIMIT = 2 * 1024 * 1024
MEDIA_LIMIT = 50 * 1024 * 1024

_MEDIA_PATH = re.compile(
    r"/wikipedia/commons/(?:thumb/)?[0-9a-f]/[0-9a-f]{2}/[^/]+(?:/[^/]+)?"
)
_RASTER = re.compile(r"\.(?:jpe?g|png|webp)$", re.I)
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
_CTL = re.compile(r"[\x00-\x20\x7f]")
_API_KEYS = frozenset(("action", "format", "formatversion", "maxlag", "generator",
                       "gsrnamespace", "gsrlimit", "gsroffset", "gsrsearch", "prop", "iiprop",
                       "iiurlwidth", "iiextmetadatalanguage", "iiextmetadatafilter", "titles"))
_SAFE_HEADERS = frozenset(("user-agent", "accept", "accept-encoding", "connection",
                           "if-modified-since", "if-none-match", "range"))

class PublicTransportBlocked(ValueError):
    """A local or remote address is outside the public release's transport policy."""


def _check_file_titles(params):
    """Direct imageinfo on a small explicit batch, never a mixed search/query."""
    if "titles" not in params:
        return
    if (any(k == "generator" or k.startswith("gsr") for k in params)
            or params.get("prop") != ["imageinfo"] or params.get("format") != ["json"]):
        raise ValueError()
    titles = params["titles"][0].split("|")
    if not 1 <= len(titles) <= 20 or len(set(titles)) != len(titles):
        raise ValueError()
    for title in titles:
        if not title.startswith("File:"):
            raise ValueError()
        filename = title[5:]
        if (not 1 <= len(filename) <= 250 or filename != filename.strip()
                or not _RASTER.search(filename)
                or any(c in filename for c in '\\/:#?%[]{}<>')
                or any(ord(c) < 32 or ord(c) == 127 or c == "\ufffd" for c in filename)):
            raise ValueError()


def require_public_url(url):
    """Accept only explicit HTTPS Commons API or raster-image URLs, without credentials."""
    if (not isinstance(url, str) or not url.startswith("https://") or len(url) > 16384
            or _CTL.search(url) or "\\" in url or "#" in url):
        raise PublicTransportBlocked("URL outside the public edition's Commons policy")
    try:
        p = urlsplit(url)
        if (p.scheme != "https" or p.hostname not in _PUBLIC_HOSTS
                or p.netloc not in (p.hostname, p.hostname + ":443")
                or p.port not in (None, 443)):
            raise ValueError()
        if p.hostname == API_HOST:
            if p.path != "/w/api.php" or not p.query:
                raise ValueError()
            params = parse_qs(p.query, keep_blank_values=True, strict_parsing=True,
                              max_num_fields=len(_API_KEYS))
            if (not set(params).issubset(_API_KEYS) or any(len(v) != 1 for v in params.values())
                    or params.get("action") != ["query"] or params.get("format", ["json"]) != ["json"]
                    or params.get("generator", ["search"]) != ["search"]
                    or params.get("gsrnamespace", ["6"]) != ["6"]
                    or params.get("prop", ["imageinfo"]) != ["imageinfo"]):
                raise ValueError()
            _check_file_titles(params)
        else:
            path = unquote(p.path, errors="strict")
            if (p.query or re.search(r"%2f|%5c", p.path, re.I)
                    or not _MEDIA_PATH.fullmatch(path) or "\\" in path
                    or any(c in path for c in ("%", "?", "#"))
                    or any(ord(c) < 32 or ord(c) == 127 for c in path)):
                raise ValueError()
            parts = path.split("/")
            is_thumb = len(parts) > 3 and parts[3] == "thumb"
            if (len(parts) != (8 if is_thumb else 6)
                    or (p.hostname == THUMB_HOST and not is_thumb)
                    or any(seg in (".", "..") for seg in parts)
                    or not _RASTER.search(parts[-1])):
                raise ValueError()
            if is_thumb:
                rendition = re.fullmatch(r"[1-9][0-9]{0,4}px-(.+)", parts[-1])
                if not rendition or rendition[1] != parts[-2] or not _RASTER.search(parts[-2]):
                    raise ValueError()
        return p
    except (ValueError, TypeError, UnicodeError) as exc:
        raise PublicTransportBlocked("URL outside the public edition's Commons policy") from exc


def public_redirect(current_url, location):
    """Validate raw redirect before urllib/URL joining can silently normalize it."""
    if (not isinstance(location, str) or not location or _CTL.search(location)
            or "\\" in location or location.startswith("//")
            or (_SCHEME.match(location) and not location.startswith("https://"))):
        raise PublicTransportBlocked("Unsafe Commons redirect")
    old = require_public_url(current_url)
    dest = location if location.startswith("https://") else urljoin(current_url, location)
    new = require_public_url(dest)  # absolute URLs are validated without repair
    if old.hostname != new.hostname:
        raise PublicTransportBlocked("Commons redirect changed endpoint")
    if old.hostname == API_HOST:
        if old.path != new.path or parse_qs(old.query, keep_blank_values=True) != parse_qs(
                new.query, keep_blank_values=True):
            raise PublicTransportBlocked("Commons redirect changed the metadata query")
    elif unquote(old.path, errors="strict") != unquote(new.path, errors="strict"):
        # Even another allowlisted Commons asset could carry a different licence.
        raise PublicTransportBlocked("Commons redirect changed the licensed image identity")
    return dest


def require_public_origin(scheme, host, port):
    if scheme != "https" or host not in _PUBLIC_HOSTS or port != 443:
        raise PublicTransportBlocked("Connection outside the public edition Commons policy")


def public_response_limit(url):
    return API_LIMIT if require_public_url(url).hostname == API_HOST else MEDIA_LIMIT


def is_local_path(path):
    """Do not pass URI strings, device paths, or UNC shares to filesystem probing."""
    if (not isinstance(path, str) or not path
            or (len(path) >= 2 and path[0] in "/\\" and path[1] in "/\\")
            or any(ord(c) < 32 or ord(c) == 127 for c in path) or "://" in path):
        return False
    return not _SCHEME.match(path) or bool(_DRIVE.match(path))


def public_headers(default_ua, headers):
    """Avoid forwarding authentication, cookies, referrers or caller-set Host."""
    result = {"User-Agent": default_ua}
    for key, value in (headers or {}).items():
        if (isinstance(key, str) and key.lower() in _SAFE_HEADERS and isinstance(value, str)
                and not any(ord(c) < 32 or ord(c) == 127 for c in value)):
            result[key.title()] = value
    return result
