from __future__ import annotations

import json
import logging
import re
import subprocess
from pathlib import Path

from . import db
from .filters import avoided_company, full_check, quick_check
from .models import NeedsBrowser
from .salary import priority as salary_priority
from .sources import all_sources
from .tailor import tailor

log = logging.getLogger("jobhunter")
LIMIT_RX = re.compile(r"hit your .*limit|usage limit|out of usage credits|rate limit|"
                      r"failed to authenticate|oauth access token is invalid|\b401\b|please run /login|not logged in", re.I)


def fetch(cfg: dict) -> dict:
    """Pull listings, store unseen ones, filter, load details for the survivors."""
    con = db.connect()
    stats = {"seen": 0, "new": 0, "matched": 0, "rejected": 0, "errors": 0, "error_details": []}
    for name, (list_jobs, fetch_details) in all_sources(cfg).items():
        try:
            jobs = list_jobs()
        except Exception as e:
            log.error("%s: listing failed: %s", name, e)
            stats["errors"] += 1
            stats["error_details"].append(f"{name}: не удалось получить список вакансий — {str(e)[:200]}")
            continue
        log.info("%s: %d listings", name, len(jobs))
        if not jobs and name in cfg.get("sources", []):
            # a job board never has zero mobile vacancies: most likely its API changed
            stats["errors"] += 1
            stats["error_details"].append(f"{name}: 0 вакансий — похоже, сайт поменял API, парсер нужно обновить")
        process_jobs(con, cfg, name, jobs, fetch_details, stats)
    return stats


def process_jobs(con, cfg: dict, name: str, jobs, fetch_details, stats: dict) -> None:
    """Store unseen vacancies, run all filters, load details for survivors; updates stats in place."""
    for job in jobs:
        stats["seen"] += 1
        if not db.insert_new(con, job):
            continue
        stats["new"] += 1
        reason = quick_check(job, cfg)
        if not reason:
            try:
                fetch_details(job)
                db.save_job(con, job)
                reason = full_check(job, cfg)
            except NeedsBrowser:
                db.save_job(con, job)
                db.set_status(con, job.key, "needs_details", "page opens only in a browser")
                stats["needs_details"] = stats.get("needs_details", 0) + 1
                log.info("  ? %s | %s | waits for the browser", job.title, job.company)
                continue
            except Exception as e:
                if "HTTP Error 404" in str(e) or "HTTP Error 410" in str(e):
                    # listed but the page is gone: the vacancy was closed
                    db.set_status(con, job.key, "rejected", "vacancy page not found (closed)")
                    stats["rejected"] += 1
                    continue
                log.warning("%s: details failed: %s", job.key, e)
                # leave as 'new' so the next run retries it
                con.execute("DELETE FROM jobs WHERE key=?", (job.key,)); con.commit()
                stats["errors"] += 1
                if len(stats["error_details"]) < 5:
                    stats["error_details"].append(f"{name}: детали «{job.title}» ({job.company}) — {str(e)[:150]}")
                continue
        decide(con, cfg, job, reason, stats)


def decide(con, cfg: dict, job, reason: str, stats: dict) -> str:
    """Final checks after details are loaded; sets status matched / rejected. Returns the rejection reason or ''."""
    if not reason:
        dup = _duplicate_of(con, job)
        if dup:
            reason = f"duplicate of {dup}"
    if not reason:
        reason = already_applied(cfg, job)
    if not reason:
        cap = int(cfg.get("max_per_company", 0) or 0)
        if cap and _company_count(con, job) >= cap:
            reason = f"already {cap} vacancies from this company in the queue"
    if not reason:
        prev = _existing_cv_folder(cfg, job)
        if prev:
            reason = f"CV already made earlier: {prev}"
    if reason:
        db.set_status(con, job.key, "rejected", reason)
        stats["rejected"] += 1
        log.info("  - %s | %s | %s", job.title, job.company, reason)
    else:
        db.set_status(con, job.key, "matched")
        stats["matched"] += 1
        log.info("  + %s | %s", job.title, job.company)
    return reason


_COMPANY_NOISE = re.compile(r"\b(sp\.?\s*z\s*o\.?\s*o\.?|spółka.*|s\.a\.|sa|polska|poland|ltd|gmbh|inc)\b|[^\w\s]", re.I)
_TITLE_NOISE = re.compile(r"\((?:[kmfxnwd]/)+[kmfxnwd]\*?\)|\b(praca zdalna|remote|freelance)\b|[^\w\s]", re.I)


