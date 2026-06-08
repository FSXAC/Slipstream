"""URL extraction for task capture and note printing."""
import re
from urllib.parse import urlparse

_URL_RE = re.compile(r'https?://\S+')


def extract_url(text: str) -> tuple[str, str | None, bool]:
    """Strip the first URL from text. Returns (cleaned_text, url, had_multiple).

    cleaned_text has the first URL removed and is re-stripped.
    had_multiple is True if more than one URL was present.
    """
    urls = _URL_RE.findall(text)
    if not urls:
        return text, None, False
    url = urls[0]
    had_multiple = len(urls) > 1
    cleaned = _URL_RE.sub('', text, count=1).strip()
    return cleaned, url, had_multiple


def hostname(url: str) -> str:
    """Extract bare hostname for display: 'https://www.muchen.ca/foo' → 'muchen.ca'."""
    try:
        h = urlparse(url).hostname or url
        return h.removeprefix('www.')
    except Exception:
        return url
