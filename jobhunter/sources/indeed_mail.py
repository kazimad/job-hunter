"""Indeed and Glassdoor job emails (job alerts, "a job that may fit you" matches) read from your mailbox.

Both sites sit behind a Cloudflare bot challenge (search pages, job pages and the old RSS all answer 403/404), and the
project does not try to get around it. Glassdoor has been part of Indeed since July 2026 (one login, synced profiles).
So, like pracuj.pl:
1. list_indeed() / list_glassdoor() (unattended): read the emails over IMAP (read-only) and take each job card's
   title, company, place and work-mode badges ("Zdalnie", "Hybrid work", "On-site"). Indeed's links are tracking
   redirects (cts.indeed.com/v3/<gzip+base64 JSON>/...): the real address with the job id (jk=...) is decoded from
   the link itself, nothing is clicked or fetched.
2. Cards that already say hybrid / on-site only are rejected by the normal filters. The rest raise NeedsBrowser and
   wait in status "needs_details" until an interactive Claude session opens the page in the built-in browser and hands
   its text to `./jh pracuj details <key> <file>` (see .claude/skills/pracuj-offers).
"""
from __future__ import annotations

import base64
import email
import gzip
import html as _html
import imaplib
import json
import re
from datetime import date, timedelta
from typing import Dict, List, Optional
from urllib.parse import urlparse

from ..models import Job, NeedsBrowser

DAYS = 14
# IMAP FROM matches a substring of the From header: these cover alert@indeed.com, donotreply@match.indeed.com,
# jobalerts-noreply@indeed.com, noreply@glassdoor.com, ... The application receipts (indeedapply@indeed.com) carry
# no job card with a jk= link and simply yield nothing.
SENDERS = {"indeed": ["indeed.com"], "glassdoor": ["glassdoor.com"]}
COUNTRIES = {"pl": "Poland", "uk": "United Kingdom", "de": "Germany", "nl": "Netherlands", "fr": "France",
             "es": "Spain", "it": "Italy", "ie": "Ireland", "at": "Austria", "ch": "Switzerland", "se": "Sweden",
             "pt": "Portugal", "be": "Belgium", "cz": "Czech Republic", "ro": "Romania", "ua": "Ukraine",
             "ca": "Canada", "au": "Australia", "in": "India", "www": "", "": ""}

# Work-mode badges as Indeed / Glassdoor print them (posting language, not the site's UI language).
# Checked on short text pieces of a card only, so a description preview ("no hybrid, fully remote") never counts.
REMOTE_RX = re.compile(r"^(?:zdalnie|praca zdalna|remote(?: work| job)?|fully remote|100% remote|remote in .+|"
                       r"work from home|home office|zdalna|дистанційно|віддалено|homeoffice|télétravail|teletrabajo|remoto)$", re.I)
HYBRID_RX = re.compile(r"^(?:hybrydowo|praca hybrydowa|hybrid(?: work| remote(?: in .+)?)?|hybrid remote|hybryda|"
                       r"hybride|híbrido|ibrido|змішаний тип присутності|гібридна робота)$", re.I)
OFFICE_RX = re.compile(r"^(?:stacjonarnie|praca stacjonarna|on-?site|in[- ]person|in office|office|"
                       r"vor ort|presencial|in sede)$", re.I)
# Card links that are not the job itself
SKIP_TEXT = re.compile(r"^(?:view job|see job|apply|apply now|easy apply|переглянути вакансію|докладніше|"
                       r"zobacz ofertę|aplikuj|more|read more|learn more|details)$", re.I)
JOB_ID_RX = re.compile(r"[?&](?:jk|vjk)=([0-9a-f]{12,20})", re.I)
GD_ID_RX = re.compile(r"(?:[?&](?:jl|jobListingId)=|_JV_.*?_KE|JV_IC\d+_KO\d+,\d+_KE\d+,\d+\.htm\?jl=)(\d{6,})", re.I)


