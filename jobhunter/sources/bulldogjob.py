"""bulldogjob.pl — listing pages are Next.js with the job list in __NEXT_DATA__.

List:   https://bulldogjob.pl/companies/jobs/s/skills,Android   (+ skills,Kotlin, role,mobile)
Detail: the job page's schema.org JobPosting (JSON-LD) with the full description.
"""
from __future__ import annotations

from typing import List

from ..http import get_text, jsonld_jobposting, next_data, polite_pause
from ..models import Job, html_to_text

FILTERS = ["skills,Android", "skills,Kotlin", "role,mobile"]
BASE = "https://bulldogjob.pl/companies/jobs"


def _salary(j: dict) -> str:
    s = j.get("denominatedSalaryLong") or {}
    if s.get("money") and not s.get("hidden"):
        return f"{s['money']} {s.get('currency') or ''}".strip()
    return ""


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for f in FILTERS:
        pp = next_data(get_text(f"{BASE}/s/{f}"))
        for j in pp.get("jobs") or []:
            jid = j["id"]
            company = j.get("company") or {}
            remote = j.get("remote") or (j.get("environment") or {}).get("remotePossible") == 100
            contracts = [n for n, flag in (("B2B", j.get("contractB2b")), ("UoP", j.get("contractEmployment"))) if flag]
            jobs[jid] = Job(
                source="bulldogjob",
                external_id=jid,
                title=j.get("position", ""),
                company=company.get("name", "") if isinstance(company, dict) else str(company),
                url=f"{BASE}/{jid}",
                workplace="remote" if remote else "office",
                seniority=j.get("experienceLevel") or "",
                salary=" / ".join(x for x in [_salary(j), ", ".join(contracts)] if x),
                skills=j.get("technologyTags") or [],
                published_at="",
            )
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    d = jsonld_jobposting(get_text(job.url))
    if d:
        job.description = html_to_text(d.get("description"))
        if d.get("skills"):
            job.skills = [s.strip() for s in str(d["skills"]).split(",") if s.strip()] or job.skills
        if d.get("jobLocationType") == "TELECOMMUTE":
            job.workplace = "remote"
    job.apply_url = job.url
    job.details_loaded = True
    return job
