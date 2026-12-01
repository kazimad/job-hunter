"""Daily mailbox check: classify employer replies, alert in Telegram, record results in the Excel tracker.

Flow (./jh mail, scheduled hourly but does real work once a day):
  mailbox.fetch (IMAP, read-only) → new emails only (by Message-ID) → skill application-replies (claude -p, Read/Write only)
  → replies table → positive ones: Telegram (+ macOS) → matched vacancy marked "applied" → Excel «Результат» / «Заметки».
"""
from __future__ import annotations

import hashlib
import json
import logging
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Optional

from . import db
from .models import Job
from .config import claude_bin
from .secrets import claude_env

log = logging.getLogger("jobhunter")
DIR = db.ROOT / "data" / "mail"
STATE = DIR / "state.json"

RESULT_RU = {"rejection": "Отказ", "hr_interview": "HR-интервью", "tech_interview": "Тех. интервью",
             "test_task": "Тестовое", "final": "Финал", "offer": "Оффер"}
CATEGORY_RU = {"ack": "заявка получена", "rejection": "отказ", "hr_interview": "приглашение на HR-интервью",
               "tech_interview": "приглашение на тех. интервью", "test_task": "тестовое задание", "final": "финальный этап",
               "offer": "ОФФЕР", "info_request": "просят информацию, чтобы продолжить",
               "other_positive": "позитивный ответ", "other": "ответ"}


