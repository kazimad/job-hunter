"""pracuj.pl recommendation emails (rekomendacje@wysylka.pracuj.pl) read from your mailbox.

pracuj.pl itself sits behind a Cloudflare bot challenge and the project does not try to get around it, so:
1. list_jobs() (unattended): reads the emails over IMAP (read-only) and takes each offer card's title, salary, company
   and city. The cards say nothing about the work mode and have no description.
2. fetch_details() raises NeedsBrowser: vacancies that pass the title / salary / company filters wait in status
   "needs_details" until an interactive Claude session opens them in the built-in browser and hands the page text to
   `./jh pracuj details <key> <file>` (see .claude/skills/pracuj-offers).
"""
from __future__ import annotations

import email
import html as _html
import imaplib
import re
from datetime import date, timedelta
from typing import Dict, List

from ..models import Job, NeedsBrowser
from ..salary import make_range

SENDER = "rekomendacje@wysylka.pracuj.pl"
DAYS = 14
OFFER_RX = re.compile(r"https://(?:www\.)?pracuj\.pl/praca/[^\"'?#\s]+,oferta,(\d+)")
SALARY_RX = re.compile(r"(\d[\d\s]*(?:,\d+)?)(?:\s*[-–]\s*(\d[\d\s]*(?:,\d+)?))?\s*zł\s*(netto|brutto)?[^/|]*/\s*(godz|mies|rok|dzie)", re.I)
BADGES = re.compile(r"\s*(Najlepiej dopasowana|Tu zarobisz najwięcej!|Śpiesz się!|Hit!|Nowość!|Wyprzedź innych kandydatów|"
                    r"Jeszcze ciepłe)\s*$", re.I)


def _text(s: str) -> str:
    s = re.sub(r"(?s)<!--.*?-->", "", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", _html.unescape(s)).replace("\xa0", " ").strip()


def salary_ranges(text: str) -> List[dict]:
    """'90-140 zł netto (+ VAT) / godz.' → b2b per hour; 'brutto' → employment contract."""
    out = []
    for m in SALARY_RX.finditer(text or ""):
        num = lambda v: float(v.replace(" ", "").replace(",", ".")) if v else None
        kind = "b2b" if (m.group(3) or "").lower() == "netto" or "b2b" in text.lower() else \
            "uop" if (m.group(3) or "").lower() == "brutto" else ""
        r = make_range(num(m.group(1)), num(m.group(2)), "PLN", m.group(4), kind)
        if r:
            out.append(r)
    return out


# salary as written on the offer page: the header ("10 000–14 000 zł brutto / mies.", "120–150 zł netto (+ VAT) / godz.")
# and free text in the description ("Salary range: B2B: 7000 - 7500 Euro/month - netto", "$40-50/h")
PAGE_SALARY_RX = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[ ]\d{3})+|\d+)(?:[.,]\d+)?\s*(?:k\b)?\s*(?:[-–]\s*(\d{1,3}(?:[ ]\d{3})+|\d+)(?:[.,]\d+)?)?\s*"
    r"(zł|pln|euro|eur|€|usd|\$)\s*(netto|brutto|net|gross)?\s*(?:\(\s*\+\s*vat\s*\))?\s*"
    r"(?:/|per|a)\s*(godz|h\b|hour|mies|month|mth|m-c|rok|year|dzie|day)", re.I)
CURRENCIES = {"zł": "PLN", "pln": "PLN", "euro": "EUR", "eur": "EUR", "€": "EUR", "usd": "USD", "$": "USD"}
SIMILAR_OFFERS = ("Sprawdź podobne oferty", "Podobne oferty", "Similar offers", "Check similar offers")


