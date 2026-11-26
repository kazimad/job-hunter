"""weworkremotely.com — public RSS feeds per category (all jobs are remote).

There is no mobile category any more, so we read the programming feeds and let the
title filter keep Android/mobile roles.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import List

from ..http import get_text, polite_pause
from ..models import Job, html_to_text

FEEDS = [
    "remote-full-stack-programming-jobs",
    "remote-back-end-programming-jobs",
    "remote-front-end-programming-jobs",
    "all-other-remote-jobs",
]


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for feed in FEEDS:
        root = ET.fromstring(get_text(f"https://weworkremotely.com/categories/{feed}.rss"))
        for it in root.iter("item"):
            link = (it.findtext("link") or "").strip()
            raw = (it.findtext("title") or "").strip()
            # titles look like "Company: Position"
            company, _, title = raw.partition(": ")
            if not title:
                company, title = "", raw
            slug = link.rstrip("/").rsplit("/", 1)[-1]
            skills = [s.strip() for s in (it.findtext("skills") or "").split(",") if s.strip()]
            jobs[slug] = Job(
                source="weworkremotely",
                external_id=slug,
                title=title,
                company=company,
                url=link,
                workplace="remote",
                location=(it.findtext("region") or "").strip(),
                skills=skills,
                description=html_to_text(re.sub(r"<img[^>]*>", "", it.findtext("description") or "")),
                apply_url=link,
                published_at=it.findtext("pubDate") or "",
                details_loaded=True,
            )
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    return job
