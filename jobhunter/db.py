"""SQLite storage. One row per vacancy, keyed by "<source>:<slug>".

Status flow:
  new -> rejected (reason)            filtered out
  new -> matched                      passed filters, waits for CV
  new -> needs_details                pracuj.pl / Indeed / Glassdoor: page must be opened in the built-in browser (./jh pracuj)
  matched -> cv_ready | cv_error | cv_skipped (cv-creator refused, e.g. not remote)
  cv_ready -> applied | skipped       decided by you in the review UI
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .models import Job

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "jobs.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key          TEXT PRIMARY KEY,
    source       TEXT NOT NULL,
    title        TEXT,
    company      TEXT,
    url          TEXT,
    data         TEXT NOT NULL,          -- Job as JSON
    status       TEXT NOT NULL DEFAULT 'new',
    reason       TEXT DEFAULT '',
    cv_folder    TEXT DEFAULT '',
    cv_info      TEXT DEFAULT '',        -- JSON reported by cv-creator
    first_seen   TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS replies (
    message_id   TEXT PRIMARY KEY,
    job_key      TEXT,                   -- matched vacancy (jobs.key) or NULL
    received     TEXT,                   -- email date, ISO
    sender       TEXT,
    subject      TEXT,
    category     TEXT,                   -- irrelevant | ack | rejection | hr_interview | tech_interview | test_task | final | offer | info_request | other_positive | other
    positive     INTEGER DEFAULT 0,
    summary      TEXT,
    next_step    TEXT,
    processed_at TEXT NOT NULL,
    archived     INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS replies_job ON replies(job_key);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(replies)")}
    if "archived" not in cols:  # databases created before the archive feature
        con.execute("ALTER TABLE replies ADD COLUMN archived INTEGER DEFAULT 0")
    return con


def job_from_row(row: sqlite3.Row) -> Job:
    return Job(**json.loads(row["data"]))


def exists(con: sqlite3.Connection, key: str) -> bool:
    return con.execute("SELECT 1 FROM jobs WHERE key=?", (key,)).fetchone() is not None


def insert_new(con: sqlite3.Connection, job: Job) -> bool:
    """Insert if unseen. Returns True when the vacancy is new."""
    if exists(con, job.key):
        return False
    t = now()
    con.execute(
        "INSERT INTO jobs(key, source, title, company, url, data, status, first_seen, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (job.key, job.source, job.title, job.company, job.url, json.dumps(asdict(job), ensure_ascii=False), "new", t, t),
    )
    con.commit()
    return True


def save_job(con: sqlite3.Connection, job: Job) -> None:
    # title/company can change once details are loaded (e.g. djinni lists have no company)
    con.execute("UPDATE jobs SET data=?, title=?, company=?, updated_at=? WHERE key=?",
                (json.dumps(asdict(job), ensure_ascii=False), job.title, job.company, now(), job.key))
    con.commit()


def set_status(con: sqlite3.Connection, key: str, status: str, reason: str = "",
               cv_folder: Optional[str] = None, cv_info: Optional[dict] = None) -> None:
    sets, args = ["status=?", "reason=?", "updated_at=?"], [status, reason, now()]
    if cv_folder is not None:
        sets.append("cv_folder=?"); args.append(cv_folder)
    if cv_info is not None:
        sets.append("cv_info=?"); args.append(json.dumps(cv_info, ensure_ascii=False))
    args.append(key)
    con.execute(f"UPDATE jobs SET {', '.join(sets)} WHERE key=?", args)
    con.commit()


def by_status(con: sqlite3.Connection, *statuses: str) -> List[sqlite3.Row]:
    q = ",".join("?" * len(statuses))
    return con.execute(f"SELECT * FROM jobs WHERE status IN ({q}) ORDER BY first_seen DESC", statuses).fetchall()


def get(con: sqlite3.Connection, key: str) -> Optional[sqlite3.Row]:
    return con.execute("SELECT * FROM jobs WHERE key=?", (key,)).fetchone()
