"""nofluffjobs.com — public search API used by the website.

List:   POST https://nofluffjobs.com/api/search/posting?page=N&pageSize=50&region=pl
        body: {"criteriaSearch": {"requirement": ["android"], "more": ["remote"]}, "page": N}
Detail: GET  https://nofluffjobs.com/api/posting/<id>
"""
from __future__ import annotations

from typing import List

from ..http import get_json, polite_pause
from ..models import Job, html_to_text
from ..salary import make_range

SEARCH = "https://nofluffjobs.com/api/search/posting?page={page}&pageSize=50&salaryCurrency=PLN&salaryPeriod=month&region=pl"
DETAIL = "https://nofluffjobs.com/api/posting/{id}"
QUERIES = [
    {"requirement": ["android"], "more": ["remote"]},
    {"category": ["mobile"], "more": ["remote"]},
]
MAX_PAGES = 10


def _salary(s: dict) -> str:
    if not s:
        return ""
    lo, hi = s.get("from"), s.get("to")
    if lo and hi:
        return f"{s.get('type')}: {lo:.0f}-{hi:.0f} {s.get('currency')}/{s.get('period')}"
    return ""


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for criteria in QUERIES:
        for page in range(1, MAX_PAGES + 1):
            d = get_json(SEARCH.format(page=page), method="POST", body={"criteriaSearch": criteria, "page": page})
            for p in d.get("postings") or []:
                slug = p.get("url") or p["id"]
                tiles = [t["value"] for t in (p.get("tiles") or {}).get("values", []) if t.get("type") == "requirement"]
                jobs[slug] = Job(
                    source="nofluffjobs",
                    external_id=slug,
                    title=p.get("title", ""),
                    company=p.get("name", ""),
                    url=f"https://nofluffjobs.com/pl/job/{slug}",
                    workplace="remote" if p.get("fullyRemote") else "",
                    seniority=",".join(p.get("seniority") or []).lower(),
                    salary=_salary(p.get("salary")),
                    salary_ranges=[r for r in [make_range((p.get("salary") or {}).get("from"), (p.get("salary") or {}).get("to"),
                                                          (p.get("salary") or {}).get("currency"), (p.get("salary") or {}).get("period"),
                                                          (p.get("salary") or {}).get("type"))] if r],
                    skills=tiles,
                    published_at=str(p.get("posted", "")),
                )
            if page >= (d.get("totalPages") or 1):
                break
            polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    d = get_json(DETAIL.format(id=job.external_id))
    req = d.get("requirements") or {}
    loc = d.get("location") or {}
    remote_days = loc.get("remote") or 0
    if remote_days >= 5 or loc.get("fullyRemote"):
        job.workplace = "remote"
    elif remote_days > 0 or loc.get("remoteFlexible"):
        job.workplace = "hybrid"
    else:
        job.workplace = "office"

    job.skills = [m["value"] for m in req.get("musts") or []] or job.skills
    job.nice_skills = [m["value"] for m in req.get("nices") or []]
    job.languages = [
        {"code": l.get("code"), "level": l.get("level"), "type": l.get("type")}
        for l in req.get("languages") or []
    ]
    tasks = (d.get("specs") or {}).get("dailyTasks") or []
    sections = [
        html_to_text((d.get("details") or {}).get("description")),
        "Requirements:\n" + html_to_text(req.get("description")),
    ]
    if tasks:
        sections.append("Daily tasks:\n" + "\n".join(f"- {t}" for t in tasks))
    if loc.get("hybridDesc"):
        sections.append("Work mode note: " + html_to_text(loc.get("hybridDesc")))
    job.description = "\n\n".join(s for s in sections if s.strip())

    apply = d.get("apply") or {}
    job.apply_email = apply.get("email") or ""
    job.apply_url = job.url  # NFJ applies through its own form / redirect on the posting page
    job.details_loaded = True
    return job
