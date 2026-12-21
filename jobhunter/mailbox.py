"""Read-only IMAP access: fetch recent emails that may be replies from employers.

Opens the mailbox read-only (EXAMINE), never marks, moves or deletes anything.
"""
from __future__ import annotations

import email
import imaplib
import re
from datetime import date, datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from typing import Iterable, List

from .models import html_to_text
from .secrets import load

KEYWORDS = re.compile(
    r"application|applied|apply|candida|interview|recruit|hiring|position|role|offer|unfortunately|next step|"
    r"assessment|test task|home assignment|aplikacj|rekrutac|kandyda|rozmow|stanowisk|oferta|niestety|zadanie|"
    r"zgłoszeni|вакансі|ваканси|собеседов|співбесід|резюме|відгук|отклик|кандидат", re.I)
SKIP_SENDERS = re.compile(r"no-?reply@(justjoin|nofluffjobs|linkedin|djinni|indeed|glassdoor)|jobalerts|newsletter|"
                          r"notifications@github|calendar-notification", re.I)
SKIP_SUBJECTS = re.compile(r"job alert|new jobs for you|oferty pracy dla ciebie|nowe oferty|вакансії для вас|"
                           r"weekly digest|newsletter", re.I)


NETWORK_ERRORS = (OSError, imaplib.IMAP4.abort, EOFError)  # resets, timeouts, offline, dropped TLS


def with_retry(fn, attempts: int = 3, pause: float = 20.0):
    """Run fn(); on a network error retry with growing pauses (Gmail sometimes drops IMAP connections)."""
    import time
    for i in range(attempts):
        try:
            return fn()
        except NETWORK_ERRORS:
            if i == attempts - 1:
                raise
            time.sleep(pause * (i + 1))


def _h(v) -> str:
    try:
        return str(make_header(decode_header(v or "")))
    except Exception:
        return v or ""


def _body(msg) -> str:
    plain, html = "", ""
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart" or part.get("Content-Disposition", "").startswith("attachment"):
            continue
        try:
            text = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            continue
        if part.get_content_type() == "text/plain" and not plain:
            plain = text
        elif part.get_content_type() == "text/html" and not html:
            html = text
    text = plain or html_to_text(html)
    # drop quoted history of the thread
    text = re.split(r"\n(?:On .{5,80} wrote:|W dniu .{5,80} napisał|-----Original Message-----|From: .*\nSent: )", text)[0]
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _all_mail(m: imaplib.IMAP4_SSL) -> str:
    """Gmail's "All Mail" folder, found by its \\All flag (its name depends on the interface language)."""
    typ, folders = m.list()
    for f in folders or []:
        line = f.decode(errors="replace") if isinstance(f, bytes) else str(f)
        if "\\All" in line:
            name = line.rsplit(' "/" ', 1)[-1].strip()
            return name if name.startswith('"') else f'"{name}"'
    return "INBOX"


def fetch(since: date, companies: Iterable[str], limit: int = 80) -> List[dict]:
    return with_retry(lambda: _fetch(since, companies, limit))


def _fetch(since: date, companies: Iterable[str], limit: int = 80) -> List[dict]:
    """Emails since `since` that look like employer replies (keyword or known company in sender/subject/body)."""
    creds = load("mail.json")
    if not creds:
        raise RuntimeError("почта не настроена: выполни ./jh mail-setup")
    names = [c.lower() for c in companies if c and len(c) >= 3]
    m = imaplib.IMAP4_SSL(creds.get("host", "imap.gmail.com"), timeout=60)
    m.login(creds["user"], creds["password"])
    try:
        folder = _all_mail(m) if "gmail" in creds.get("host", "") else "INBOX"
        if m.select(folder, readonly=True)[0] != "OK":
            m.select("INBOX", readonly=True)
        typ, data = m.search(None, "SINCE", since.strftime("%d-%b-%Y"))
        ids = (data[0] or b"").split()[-600:]
        out: List[dict] = []
        for i in reversed(ids):
            typ, d = m.fetch(i, "(BODY.PEEK[])")
            if typ != "OK" or not d or not isinstance(d[0], tuple):
                continue
            msg = email.message_from_bytes(d[0][1])
            sender, subject = _h(msg.get("From")), _h(msg.get("Subject"))
            addr = parseaddr(sender)[1].lower()
            if addr == creds["user"].lower() or SKIP_SENDERS.search(sender) or SKIP_SUBJECTS.search(subject):
                continue
            body = _body(msg)
            hay = f"{sender}\n{subject}\n{body[:4000]}".lower()
            if not (KEYWORDS.search(hay) or any(n in hay for n in names)):
                continue
            try:
                when = parsedate_to_datetime(msg.get("Date")).isoformat(timespec="minutes")
            except Exception:
                when = datetime.now().isoformat(timespec="minutes")
            out.append({"message_id": (msg.get("Message-ID") or f"{addr}|{subject}|{when}").strip(),
                        "from": sender, "subject": subject, "date": when, "body": body[:3500]})
            if len(out) >= limit:
                break
        return out
    finally:
        try:
            m.logout()
        except Exception:
            pass


def archive(message_ids: List[str]) -> List[str]:
    return with_retry(lambda: _archive(message_ids))


def _archive(message_ids: List[str]) -> List[str]:
    """Archive emails by Message-ID: Gmail → remove the Inbox label (stays in All Mail, like the Archive button);
    other servers → move from INBOX to an "Archive" folder. Nothing is deleted. Returns the archived Message-IDs."""
    creds = load("mail.json")
    if not creds or not message_ids:
        return []
    m = imaplib.IMAP4_SSL(creds.get("host", "imap.gmail.com"), timeout=60)
    m.login(creds["user"], creds["password"])
    done: List[str] = []
    try:
        gmail = "gmail" in creds.get("host", "")
        folder = _all_mail(m) if gmail else "INBOX"
        if m.select(folder)[0] != "OK":  # read-write
            raise RuntimeError(f"не удалось открыть папку {folder}")
        for mid in message_ids:
            typ, data = m.uid("SEARCH", None, "HEADER", "Message-ID", mid.strip("<>"))
            uids = (data[0] or b"").split() if typ == "OK" else []
            if not uids:
                continue
            ok = True
            for uid in uids:
                if gmail:
                    typ, _ = m.uid("STORE", uid, "-X-GM-LABELS", "(\\Inbox)")
                else:
                    typ, _ = m.uid("MOVE", uid, "Archive")
                ok = ok and typ == "OK"
            if ok:
                done.append(mid)
        return done
    finally:
        try:
            m.logout()
        except Exception:
            pass