def _norm(s: str, rx: re.Pattern) -> str:
    return " ".join(rx.sub(" ", s.lower()).split())


def _duplicate_of(con, job) -> str:
    """Same company + same title already matched/handled (multi-city posts, cross-posted on both sites)."""
    c, t = _norm(job.company, _COMPANY_NOISE), _norm(job.title, _TITLE_NOISE)
    for row in con.execute("SELECT key, title, company FROM jobs WHERE status NOT IN ('new','rejected') AND key != ?", (job.key,)):
        if _norm(row["company"], _COMPANY_NOISE) == c and _norm(row["title"], _TITLE_NOISE) == t:
            return row["key"]
    return ""


def already_applied(cfg: dict, job) -> str:
    """Same company + same title as an application in your manual tracking sheets."""
    from .excel import legacy_applications
    c, t = _norm(job.company, _COMPANY_NOISE), _norm(job.title, _TITLE_NOISE)
    for a in legacy_applications(cfg):
        if _norm(a["company"], _COMPANY_NOISE) == c and _norm(a["title"], _TITLE_NOISE) == t:
            return f"already applied earlier (tracking sheet: {a['status']})"
    return ""


def _company_count(con, job) -> int:
    c = _norm(job.company, _COMPANY_NOISE)
    # earlier applications imported from your sheets (source 'history') do not count toward the cap
    rows = con.execute("SELECT company FROM jobs WHERE status IN ('matched','cv_ready','applied','cv_error') "
                       "AND source != 'history' AND key != ?", (job.key,))
    return sum(1 for r in rows if _norm(r["company"], _COMPANY_NOISE) == c)


def _existing_cv_folder(cfg: dict, job) -> str:
    """You already applied to this company manually (folder '<Company> - Android' exists)."""
    c = _norm(job.company, _COMPANY_NOISE)
    for name in _cv_folder_names(cfg):
        base = re.sub(r"\s*\(\d+\)$", "", name).rsplit(" - ", 1)[0]
        if _norm(base, _COMPANY_NOISE) == c:
            return name
    return ""


def _cv_folder_names(cfg: dict) -> list:
    """Folder names in the CV output dir and the old CV dirs. Background (launchd) jobs may not read ~/Desktop,
    so the old dirs' names are cached in data/legacy_cv_folders.txt whenever they can be read."""
    cache = db.ROOT / "data" / "legacy_cv_folders.txt"
    names = []
    out_dir = Path(cfg.get("cv_output_dir", "")).expanduser()
    if out_dir.is_dir():
        names += [d.name for d in out_dir.iterdir() if d.is_dir()]
    legacy = []
    try:
        for root in cfg.get("legacy_cv_dirs", []):
            legacy += [d.name for d in Path(root).expanduser().iterdir() if d.is_dir()]
        cache.write_text("\n".join(legacy), encoding="utf-8")
    except (PermissionError, FileNotFoundError, OSError):
        legacy = cache.read_text(encoding="utf-8").splitlines() if cache.exists() else []
    return names + legacy


def recheck(cfg: dict) -> dict:
    """Re-run all filters on vacancies still waiting for a CV (after config changes, e.g. the rate filter)."""
    con = db.connect()
    stats = {"checked": 0, "rejected": 0}
    for row in db.by_status(con, "matched"):
        job = db.job_from_row(row)
        stats["checked"] += 1
        reason = quick_check(job, cfg) or full_check(job, cfg) or already_applied(cfg, job)
        db.save_job(con, job)  # keeps the computed PLN/h rate
        if reason:
            db.set_status(con, job.key, "rejected", reason)
            stats["rejected"] += 1
            log.info("  - %s | %s | %s", job.title, job.company, reason)
    return stats