def _text(s: str) -> str:
    s = re.sub(r"(?s)<!--.*?-->|<style.*?</style>|<head.*?</head>", "", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[​-‏͏­﻿⁠]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def decode_link(href: str) -> str:
    """Real target of an Indeed tracking link (cts.indeed.com/v3/<gzip+base64 JSON {"u": url}>/<sig>), else href."""
    href = _html.unescape(href)
    m = re.match(r"https?://cts\.indeed\.com/v\d/([A-Za-z0-9_-]+)/", href)
    if not m:
        return href
    seg = m.group(1)
    try:
        data = json.loads(gzip.decompress(base64.urlsafe_b64decode(seg + "=" * (-len(seg) % 4))).decode("utf-8"))
        return data.get("u") or href
    except Exception:
        return href


def _job_ref(url: str, site: str) -> Optional[tuple]:
    """(external_id, public job url) of a job link, or None for any other link."""
    if site == "indeed":
        m = JOB_ID_RX.search(url)
        if not m or "indeed." not in urlparse(url).netloc:
            return None
        host = urlparse(url).netloc
        return m.group(1), f"https://{host}/viewjob?jk={m.group(1)}"
    host = urlparse(url).netloc
    if "glassdoor." not in host:
        return None
    m = GD_ID_RX.search(url)
    if m:
        return m.group(1), url  # Glassdoor has no short public job URL: keep the link from the email
    return None


def _work_mode(pieces: List[str]) -> str:
    """remote / hybrid / office from the card's badges. Several modes listed = the candidate may pick one,
    so remote among them counts as remote (same rule as pracuj.pl)."""
    modes = set()
    for p in pieces:
        p = p.strip(" ·•|,").strip()
        if len(p) > 40:
            continue
        for part in re.split(r"\s*[·•|,]\s*", p):
            if HYBRID_RX.match(part):
                modes.add("hybrid")
            elif REMOTE_RX.match(part):
                modes.add("remote")
            elif OFFICE_RX.match(part):
                modes.add("office")
    for mode in ("remote", "hybrid", "office"):
        if mode in modes:
            return mode
    return ""


def parse_email(raw_html: str, site: str) -> List[Job]:
    """Job cards of one Indeed / Glassdoor email. A card = everything from the first link to a job up to the first
    link to the next job; its title is the first link text that is not a button ("View job", "Apply")."""
    anchors = []  # (pos, end, job ref, text)
    for m in re.finditer(r'<a\b[^>]*\bhref="([^"]+)"[^>]*>(.*?)</a>', raw_html, re.S | re.I):
        ref = _job_ref(decode_link(m.group(1)), site)
        if ref:
            anchors.append((m.start(), m.end(), ref, _text(m.group(2))))
    order: List[str] = []
    for _, _, ref, _ in anchors:
        if ref[0] not in order:
            order.append(ref[0])
    jobs = []
    for n, jid in enumerate(order):
        mine = [a for a in anchors if a[2][0] == jid]
        start = mine[0][0]
        nxt = [a[0] for a in anchors if a[2][0] != jid and a[0] > start]
        end = min(nxt) if nxt else len(raw_html)
        chunk = raw_html[start:end]
        title = next((a[3] for a in mine if a[3] and not SKIP_TEXT.match(a[3]) and len(a[3]) < 150), "")
        if not title:
            continue
        pieces = [_text(x) for x in re.split(r"<[^>]+>", chunk)]
        pieces = [p for p in pieces if p]
        after = pieces[pieces.index(title) + 1:] if title in pieces else pieces
        company, place = "", ""
        for p in after:
            if SKIP_TEXT.match(p) or p == title:
                continue
            if "·" in p:  # "Grupa Agora · zdalnie", "BlueSoft · Warszawa, mazowieckie"
                company, _, place = (x.strip() for x in p.partition("·"))
            elif not company:
                company = p
                continue
            elif not place and len(p) < 80:
                place = p
            break
        url = mine[0][2][1]
        country = COUNTRIES.get(urlparse(url).netloc.split(".")[0], "")
        mode = _work_mode(pieces)
        if REMOTE_RX.match(place) or HYBRID_RX.match(place) or OFFICE_RX.match(place):
            place = ""  # "zdalnie" after the company is the work mode, not a place
        location = f"{country} ({place})" if country and place else (country or place)
        jobs.append(Job(source=site, external_id=jid, title=title, company=company, url=url, apply_url=url,
                        workplace=mode, location=location))
    return jobs


def _list(site: str) -> List[Job]:
    from ..mailbox import _all_mail, with_retry
    from ..secrets import load
    creds = load("mail.json")
    if not creds:
        raise RuntimeError("почта не настроена: выполни ./jh mail-setup")

    def run() -> List[Job]:
        m = imaplib.IMAP4_SSL(creds.get("host", "imap.gmail.com"), timeout=60)
        m.login(creds["user"], creds["password"])
        try:
            folder = _all_mail(m) if "gmail" in creds.get("host", "") else "INBOX"
            if m.select(folder, readonly=True)[0] != "OK":
                m.select("INBOX", readonly=True)
            since = (date.today() - timedelta(days=DAYS)).strftime("%d-%b-%Y")
            jobs: Dict[str, Job] = {}
            for sender in SENDERS[site]:
                typ, data = m.search(None, "FROM", f'"{sender}"', "SINCE", since)
                for i in (data[0] or b"").split():
                    typ, d = m.fetch(i, "(BODY.PEEK[])")
                    if typ != "OK" or not d or not isinstance(d[0], tuple):
                        continue
                    msg = email.message_from_bytes(d[0][1])
                    for part in msg.walk():
                        if part.get_content_type() == "text/html":
                            body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8",
                                                                        "replace")
                            for j in parse_email(body, site):
                                jobs.setdefault(j.external_id, j)
            return list(jobs.values())
        finally:
            try:
                m.logout()
            except Exception:
                pass

    return with_retry(run)


