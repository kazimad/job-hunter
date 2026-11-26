from __future__ import annotations

import json
import time
import urllib.request
from typing import Any, Optional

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
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # network hiccups, 5xx, rate limits
            last = e
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"Request failed: {method} {url}: {last}")


def polite_pause() -> None:
    time.sleep(0.7)
