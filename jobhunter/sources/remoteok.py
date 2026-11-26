"""remoteok.com — public JSON API (first element is a legal notice; credit RemoteOK with a link when republishing).

GET https://remoteok.com/api?tag=android   (also kotlin, mobile)
Every job there is remote; the "location" field is the allowed candidate region.
"""
from __future__ import annotations

from typing import List

from ..http import get_json, polite_pause
from ..models import Job, html_to_text
from ..salary import make_range

TAGS = ["android", "kotlin", "mobile"]


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for tag in TAGS:
        for o in get_json(f"https://remoteok.com/api?tag={tag}")[1:]:
            if not isinstance(o, dict) or not o.get("id"):
                continue
            sal = ""
            if o.get("salary_min") and o.get("salary_max"):
                sal = f"${int(o['salary_min']):,}-${int(o['salary_max']):,}/year"
            jobs[o["id"]] = Job(
                source="remoteok",
                external_id=str(o["id"]),
                title=(o.get("position") or "").strip(),
                company=(o.get("company") or "").strip(),
                url=o.get("url") or f"https://remoteok.com/remote-jobs/{o.get('slug')}",
                workplace="remote",
                location=(o.get("location") or "").strip(),
                salary=sal,
                salary_ranges=[r for r in [make_range(o.get("salary_min"), o.get("salary_max"), "USD", "year", "b2b")] if r],
                skills=[t for t in o.get("tags") or [] if t],
                description=html_to_text(o.get("description")),
                apply_url=o.get("apply_url") or o.get("url") or "",
                published_at=o.get("date", ""),
                details_loaded=True,
            )
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    return job  # the API already returns the full description