def page_salary(text: str) -> tuple:
    """Salary ranges written on the offer page → ("snippet; snippet", [range, ...]). Other companies' offers in the
    «Sprawdź podobne oferty» block are cut off first, so their salaries never count."""
    for stop in SIMILAR_OFFERS:
        k = text.find(stop)
        if k > 0:
            text = text[:k]
    text = text.replace("\xa0", " ")
    snippets, out = [], []
    for m in PAGE_SALARY_RX.finditer(text):
        num = lambda v: float(v.replace(" ", "")) if v else None
        word = (m.group(4) or "").lower()
        around = text[max(0, m.start() - 60): m.end() + 25].lower()
        if word in ("netto", "net") or "b2b" in around or "netto" in around:
            kind = "b2b"
        elif word in ("brutto", "gross") or "brutto" in around or "umowa o pracę" in around:
            kind = "uop"
        else:
            kind = ""
        r = make_range(num(m.group(1)), num(m.group(2)), CURRENCIES[m.group(3).lower()], m.group(5), kind)
        if r and r not in out:
            out.append(r)
            snippets.append(" ".join(m.group(0).split()))
    return "; ".join(snippets), out


def parse_email(raw_html: str) -> List[Job]:
    """Offer cards of one recommendation email. A card = the anchors titled "link do oferty" between this offer's
    first link and the next offer's: [title, salary (optional), company] followed by <span>city</span>."""
    ids: List[str] = []
    for m in OFFER_RX.finditer(raw_html):
        if m.group(1) not in ids:
            ids.append(m.group(1))
    jobs = []
    for n, oid in enumerate(ids):
        a = raw_html.find(f",oferta,{oid}")
        b = raw_html.find(f",oferta,{ids[n + 1]}") if n + 1 < len(ids) else len(raw_html)
        chunk = raw_html[a:b]
        url = OFFER_RX.search(raw_html[raw_html.rfind("https://", 0, a + 1):]).group(0)
        anchors = [_text(x) for x in re.findall(r'title="link do oferty"[^>]*>(.*?)</a>', chunk, re.S)]
        anchors = [x for x in anchors if x]
        if not anchors:
            continue
        title = BADGES.sub("", anchors[0].lstrip("! ").strip())
        company_m = re.search(r"<mj-text>\s*<a[^>]*>(.*?)</a>\s*</mj-text>\s*(?:<span[^>]*>(.*?)</span>)?", chunk, re.S)
        company = _text(company_m.group(1)) if company_m else (anchors[-1] if len(anchors) > 1 else "")
        city = _text(company_m.group(2) or "") if company_m else ""
        sal = next((x for x in anchors[1:] if "zł" in x), "")
        jobs.append(Job(
            source="pracuj", external_id=oid, title=title, company=company,
            url=url.replace("https://pracuj.pl", "https://www.pracuj.pl"),
            location=f"Poland ({city})" if city else "Poland",
            salary=sal, salary_ranges=salary_ranges(sal),
            apply_url=url.replace("https://pracuj.pl", "https://www.pracuj.pl"),
        ))
    return jobs


def list_jobs() -> List[Job]:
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
            typ, data = m.search(None, "FROM", f'"{SENDER}"', "SINCE", since)
            jobs: Dict[str, Job] = {}
            for i in (data[0] or b"").split():
                typ, d = m.fetch(i, "(BODY.PEEK[])")
                if typ != "OK" or not d or not isinstance(d[0], tuple):
                    continue
                msg = email.message_from_bytes(d[0][1])
                for part in msg.walk():
                    if part.get_content_type() == "text/html":
                        body = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                        for j in parse_email(body):
                            jobs.setdefault(j.external_id, j)
            return list(jobs.values())
        finally:
            try:
                m.logout()
            except Exception:
                pass

    return with_retry(run)


def fetch_details(job: Job) -> Job:
    raise NeedsBrowser("pracuj.pl pages need the built-in browser")


# ---- page text from the built-in browser -> job details ----

# the page language follows the browser: Polish or English labels
WORK_MODES = (("praca zdalna", "remote"), ("home office work", "remote"), ("remote work", "remote"),
              ("praca hybrydowa", "hybrid"), ("hybrid work", "hybrid"),
              ("praca stacjonarna", "office"), ("full office work", "office"),
              ("praca mobilna", "office"), ("mobile work", "office"))


