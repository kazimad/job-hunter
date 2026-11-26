"""Intellias careers — WordPress REST API of career.intellias.com.

List:   GET https://career.intellias.com/wp-json/wp/v2/vacancy?search=android&per_page=100
        fields: title, link, remote_type ("Remote" / "Hybrid" / "Office"), class_list (location-poland, vacancy-level-senior, ...)
Detail: the vacancy page text (<main>); the REST "content" field is empty.
"""
from __future__ import annotations

import html
from typing import List

from ..http import get_json, get_text, page_text, polite_pause
from ..models import Job

API = "https://career.intellias.com/wp-json/wp/v2/vacancy?search={q}&per_page=100"
SEARCHES = ["android", "kotlin", "mobile"]


def _classes(v: dict, prefix: str) -> List[str]:
    return [c[len(prefix):].replace("-", " ") for c in v.get("class_list") or [] if c.startswith(prefix)]


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for q in SEARCHES:
        for v in get_json(API.format(q=q)):
            rt = str(v.get("remote_type") or "").lower()
            workplace = "remote" if "remote" in rt else "hybrid" if "hybrid" in rt else "office" if rt else ""
            jobs[v["id"]] = Job(
                source="intellias",
                external_id=v.get("slug") or str(v["id"]),
                title=html.unescape((v.get("title") or {}).get("rendered", "")),
                company="Intellias",
                url=v.get("link", ""),
                workplace=workplace,
                location=", ".join(x.title() for x in _classes(v, "location-")),
                seniority=", ".join(_classes(v, "vacancy-level-")),
                skills=[x.title() for x in _classes(v, "technology-")],
                published_at=v.get("date", ""),
            )
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    job.description = page_text(get_text(job.url))
    job.apply_url = job.url
    job.details_loaded = True
    return job