def state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(s: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")


def _applications(con, cfg: dict) -> List[dict]:
    apps = [{"key": r["key"], "company": r["company"], "title": r["title"], "status": r["status"]}
            for r in con.execute("SELECT key, company, title, status FROM jobs WHERE status IN ('cv_ready','applied','skipped')")]
    from .excel import legacy_applications
    for i, a in enumerate(legacy_applications(cfg)):
        apps.append({"key": f"legacy:{i}", "company": a["company"], "title": a["title"], "status": a["status"]})
    return apps


def _classify(cfg: dict, emails: List[dict], apps: List[dict]) -> List[dict]:
    run = DIR / datetime.now().strftime("%Y-%m-%d_%H%M")
    run.mkdir(parents=True, exist_ok=True)
    inp, out = run / "input.json", run / "output.json"
    cand = cfg.get("candidate") or {}
    who = {"name": cand.get("name") or "", "ui_language": cand.get("ui_language") or "ru"}
    inp.write_text(json.dumps({"today": date.today().isoformat(), "candidate": who, "emails": emails, "applications": apps},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    cmd = [claude_bin(cfg), "-p", f"/application-replies {inp} {out}",
           "--output-format", "json", "--permission-mode", "acceptEdits",
           "--allowedTools", "Skill", "Read", "Write", "--add-dir", str(run)]
    if cfg.get("claude_model"):
        cmd += ["--model", cfg["claude_model"]]
    p = subprocess.run(cmd, cwd=db.ROOT, capture_output=True, text=True, timeout=900, env=claude_env())
    (run / "claude_stdout.json").write_text(p.stdout or "", encoding="utf-8")
    (run / "claude_stderr.txt").write_text(p.stderr or "", encoding="utf-8")
    try:
        return json.loads(out.read_text(encoding="utf-8")).get("results") or []
    except Exception:
        raise RuntimeError(f"скилл application-replies не вернул результат, см. {run}")


def _ensure_job(con, r: dict) -> Optional[str]:
    """Vacancy key for a relevant reply: the matched one, or a new 'email' row so it shows up in Excel."""
    key = r.get("application_key")
    if key and not str(key).startswith("legacy:") and db.get(con, key):
        return key
    company, title = (r.get("company") or "").strip(), (r.get("title") or "").strip()
    if not company:
        return None
    jid = hashlib.sha1(f"{company.lower()}|{title.lower()}".encode()).hexdigest()[:12]
    job = Job(source="email", external_id=jid, title=title or "(должность из письма)", company=company, url="")
    if db.insert_new(con, job):
        db.set_status(con, job.key, "applied", "из письма работодателя")
    return job.key


def check(cfg: dict, daily: bool = False, emails: Optional[List[dict]] = None) -> dict:
    """Returns stats; with daily=True does nothing if a check already succeeded today."""
    st = state()
    stats = {"skipped_today": False, "emails": 0, "relevant": 0, "positive": [], "negative": 0, "other": 0, "archived": 0}
    if daily and st.get("last_ok") == date.today().isoformat():
        stats["skipped_today"] = True
        return stats
    con = db.connect()
    apps = _applications(con, cfg)
    if emails is None:
        from .mailbox import fetch
        since = date.fromisoformat(st["last_ok"]) - timedelta(days=2) if st.get("last_ok") else \
            date.today() - timedelta(days=int((cfg.get("mail") or {}).get("first_run_days", 30)))
        emails = fetch(since, {a["company"] for a in apps})
    seen = {r[0] for r in con.execute("SELECT message_id FROM replies")}
    emails = [e for e in emails if e["message_id"] not in seen]
    stats["emails"] = len(emails)
    if emails:
        by_id = {e["message_id"]: e for e in emails}
        for r in _classify(cfg, emails, apps):
            e = by_id.get(r.get("message_id"))
            if not e:
                continue
            cat = r.get("category") if r.get("relevant") else "irrelevant"
            key = _ensure_job(con, r) if r.get("relevant") else None
            con.execute("INSERT OR REPLACE INTO replies (message_id, job_key, received, sender, subject, category, positive, "
                        "summary, next_step, processed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (e["message_id"], key, e["date"], e["from"], e["subject"], cat, int(bool(r.get("positive"))),
                         r.get("summary") or "", r.get("next_step") or "", datetime.now().isoformat(timespec="seconds")))
            if not r.get("relevant"):
                continue
            stats["relevant"] += 1
            if key and (cat in RESULT_RU or cat == "ack" or r.get("positive")):  # they got the application
                row = db.get(con, key) if key else None
                if row and row["status"] in ("cv_ready", "skipped", "matched"):
                    db.set_status(con, key, "applied", "ответ работодателя по почте")
            item = {"company": r.get("company") or "", "title": r.get("title") or "", "category": cat,
                    "summary": r.get("summary") or "", "next_step": r.get("next_step") or "", "from": e["from"],
                    "subject": e["subject"], "date": e["date"]}
            if r.get("positive"):
                stats["positive"].append(item)
            elif cat == "rejection":
                stats["negative"] += 1
            else:
                stats["other"] += 1
        con.commit()
    stats["archived"] = archive_pending(con, cfg)
    st["last_ok"] = date.today().isoformat()
    st["last_run"] = datetime.now().isoformat(timespec="seconds")
    save_state(st)
    return stats


def archive_pending(con, cfg: dict) -> int:
    """Archive confirmation / rejection emails (config mail.archive_categories) not archived yet."""
    cats = (cfg.get("mail") or {}).get("archive_categories", ["ack", "rejection"])
    if not cats:
        return 0
    q = ",".join("?" * len(cats))
    ids = [r[0] for r in con.execute(f"SELECT message_id FROM replies WHERE archived=0 AND category IN ({q})", cats)]
    if not ids:
        return 0
    from .mailbox import archive
    done = archive(ids)
    for mid in done:
        con.execute("UPDATE replies SET archived=1 WHERE message_id=?", (mid,))
    con.commit()
    log.info("Archived %d of %d confirmation/rejection emails", len(done), len(ids))
    return len(done)


def latest_by_job(con) -> dict:
    """job_key -> latest relevant reply row (for the Excel tracker)."""
    out = {}
    for r in con.execute("SELECT * FROM replies WHERE job_key IS NOT NULL AND category != 'irrelevant' ORDER BY received"):
        out[r["job_key"]] = r
    return out
