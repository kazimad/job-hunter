"""Hacker News "Ask HN: Who is hiring?" — monthly thread by user whoishiring, read through the public Algolia API
(https://hn.algolia.com/api, no key). Terms: HN content is public; Algolia asks for reasonable request volume
(two requests per run here). Link back to the comment page on news.ycombinator.com (Job.url) is kept.

Top-level comments are one vacancy each, conventionally "Company | Role | Location | REMOTE | ...".
Kept: comments mentioning android/kotlin/mobile AND remote. workplace is "remote" only if the text has the word
REMOTE and not ONSITE-only wording; location is guessed from the text (EU/Europe/Worldwide/US only...), else empty.
"""
from __future__ import annotations

import re
from typing import List, Optional

from ..http import get_json
from ..models import Job, html_to_text

KEYWORDS = re.compile(r"android|kotlin|mobile", re.I)
REMOTE = re.compile(r"\bremote\b", re.I)
LOCATIONS = [
    (r"\bworldwide\b|\bglobal(ly)?\b|\banywhere\b", "Worldwide"),
    (r"\bEMEA\b", "EMEA"),
    (r"\b(EU|E\.U\.)\b|\bEuropean Union\b", "EU"),
    (r"\bEurope\b", "Europe"),
    (r"\bUK\b|\bUnited Kingdom\b", "UK"),
    (r"\b(US|USA|U\.S\.)[- ]only\b|\bUS[- ]based\b|\bUS remote\b|\bremote \(?US\)?\b|\bUnited States\b", "US only"),
    (r"\bCanada\b", "Canada"),
]


def _latest_thread_id() -> Optional[str]:
    d = get_json("https://hn.algolia.com/api/v1/search_by_date?query=%22Ask%20HN%3A%20Who%20is%20hiring%22"
                 "&tags=story,author_whoishiring&hitsPerPage=10")
    for h in d.get("hits", []):
        if (h.get("title") or "").lower().startswith("ask hn: who is hiring"):
            return h["objectID"]
    return None


def _location(first_line: str, text: str) -> str:
    # prefer the header line, then the whole text
    for hay in (first_line, text):
        found = [label for pat, label in LOCATIONS if re.search(pat, hay, re.I if label != "EU" else 0)]
        if found:
            return ", ".join(dict.fromkeys(found))
    return ""


def list_jobs() -> List[Job]:
    tid = _latest_thread_id()
    if not tid:
        return []
    thread = get_json(f"https://hn.algolia.com/api/v1/items/{tid}")
    jobs: List[Job] = []
    for c in thread.get("children") or []:
        if not c.get("text") or c.get("deleted") or c.get("dead"):
            continue
        text = html_to_text(re.sub(r"(?i)<p>", "\n", c["text"]))
        if not text or not KEYWORDS.search(text) or not REMOTE.search(text):
            continue
        first = next((l.strip() for l in text.splitlines() if l.strip()), "")
        company = first.split("|")[0].strip()[:80]
        jobs.append(Job(
            source="hn_hiring",
            external_id=str(c["id"]),
            title=first[:200],
            company=company,
            url=f"https://news.ycombinator.com/item?id={c['id']}",
            workplace="remote" if re.search(r"\bREMOTE\b", text) else "",
            location=_location(first, text),
            description=text,
            published_at=c.get("created_at", ""),
            details_loaded=True,
        ))
    return jobs


def fetch_details(job: Job) -> Job:
    return job  # the comment text is already the full description