def rebuild_low_coverage(cfg: dict, limit: int = 0, force: bool = False) -> dict:
    """Rebuild CVs in the queue (cv_ready) whose ATS coverage is below cfg ats_min_coverage, in their own folders."""
    con = db.connect()
    ats_min = float(cfg.get("ats_min_coverage", 95))
    rows = []
    for r in db.by_status(con, "cv_ready"):
        info = json.loads(r["cv_info"] or "{}")
        try:
            cov = float(info.get("coverage"))
        except (TypeError, ValueError):
            cov = 0.0
        if cov < ats_min and not (info.get("below_target") and not force):
            rows.append((cov, r))  # CVs already rebuilt to their honest maximum are skipped unless force
    rows.sort(key=lambda x: salary_priority(db.job_from_row(x[1]), cfg))
    stats = {"rebuilt": 0, "reached": 0, "below": [], "errors": 0, "left": 0}
    for i, (cov, r) in enumerate(rows[: limit or len(rows)]):
        job = db.job_from_row(r)
        log.info("Rebuilding CV (%s%% < %s%%): %s | %s", cov, ats_min, job.title, job.company)
        status, info = tailor(job, cfg, folder=r["cv_folder"] or "", start_info=json.loads(r["cv_info"] or "{}"))
        if status == "cv_error" and LIMIT_RX.search(str(info.get("reason", ""))):
            stats["limit"] = " ".join(str(info.get("reason", "")).split())[:160]
            stats["left"] = len(rows) - i
            log.warning("Claude usage limit reached, stopping: %s", stats["limit"])
            break
        if status != "cv_ready":
            stats["errors"] += 1
            log.warning("  -> %s %s (old CV kept)", status, info.get("reason", ""))
            continue
        db.set_status(con, job.key, "cv_ready", "", cv_folder=info.get("folder", r["cv_folder"]), cv_info=info)
        stats["rebuilt"] += 1
        new_cov = info.get("coverage")
        if info.get("below_target"):
            stats["below"].append(f"{job.company}: {new_cov}%")
        else:
            stats["reached"] += 1
        log.info("  -> %s%% %s", new_cov, "(below target)" if info.get("below_target") else "")
    return stats


def tailor_matched(cfg: dict, limit: int = 0, key: str = "") -> dict:
    con = db.connect()
    rows = [db.get(con, key)] if key else db.by_status(con, "matched")
    rows = [r for r in rows if r is not None]
    # desired rate first, then unknown salary, then slightly below the desired rate
    rows.sort(key=lambda r: salary_priority(db.job_from_row(r), cfg))
    limit = limit or int(cfg.get("max_cv_per_run", 10))
    stats = {"cv_ready": 0, "cv_skipped": 0, "cv_error": 0, "done": [], "failed": [], "left": max(0, len(rows) - limit)}
    for row in rows[:limit]:
        fresh = db.get(con, row["key"])
        if not key and (fresh is None or fresh["status"] != "matched"):
            continue  # changed meanwhile (e.g. rejected by ./jh recheck)
        job = db.job_from_row(row)
        if avoided_company(job.company, cfg):
            db.set_status(con, job.key, "rejected", f"avoided company: {avoided_company(job.company, cfg)}")
            continue
        if already_applied(cfg, job):
            db.set_status(con, job.key, "rejected", already_applied(cfg, job))
            continue
        # re-check the filters right before tailoring: a vacancy found to be hybrid / office / below rate
        # since it was matched is dropped here, with no CV and no further work on it
        reason = full_check(job, cfg)
        if reason:
            db.set_status(con, job.key, "rejected", reason)
            log.info("Skipped before tailoring: %s | %s: %s", job.title, job.company, reason)
            continue
        log.info("Tailoring CV: %s | %s", job.title, job.company)
        status, info = tailor(job, cfg)
        if status == "cv_error" and LIMIT_RX.search(str(info.get("reason", ""))):
            # Claude usage limit: keep the vacancy in the queue and stop; the rest waits for the next run
            stats["limit"] = " ".join(str(info.get("reason", "")).split())[:160]
            stats["left"] += sum(1 for r in rows[rows.index(row):limit])
            log.warning("Claude usage limit reached, stopping: %s", stats["limit"])
            break
        db.set_status(con, job.key, status, info.get("reason", ""), cv_folder=info.get("folder", ""), cv_info=info)
        stats[status] += 1
        if status == "cv_ready":
            stats["done"].append({"company": job.company, "title": job.title, "url": job.url, "coverage": info.get("coverage")})
        elif status == "cv_error":
            stats["failed"].append({"company": job.company, "title": job.title, "url": job.url,
                                    "reason": " ".join(str(info.get("reason", "")).split())[-200:]})
        log.info("  -> %s %s", status, info.get("folder") or info.get("reason", ""))
    return stats


def notify(title: str, text: str, subtitle: str = "") -> None:
    script = f'display notification {json_str(text)} with title {json_str(title)}'
    if subtitle:
        script += f' subtitle {json_str(subtitle)}'
    script += ' sound name "Glass"'
    subprocess.run(["osascript", "-e", script], check=False)


def json_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
