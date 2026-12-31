"""Public edition local caption cleanup; no third-party lookup or metadata cache."""
import re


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

def canonical_photo(url):
    return ""


def public_page(item):
    return ""


def photo_token(item):
    return ""


def original_page(item):
    return ""


def extract_phrase(body, expected):
    return ""


def fetch_phrase(page):
    return ""


class Resolver:
    """Compatibility only: never read/write a metadata cache or call an injected fetch."""
    def __init__(self, *args, **kwargs):
        pass

    def lookup(self, page):
        return ""


def request_photo_phrase(token, owner, callback):
    return False


def cancel_pending(owner):
    return None
