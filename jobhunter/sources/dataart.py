"""DataArt careers — backend API of www.dataart.team.

List:   GET https://websitesapi.dataart.com/dataart-team/api/vacancies/filter-content-page?page=N&pageSize=50
        (all open vacancies, ~100; we filter by title/skills locally)
        locationTags like "Remote.Poland", "Remote.Ukraine", "Krakow"
Detail: the vacancy page's schema.org JobPosting (JSON-LD) with the full description.
"""
from __future__ import annotations

from typing import List

from ..http import get_json, get_text, jsonld_jobposting, polite_pause
from ..models import Job, html_to_text

API = "https://websitesapi.dataart.com/dataart-team/api/vacancies/filter-content-page?page={page}&pageSize=50"
LEVELS = {8: "intern", 2: "junior", 5: "junior", 3: "mid", 6: "mid", 4: "senior", 1: "expert"}


def list_jobs() -> List[Job]:
    jobs: dict = {}
    page, total = 1, 1
    while page <= total and page <= 10:
        d = get_json(API.format(page=page))
        total = d.get("pagesTotal") or 1
        for v in d.get("items") or []:
            if v.get("contentType") not in (0, None):
                continue  # banners / articles mixed into the list
            places = [t.get("title", "") for t in v.get("locationTags") or []]
            remote = [p.split(".", 1)[1] for p in places if p.startswith("Remote.")]
            jobs[v["slug"]] = Job(
                source="dataart",
                external_id=v["slug"].lower(),
                title=v.get("title", ""),
                company="DataArt",
                url=v.get("fullUrl") or f"https://www.dataart.team/vacancies/{v['slug'].lower()}",
                workplace="remote" if remote else "office",
                # for remote roles only the remote countries matter
                location=", ".join(remote) if remote else ", ".join(places),
                seniority=LEVELS.get(v.get("minQualificationLevel"), ""),
                skills=[t.get("title", "") for t in v.get("skillsTags") or []],
                description=html_to_text(v.get("text")),
            )
        page += 1
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    d = jsonld_jobposting(get_text(job.url))
    if d.get("description"):
        job.description = html_to_text(d["description"])
    job.apply_url = job.url
    job.details_loaded = True
    return job
