from __future__ import annotations

from typing import Dict

from . import ats, indeed_mail, pracuj_mail
from . import (bolt, bulldogjob, dataart, djinni, globallogic, himalayas, hn_hiring, intellias, justjoin, nofluffjobs,
               remoteok, remotive, solidjobs, weworkremotely, workingnomads)

# name -> (list_jobs, fetch_details)
# pracuj.pl and theprotocol.it are not parsed: both sit behind a Cloudflare bot challenge,
# and the project does not try to get around bot protection. pracuj.pl offers come from its recommendation
# emails instead ("pracuj_mail"); their pages are opened later in the built-in browser. Same for SoftServe (Imperva/Incapsula).
# Revolut (revolut.com/careers) and Uber (jobs.uber.com, incl. its /api/jobs/search/ JSON) are not here either:
# both answer plain HTTP clients with a Cloudflare managed challenge (cf-mitigated: challenge).
# Ciklum is not here: jobs.ciklum.com has had no new vacancies since Dec 2024.
SOURCES: Dict[str, tuple] = {
    "justjoin": (justjoin.list_jobs, justjoin.fetch_details),
    "nofluffjobs": (nofluffjobs.list_jobs, nofluffjobs.fetch_details),
    "solidjobs": (solidjobs.list_jobs, solidjobs.fetch_details),
    "bulldogjob": (bulldogjob.list_jobs, bulldogjob.fetch_details),
    "djinni": (djinni.list_jobs, djinni.fetch_details),
    "remoteok": (remoteok.list_jobs, remoteok.fetch_details),
    "remotive": (remotive.list_jobs, remotive.fetch_details),
    "weworkremotely": (weworkremotely.list_jobs, weworkremotely.fetch_details),
    "himalayas": (himalayas.list_jobs, himalayas.fetch_details),
    "workingnomads": (workingnomads.list_jobs, workingnomads.fetch_details),
    "hn_hiring": (hn_hiring.list_jobs, hn_hiring.fetch_details),
    "pracuj_mail": (pracuj_mail.list_jobs, pracuj_mail.fetch_details),
    # Indeed / Glassdoor: Cloudflare as well; their job emails are read instead, pages open in the built-in browser
    "indeed_mail": (indeed_mail.list_indeed, indeed_mail.fetch_details),
    "glassdoor_mail": (indeed_mail.list_glassdoor, indeed_mail.fetch_details),
    # company career sites
    "globallogic": (globallogic.list_jobs, globallogic.fetch_details),
    "intellias": (intellias.list_jobs, intellias.fetch_details),
    "dataart": (dataart.list_jobs, dataart.fetch_details),
    "bolt": (bolt.list_jobs, bolt.fetch_details),
}


def all_sources(cfg: dict) -> Dict[str, tuple]:
    """Job boards enabled in config "sources" + every company career board in config "companies"."""
    out = {name: SOURCES[name] for name in cfg.get("sources", []) if name in SOURCES}
    terms = (cfg.get("preferences") or {}).get("search_terms")
    if terms:  # server-side search terms for Workday / Oracle-style boards
        ats.SEARCH_TERMS[:] = terms
    for c in cfg.get("companies", []):
        if c.get("enabled", True):
            out[f"{c['name']} ({c['ats']})"] = ats.make_source(c)
    return out
