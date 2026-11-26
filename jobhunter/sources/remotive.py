"""remotive.com — public JSON API (all jobs are remote).

GET https://remotive.com/api/remote-jobs?search=android
"candidate_required_location" is the allowed candidate region.
"""
from __future__ import annotations

from typing import List

from ..http import get_json, polite_pause
from ..models import Job, html_to_text

SEARCHES = ["android", "kotlin", "mobile developer"]


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for q in SEARCHES:
        d = get_json("https://remotive.com/api/remote-jobs?search=" + q.replace(" ", "%20"))
        for o in d.get("jobs") or []:
            jobs[o["id"]] = Job(
                source="remotive",
                external_id=str(o["id"]),
                title=o.get("title", ""),
                company=o.get("company_name", ""),
                url=o.get("url", ""),
                workplace="remote",
                location=o.get("candidate_required_location") or "",
                salary=o.get("salary") or "",
                skills=o.get("tags") or [],
                description=html_to_text(o.get("description")),
                apply_url=o.get("url", ""),
                published_at=o.get("publication_date", ""),
                details_loaded=True,
            )
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    return job
