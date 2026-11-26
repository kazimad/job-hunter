"""solid.jobs — the JSON API its Angular app uses.

List:   GET https://solid.jobs/api/offers?division=it&sortOrder=default
        (Accept: application/vnd.solidjobs.jobofferlist+json) — all current IT offers in one response
Detail: GET https://solid.jobs/api/offers/<id>/<slug>
        (Accept: application/vnd.solidjobs.jobofferdetails+json)
"remotePossible": "W całości" / "Możliwa w całości" = fully remote, "Hybrydowo" = hybrid, "Brak" = office.
"""
from __future__ import annotations

from typing import List

from ..http import get_json_h
from ..models import Job, html_to_text
from ..salary import make_range

API = "https://solid.jobs/api/offers"
LIST_H = {"Accept": "application/vnd.solidjobs.jobofferlist+json, application/json",
          "Content-Type": "application/vnd.solidjobs.jobofferlist+json; charset=UTF-8"}
DETAIL_H = {"Accept": "application/vnd.solidjobs.jobofferdetails+json, application/json",
            "Content-Type": "application/vnd.solidjobs.jobofferdetails+json; charset=UTF-8"}
LANG = {"polski": "pl", "angielski": "en", "niemiecki": "de", "francuski": "fr"}
LEVEL = {"expert": "C2", "advanced": "C1", "intermediate": "B2", "basic": "A2"}
SENIORITY = {"Regular": "mid", "Senior": "senior", "Junior": "junior", "Expert": "expert", "Lead": "lead", "Stażysta": "intern"}


def _workplace(v: str) -> str:
    v = (v or "").lower()
    if "całości" in v:
        return "remote"
    if "hybryd" in v or "częściowo" in v:
        return "hybrid"
    return "office"


def _salary(o: dict) -> str:
    s = o.get("salaryRange") or {}
    if s.get("lowerBound") and s.get("upperBound"):
        return f"{s.get('employmentType', '')}: {s['lowerBound']:.0f}-{s['upperBound']:.0f} {s.get('currency', '')}/{s.get('salaryPeriod', 'month')}".strip()
    return ""


def _languages(o: dict) -> list:
    out = []
    for l in o.get("requiredLanguages") or []:
        code = LANG.get(str(l.get("name", "")).lower())
        if code:
            out.append({"code": code, "level": LEVEL.get(str(l.get("skillType", "")).lower(), "")})
    return out


def list_jobs() -> List[Job]:
    jobs = []
    for o in get_json_h(f"{API}?division=it&sortOrder=default", LIST_H):
        jobs.append(Job(
            source="solidjobs",
            external_id=f"{o['id']}/{o.get('jobOfferUrl', '')}",
            title=o.get("jobTitle", ""),
            company=o.get("companyName", ""),
            url=f"https://solid.jobs/offer/{o['id']}/{o.get('jobOfferUrl', '')}",
            workplace=_workplace(o.get("remotePossible")),
            seniority=SENIORITY.get(o.get("experienceLevel", ""), str(o.get("experienceLevel", "")).lower()),
            salary=_salary(o),
            salary_ranges=[r for r in [make_range((o.get("salaryRange") or {}).get("lowerBound"), (o.get("salaryRange") or {}).get("upperBound"),
                                                  (o.get("salaryRange") or {}).get("currency"), (o.get("salaryRange") or {}).get("salaryPeriod") or "month",
                                                  (o.get("salaryRange") or {}).get("employmentType"))] if r],
            skills=[s.get("name") for s in o.get("requiredSkills") or [] if s.get("name")],
            languages=_languages(o),
            published_at=o.get("validFrom", ""),
        ))
    return jobs


def fetch_details(job: Job) -> Job:
    d = (get_json_h(f"{API}/{job.external_id}", DETAIL_H) or {}).get("jobOfferDetails") or {}
    if d:
        job.description = "\n\n".join(x for x in [
            html_to_text(d.get("jobDescription")),
            "Candidate profile:\n" + html_to_text(d.get("candidateProfile")) if d.get("candidateProfile") else "",
            "About the company:\n" + html_to_text(d.get("companyAbout")) if d.get("companyAbout") else "",
        ] if x)
        job.workplace = _workplace(d.get("remotePossible")) or job.workplace
        job.languages = _languages(d) or job.languages
    job.apply_url = job.url
    job.details_loaded = True
    return job
