"""justjoin.it — public candidate API (the same one the website uses).

List:   GET https://justjoin.it/api/candidate-api/offers?categories=mobile&from=<cursor>
        (the server returns ~10 items per page; meta.next.cursor gives the next offset)
Detail: GET https://justjoin.it/api/candidate-api/offers/<slug>
"""
from __future__ import annotations

from typing import List

from ..http import get_json, polite_pause
from ..models import Job, html_to_text
from ..salary import make_range

BASE = "https://justjoin.it/api/candidate-api/offers"
CATEGORIES = ["mobile"]
MAX_PAGES = 60


def _salary(employment_types: list) -> str:
    out = []
    for e in employment_types or []:
        if e.get("currencySource") != "original":
            continue
        lo, hi = e.get("from"), e.get("to")
        # from/to are monthly equivalents; fromPerUnit/toPerUnit are the rate in the original unit (hour/day)
        if lo and hi:
            rng = f"{lo:.0f}-{hi:.0f} {e.get('currency')}/month"
            unit = str(e.get("unit") or "").lower()
            if unit and unit != "month" and e.get("fromPerUnit") and e.get("toPerUnit"):
                rng += f" ({e['fromPerUnit']:.0f}-{e['toPerUnit']:.0f}/{unit})"
        else:
            rng = "undisclosed"
        out.append(f"{e.get('type')}: {rng}")
    return "; ".join(out)


def _ranges(employment_types: list) -> list:
    out = []
    for e in employment_types or []:
        if e.get("currencySource") != "original":
            continue
        if e.get("fromPerUnit") or e.get("toPerUnit"):
            r = make_range(e.get("fromPerUnit"), e.get("toPerUnit"), e.get("currency"), e.get("unit") or "month", e.get("type"))
        else:  # from/to are monthly values
            r = make_range(e.get("from"), e.get("to"), e.get("currency"), "month", e.get("type"))
        if r:
            out.append(r)
    return out


def _skills(items: list) -> List[str]:
    return [s.get("name") for s in items or [] if s.get("name")]


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for cat in CATEGORIES:
        cursor = 0
        for _ in range(MAX_PAGES):
            d = get_json(f"{BASE}?categories={cat}&workplaceType=remote&from={cursor}")
            data = d.get("data") or []
            for o in data:
                slug = o["slug"]
                jobs[slug] = Job(
                    source="justjoin",
                    external_id=slug,
                    title=o.get("title", ""),
                    company=o.get("companyName", ""),
                    url=f"https://justjoin.it/job-offer/{slug}",
                    workplace=o.get("workplaceType", ""),
                    seniority=o.get("experienceLevel", ""),
                    salary=_salary(o.get("employmentTypes")),
                    salary_ranges=_ranges(o.get("employmentTypes")),
                    skills=_skills(o.get("requiredSkills")),
                    nice_skills=_skills(o.get("niceToHaveSkills")),
                    published_at=o.get("publishedAt", ""),
                )
            nxt = (d.get("meta") or {}).get("next") or {}
            if not data or not nxt.get("itemsCount"):
                break
            cursor = nxt.get("cursor", cursor + len(data))
            polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    d = get_json(f"{BASE}/{job.external_id}")
    job.description = html_to_text(d.get("body"))
    job.workplace = d.get("workplaceType") or job.workplace
    job.skills = _skills(d.get("requiredSkills")) or job.skills
    job.nice_skills = _skills(d.get("niceToHaveSkills")) or job.nice_skills
    job.languages = [{"code": l.get("code"), "level": l.get("level")} for l in d.get("languages") or []]
    job.apply_url = d.get("applyUrl") or job.url
    job.details_loaded = True
    return job