def apply_page_text(job: Job, text: str) -> Job:
    """Fill work mode, salary, seniority and description from the offer page's visible text."""
    low = text.lower()
    # Work mode comes only from the badge lines under the title ("praca zdalna, praca hybrydowa (do uzgodnienia)",
    # "hybrid work3 days per wk. on-site", "Whole Poland (remote work)"). A list of modes means the candidate may pick
    # one, so remote among them counts as remote. The badge lines are dropped from the description: the office
    # filter would read "full office work, home office work" there as an office requirement.
    lines = text.split("\n")
    modes, keep = [], []
    for n, line in enumerate(lines):
        l = line.strip().lower()
        found = [mode for words, mode in WORK_MODES if words in l]
        rest = l
        for words, _ in WORK_MODES:
            rest = rest.replace(words, "")
        rest = re.sub(r"do uzgodnienia|to be agreed|remote work|praca zdalna|whole poland|cała polska|"
                      r"\d+\s*(?:dzień|dni|days?)\s*(?:w|per|a)\s*(?:tyg|mies|wk|week|month|mth)\w*|"
                      r"on-site|w biurze|stacjonarnie|[,\s.()]", "", rest)
        if found and n < 80 and not rest:
            modes += found
            continue
        keep.append(line)
    job.workplace = "remote" if "remote" in modes else (modes[0] if modes else "")
    text = "\n".join(keep)
    # the page's salary wins over the one from the recommendation email: the email may show a different contract
    # (e.g. 10–14k zł brutto in the email, «B2B: 7000 - 7500 Euro/month» on the page)
    sal_text, sal_ranges = page_salary(text)
    if sal_ranges:
        job.salary, job.salary_ranges = sal_text, sal_ranges
    lvl = re.search(r"\n[^\n(]*(?:specjalist|specialist|ekspert|expert|kierownik|manager|asystent|assistant|praktykant|"
                    r"trainee|intern)[^\n(]*\((junior|mid / regular|senior|expert|lead|manager|team manager)[^)]*\)", low)
    if lvl:
        job.seniority = lvl.group(1).replace("mid / regular", "mid")
    # cut site navigation before the title and the legal footer after the apply button
    start = text.find(job.title) if job.title in text else 0
    body = text[start:]
    for stop in ("Klikając w przycisk", "By clicking", "Administratorem Twoich danych", "Podobne oferty", "Similar offers"):
        k = body.find(stop)
        if k > 0:
            body = body[:k]
    job.description = body.strip()[:15000]
    job.details_loaded = True
    return job


CLOSED_RX = re.compile(r"oferta (?:wygasła|jest nieaktualna|została zakończona)|ogłoszenie (?:wygasło|jest nieaktualne)|"
                       r"rekrutacja (?:została )?zakończona|(?:this )?offer (?:has )?expired|offer is no longer (?:valid|active)|"
                       r"recruitment (?:has )?(?:ended|closed)", re.I)


def pending(con) -> List[dict]:
    from .. import db
    return [{"key": r["key"], "url": r["url"], "title": r["title"], "company": r["company"]}
            for r in db.by_status(con, "needs_details")]


def ingest_page(cfg: dict, key: str, text: str) -> str:
    """Page text of a 'needs_details' vacancy (from the built-in browser) → full filters → matched / rejected.
    Returns the new status and reason as one line."""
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
    if CLOSED_RX.search(text[:4000]):
        db.set_status(con, key, "rejected", "vacancy closed (pracuj.pl page)")
        return f"{key}: rejected — вакансия закрыта"
    apply_page_text(job, text)
    db.save_job(con, job)
    stats = {"matched": 0, "rejected": 0}
    reason = decide(con, cfg, job, full_check(job, cfg), stats)
    db.save_job(con, job)  # keeps the computed PLN/h rate
    return f"{key}: {'rejected — ' + reason if reason else 'matched'} ({job.workplace or 'work mode not stated'})"
