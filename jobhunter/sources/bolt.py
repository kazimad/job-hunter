"""Bolt careers — bolt.eu (Next.js app router, server-rendered).

List:   GET https://bolt.eu/en/careers/positions/  (1 request, ~570 KB)
        The page's RSC payload (self.__next_f.push chunks) holds a "parsedJobs" array with every open
        position: id (uuid), header.roleTitle, header.parentTeamTitle, header.locations[{city,country}],
        body.description (one-line summary), body.jobPostedDate ("$D2026-11-24T00:00:00.000Z").
        There is no work-mode flag in the list, so workplace is inferred from the summary text
        (usually "" = unknown) and set exactly by fetch_details().
Detail: https://bolt.eu/en/careers/positions/<uuid>/ — sidebar "WORKPLACE" value ("On-site" /
        "Hybrid" / "Remote") and the full description HTML (an RSC text row referenced by the
        data-testid="position-description" block). No JSON-LD JobPosting.
"""
from __future__ import annotations

import json
import re
from typing import List

from ..http import get_text, jsonld_jobposting
from ..models import Job, html_to_text
from .ats import infer_workplace

BASE = "https://bolt.eu"
LIST_URL = f"{BASE}/en/careers/positions/"
_PUSH = re.compile(r'self\.__next_f\.push\(\[1,"((?:[^"\\]|\\.)*)"\]\)')


def _rsc(html_text: str) -> str:
    """Concatenated, unescaped Next.js flight (RSC) payload of a page."""
    out = []
    for c in _PUSH.findall(html_text):
        try:
            out.append(json.loads('"' + c + '"'))
        except ValueError:
            continue
    return "".join(out)


def _workplace(label: str) -> str:
    t = (label or "").strip().lower()
    if "hybrid" in t:
        return "hybrid"
    if "remote" in t:
        return "remote"
    if "site" in t or "office" in t:
        return "office"
    return ""


def list_jobs() -> List[Job]:
    s = _rsc(get_text(LIST_URL))
    i = s.find('"parsedJobs":')
    if i < 0:
        raise RuntimeError("bolt: parsedJobs not found in the careers page (layout changed?)")
    items, _ = json.JSONDecoder().raw_decode(s, i + len('"parsedJobs":'))
    jobs: dict = {}
    for v in items:
        jid = v.get("id")
        if not jid:
            continue
        head, body = v.get("header") or {}, v.get("body") or {}
        title = head.get("roleTitle", "")
        summary = body.get("description", "") or ""
        locs = [", ".join(x for x in (l.get("city"), l.get("country")) if x)
                for l in head.get("locations") or [] if isinstance(l, dict)]
        posted = str(body.get("jobPostedDate") or "")
        url = f"{LIST_URL}{jid}/"
        jobs[jid] = Job(
            source="bolt",
            external_id=jid,
            title=title,
            company="Bolt",
            url=url,
            workplace=infer_workplace(title, summary),
            location="; ".join(locs),
            description=summary,
            apply_url=f"{url}?tab=apply",
            published_at=posted[2:12] if posted.startswith("$D") else posted[:10],
        )
    return list(jobs.values())


def fetch_details(job: Job) -> Job:
    page = get_text(job.url)
    m = re.search(r'>WORKPLACE</div>\s*<span[^>]*>([^<]+)</span>', page)
    wp = _workplace(m.group(1)) if m else ""
    desc = ""
    d = jsonld_jobposting(page)
    if d.get("description"):
        desc = html_to_text(d["description"])
    if not desc:
        s = _rsc(page)
        ref = re.search(r'"position-description".{0,300}?"__html":"\$([0-9a-f]+)"', s)
        if ref:
            row = re.search(r'(?:^|\n)' + ref.group(1) + r':T([0-9a-f]+),', s)
            if row:
                n = int(row.group(1), 16)  # byte length of the text row
                desc = html_to_text(s[row.end():].encode("utf-8")[:n].decode("utf-8", errors="ignore"))
    if desc:
        job.description = desc
    if wp:
        job.workplace = wp
    elif not job.workplace:
        job.workplace = infer_workplace(job.description)
    job.apply_url = f"{job.url}?tab=apply"
    job.details_loaded = True
    return job
