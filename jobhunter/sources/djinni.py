"""djinni.co — public job listing pages (no login needed to read; applying needs a djinni account).

List:   https://djinni.co/jobs/?primary_keyword=Android&remote_type=full_remote&page=N  (HTML, job links)
Detail: the job page's schema.org JobPosting (JSON-LD): title, company, full description, remote flag.
"""
from __future__ import annotations

import re
from typing import List

from ..http import get_text, jsonld_jobposting, polite_pause
from ..models import Job, html_to_text

KEYWORDS = ["Android"]
MAX_PAGES = 8


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for kw in KEYWORDS:
        for page in range(1, MAX_PAGES + 1):
            h = get_text(f"https://djinni.co/jobs/?primary_keyword={kw}&remote_type=full_remote&page={page}")
            found = 0
            for jid, slug, title in re.findall(
                    r'href="/jobs/(\d+)-([^"/]+)/"[^>]*>\s*(?:<[^>]+>\s*)*([^<]{3,200})', h):
                if jid in jobs:
                    continue
                found += 1
                jobs[jid] = Job(
                    source="djinni",
                    external_id=f"{jid}-{slug}",
                    title=" ".join(title.split()),
                    company="",
                    url=f"https://djinni.co/jobs/{jid}-{slug}/",
                    workplace="remote",  # listing is filtered to full remote; confirmed in details
                )
            if not found:
                break
            polite_pause()
    return list(jobs.values())


def _work_mode(h: str) -> str:
    """Work mode from the job page's info block (EN / UA / RU labels): hybrid | office | remote | ''."""
    t = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h))
    if re.search(r"\bHybrid Remote\b|Гібридн\w* формат|Гибридн\w* формат", t):
        return "hybrid"
    if re.search(r"\bOffice Work\b|Робота в офісі|Работа в офисе", t):
        return "office"
    if re.search(r"\bFull Remote\b|Тільки віддалено|Только удаленно", t):
        return "remote"
    return ""


def fetch_details(job: Job) -> Job:
    h = get_text(job.url)
    d = jsonld_jobposting(h)
    if d:
        job.title = d.get("title") or job.title
        org = d.get("hiringOrganization") or {}
        job.company = (org.get("name") if isinstance(org, dict) else "") or job.company
        job.description = html_to_text(d.get("description"))
        # the list is filtered to full remote, but djinni still shows hybrid / office jobs there:
        # trust the page's own work-mode label ("Hybrid Remote", "Office Work") over the list filter
        job.workplace = "remote" if d.get("jobLocationType") == "TELECOMMUTE" else (_work_mode(h) or job.workplace or "")
        req = d.get("applicantLocationRequirements")
        if isinstance(req, dict):
            req = [req]
        if isinstance(req, list):
            job.location = ", ".join(str(r.get("name", "")) for r in req if isinstance(r, dict) and r.get("name"))
        months = ((d.get("experienceRequirements") or {}).get("monthsOfExperience")
                  if isinstance(d.get("experienceRequirements"), dict) else None)
        if months:
            job.seniority = "senior" if months >= 60 else "mid" if months >= 24 else "junior"
        if d.get("category"):
            job.skills = [d["category"]]
    if not job.company:
        m = re.search(r'href="/jobs/\?company=[^"]+"[^>]*>\s*([^<]+)<', h)
        job.company = m.group(1).strip() if m else "djinni"
    job.apply_url = job.url
    job.details_loaded = True
    return job
