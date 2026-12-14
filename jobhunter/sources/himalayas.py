"""himalayas.app — public JSON API, no login (https://himalayas.app/jobs/api, docs on that page).

Terms: free to use, the vacancy must link back to himalayas.app (the "url"/guid below is the Himalayas page) and
the feed should not be hammered; we make a handful of search requests per run with a pause between them.
GET https://himalayas.app/jobs/api/search?q=android&page=N  (20 per page, no cursor on search).
Every job there is remote; "locationRestrictions" is the list of countries a candidate may live in
(empty = worldwide), which goes to Job.location the way remoteok.py does.
"""
from __future__ import annotations

import re
from typing import List
from datetime import datetime, timezone

from ..http import get_json, polite_pause
from ..models import Job, html_to_text
from ..salary import make_range

QUERIES = ["android", "kotlin", "mobile"]
PAGES = 4  # 80 most relevant results per query
KEYWORDS = re.compile(r"android|kotlin|mobile", re.I)


def _location(o: dict) -> str:
    r = [x for x in o.get("locationRestrictions") or [] if x]
    return ", ".join(r) if r else "Worldwide"


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for q in QUERIES:
        for page in range(1, PAGES + 1):
            try:
                data = get_json(f"https://himalayas.app/jobs/api/search?q={q}&sort=recent&page={page}")
            except RuntimeError:
                break
            items = data.get("jobs") or []
            for o in items:
                hay = (o.get("title") or "") + " " + " ".join(o.get("categories") or [])
                if not KEYWORDS.search(hay):
                    continue
                guid = o.get("guid") or o.get("applicationLink") or ""
                if not guid or guid in jobs:
                    continue
                period = {"annual": "year", "monthly": "month", "hourly": "hour", "weekly": "week"}.get(
                    o.get("salaryPeriod") or "", "year")
                cur = o.get("currency") or "USD"
                sal = ""
                if o.get("minSalary") and o.get("maxSalary"):
                    sal = f"{cur} {int(o['minSalary']):,}-{int(o['maxSalary']):,}/{period}"
                ts = o.get("pubDate")
                jobs[guid] = Job(
                    source="himalayas",
                    external_id=guid.rstrip("/").split("/companies/")[-1],
                    title=(o.get("title") or "").strip(),
                    company=(o.get("companyName") or "").strip(),
                    url=guid,
                    workplace="remote",
                    location=_location(o),
                    seniority=", ".join(o.get("seniority") or []),
                    salary=sal,
                    salary_ranges=[r for r in [make_range(o.get("minSalary"), o.get("maxSalary"), cur, period, "b2b")] if r],
                    skills=[c.replace("-", " ") for c in (o.get("categories") or [])[:8]],
                    description=html_to_text(o.get("description")),
                    apply_url=o.get("applicationLink") or guid,
                    published_at=datetime.fromtimestamp(ts, timezone.utc).isoformat() if isinstance(ts, (int, float)) else "",
                    details_loaded=True,
                )
            if len(items) < 20:
                break
            polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    return job  # the API already returns the full description
