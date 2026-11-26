"""GlobalLogic careers — server-rendered search page.

List:   https://www.globallogic.com/career-search-page/?keywords=android
        each card: <a class="job_box" href=".../careers/<slug>-irc123/"> with city, country,
        work-mode tags (On-site / Hybrid / Remote) and <h4>Title IRC123</h4>
Detail: the job page text (<main>).
"""
from __future__ import annotations

import html
import re
from typing import List

from ..http import get_text, page_text, polite_pause
from ..models import Job

KEYWORDS = ["android", "kotlin"]
CARD = re.compile(r'<a href="(https://www\.globallogic\.com/careers/([a-z0-9-]+)/)" class="job_box">(.*?)</a>', re.S)


def list_jobs() -> List[Job]:
    jobs: dict = {}
    for kw in KEYWORDS:
        h = get_text(f"https://www.globallogic.com/career-search-page/?keywords={kw}")
        for url, slug, body in CARD.findall(h):
            places = [html.unescape(x).strip() for x in re.findall(r'class="job_location">([^<]+)<', body)]
            tags = [x.strip().lower() for x in re.findall(r'class="job_tag">([^<]+)<', body)]
            m = re.search(r"<h4>([^<]+)</h4>", body)
            title = re.sub(r"\s+IRC\d+\s*$", "", html.unescape(m.group(1)).strip()) if m else slug
            workplace = "remote" if "remote" in tags else "hybrid" if "hybrid" in tags else "office"
            jobs[slug] = Job(
                source="globallogic",
                external_id=slug,
                title=title,
                company="GlobalLogic",
                url=url,
                workplace=workplace,
                location=", ".join(places),
            )
        polite_pause()
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    job.description = page_text(get_text(job.url))
    job.apply_url = job.url
    job.details_loaded = True
    return job