def list_indeed() -> List[Job]:
    return _list("indeed")


def list_glassdoor() -> List[Job]:
    return _list("glassdoor")


def fetch_details(job: Job) -> Job:
    raise NeedsBrowser(f"{job.source} pages need the built-in browser")


# ---- page text from the built-in browser -> job details ----

CLOSED_RX = re.compile(r"this job has expired|job (?:is )?no longer available|no longer accepting applications|"
                       r"this job is no longer|oferta (?:wygasła|jest nieaktualna)|ogłoszenie wygasło|"
                       r"diese stelle ist nicht mehr verfügbar|вакансія (?:більше )?не(?:доступна| активна)", re.I)
PAGE_MODE_LINES = 60  # work-mode badges sit in the job header, near the top of the page text


def apply_page_text(job: Job, text: str) -> Job:
    """Work mode (header badges) and description from the job page's visible text."""
    lines = [l.strip() for l in text.split("\n")]
    mode = _work_mode([l for l in lines[:PAGE_MODE_LINES] if l])
    if mode:
        job.workplace = mode
    start = text.find(job.title) if job.title and job.title in text else 0
    body = text[start:]
    for stop in ("Report job", "Zgłoś ofertę", "Similar jobs", "Podobne oferty", "People also searched",
                 "Hiring Lab", "Show more jobs"):
        k = body.find(stop)
        if k > 200:
            body = body[:k]
    job.description = body.strip()[:15000]
    job.details_loaded = True
    return job


def ingest_page(cfg: dict, key: str, text: str) -> str:
    """Page text of a 'needs_details' Indeed / Glassdoor vacancy → full filters → matched / rejected."""
    from .. import db
    from ..filters import full_check
    from ..pipeline import decide
    con = db.connect()
    row = db.get(con, key)
    if not row:
        return f"{key}: нет такой вакансии"
    if row["status"] != "needs_details":
        return f"{key}: уже в статусе {row['status']}"
    job = db.job_from_row(row)
    if CLOSED_RX.search(text[:5000]):
        db.set_status(con, key, "rejected", f"vacancy closed ({job.source} page)")
        return f"{key}: rejected — вакансия закрыта"
    apply_page_text(job, text)
    db.save_job(con, job)
    stats = {"matched": 0, "rejected": 0}
    reason = decide(con, cfg, job, full_check(job, cfg), stats)
    db.save_job(con, job)
    return f"{key}: {'rejected — ' + reason if reason else 'matched'} ({job.workplace or 'work mode not stated'})"

