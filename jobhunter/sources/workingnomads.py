"""workingnomads.com — public JSON feed, no login: https://www.workingnomads.com/api/exposed_jobs/

Terms: the feed is exposed for republishing job ads; keep the link back to Working Nomads
(Job.url is the workingnomads.com redirect page /job/go/<id>/) and do not poll it more than once per run.
Every job is remote; "location" is the allowed candidate region (empty = anywhere).
The feed is one big list, filtered here by android/kotlin/mobile in title or tags.
"""
from __future__ import annotations

import re
from typing import List

from ..http import get_json
from ..models import Job, html_to_text

KEYWORDS = re.compile(r"android|kotlin|mobile", re.I)


def list_jobs() -> List[Job]:
    jobs: List[Job] = []
    for o in get_json("https://www.workingnomads.com/api/exposed_jobs/"):
        if not isinstance(o, dict) or not o.get("url"):
            continue
        tags = [t.strip() for t in (o.get("tags") or "").split(",") if t.strip()]
        if not KEYWORDS.search((o.get("title") or "") + " " + " ".join(tags)):
            continue
        url = o["url"]
        jobs.append(Job(
            source="workingnomads",
            external_id=url.rstrip("/").split("/")[-1],
            title=(o.get("title") or "").strip(),
            company=(o.get("company_name") or "").strip(),
            url=url,
            workplace="remote",
            location=(o.get("location") or "").strip(),
            skills=tags,
            description=html_to_text(o.get("description")),
            apply_url=url,
            published_at=o.get("pub_date", ""),
            details_loaded=True,
        ))
    return jobs


def fetch_details(job: Job) -> Job:
    return job  # the feed already returns the full description
