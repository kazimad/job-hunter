from __future__ import annotations

import http.cookiejar
import json
import time
import urllib.request
from typing import Any, Optional

# Normal browser-like cookie handling (some sites set a session cookie and redirect once).
_opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
_CHALLENGE = ("Just a moment...", "Request unsuccessful. Incapsula incident", "cf-chl-", "px-captcha", "captcha-delivery")

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"


def get_json(url: str, method: str = "GET", body: Optional[dict] = None, retries: int = 3) -> Any:
    data = json.dumps(body).encode() if body is not None else None
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            with _opener.open(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # network hiccups, 5xx, rate limits
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Request failed: {method} {url}: {last}")


class BlockedError(RuntimeError):
    pass


def get_text(url: str, headers: Optional[dict] = None, retries: int = 3) -> str:
    h = {"User-Agent": UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    h.update(headers or {})
    last: Optional[Exception] = None
    for attempt in range(retries):
        try:
            with _opener.open(urllib.request.Request(url, headers=h), timeout=30) as r:
                body = r.read().decode("utf-8", errors="replace")
            if len(body) < 20000 and any(c in body for c in _CHALLENGE):
                # a bot-protection challenge page: we do not try to get around it
                raise BlockedError(f"{url}: blocked by bot protection")
            return body
        except BlockedError:
            raise
        except Exception as e:
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Request failed: GET {url}: {last}")


def get_json_h(url: str, headers: dict) -> Any:
    return json.loads(get_text(url, {"Accept": "application/json", **headers}))


def jsonld_jobposting(html_text: str) -> dict:
    """First schema.org JobPosting embedded in the page, or {}."""
    import re
    for m in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', html_text, re.S):
        try:
            d = json.loads(m.strip())
        except Exception:
            continue
        for x in (d if isinstance(d, list) else d.get("@graph", [d]) if isinstance(d, dict) else []):
            if isinstance(x, dict) and x.get("@type") == "JobPosting":
                return x
    return {}


def next_data(html_text: str) -> dict:
    """Next.js __NEXT_DATA__ pageProps, or {}."""
    import re
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', html_text, re.S)
    if not m:
        return {}
    return (json.loads(m.group(1)).get("props") or {}).get("pageProps") or {}


def page_text(html_text: str, limit: int = 15000) -> str:
    """Readable text of a job page: <main>/<article> without scripts, menus, header and footer."""
    import re
    from .models import html_to_text
    h = re.sub(r"(?is)<(script|style|noscript|svg|nav|header|footer|form)\b.*?</\1>", " ", html_text)
    m = re.search(r"(?is)<main\b.*?</main>", h) or re.search(r"(?is)<article\b.*?</article>", h) \
        or re.search(r"(?is)<body\b.*?</body>", h)
    return html_to_text(m.group(0) if m else h)[:limit]


def polite_pause() -> None:
    time.sleep(0.7)
