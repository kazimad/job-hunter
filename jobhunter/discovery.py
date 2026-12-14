"""Open-web discovery of new vacancies via the job-discovery skill (headless `claude -p`).

1. Writes a context file: companies / domains we already parse, known vacancy URLs, avoided companies, budgets.
2. Runs `claude -p` with the project skill .claude/skills/job-discovery, only WebSearch/WebFetch + writing one JSON file,
   under a hard timeout (config "discovery.timeout_sec"). The skill rewrites the JSON after every verified vacancy,
   so partial results survive the timeout.
3. Vacancies from the JSON go through the normal filters (process_jobs) as source "discovery".
4. New ATS boards are stored in data/discovery/companies.json and shown in «Требуют внимания» for your decision.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import List, Tuple

from . import db
from .models import Job
from .config import claude_cmd
from .secrets import claude_env
from .sources import SOURCES

log = logging.getLogger("jobhunter")
DIR = db.ROOT / "data" / "discovery"
SUGGESTIONS = DIR / "companies.json"
BOARD_DOMAINS = {
    "justjoin": "justjoin.it", "nofluffjobs": "nofluffjobs.com", "solidjobs": "solid.jobs", "bulldogjob": "bulldogjob.pl",
    "djinni": "djinni.co", "remoteok": "remoteok.com", "remotive": "remotive.com", "weworkremotely": "weworkremotely.com",
    "globallogic": "globallogic.com", "intellias": "career.intellias.com", "dataart": "dataart.team",
    "indeed_mail": "indeed.com", "glassdoor_mail": "glassdoor.com",
}
# Some Claude Code builds have no WebFetch tool and read pages through the web-fetch subagent instead: allow both.
TOOLS = ["Skill", "WebSearch", "WebFetch", "Agent", "Read", "Write", "Grep", "Bash(date:*)"]


def _profile(cfg: dict) -> dict:
    """Candidate profile + search preferences for the skill. Falls back to values derived from the
    original single-user config keys when cfg has no "candidate" / "preferences" blocks."""
    cand, pref = cfg.get("candidate") or {}, cfg.get("preferences") or {}
    ad = cfg.get("application_defaults") or {}
    rate = cfg.get("desired_rate") or {}
    roles = cand.get("target_roles") or [t for t in cfg.get("title_must_match_any", [])]
    langs = cand.get("languages")
    if langs is None:
        langs = [{"language": k.capitalize(), "level": ad[k]} for k in ("english", "polish") if ad.get(k)]
    min_rate = pref.get("min_rate")
    if min_rate is None and rate.get("min_pln_hour_b2b") is not None and not pref:
        min_rate = rate["min_pln_hour_b2b"]
    work_mode = pref.get("work_mode") or ("remote" if cfg.get("remote_only") else "any")
    return {
        "role": cand.get("role") or (roles[0] if cand.get("target_roles") else "Senior Android Engineer"),
        "summary": cand.get("summary") or ("" if cand else
                   "Senior/Lead Android Engineer, 11+ years: Kotlin, Jetpack Compose, Kotlin Multiplatform, "
                   "Clean Architecture; fintech and e-commerce products."),
        "target_roles": roles,
        "search_terms": pref.get("search_terms") or (["android", "kotlin"] if not cand else roles),
        "years_experience": cand.get("years_experience", "" if cand else 11),
        "industries": cand.get("industries") or ([] if cand else ["fintech", "e-commerce"]),
        "country": cand.get("country") or ("" if cand else "Poland"),
        "city": cand.get("city") or ("" if cand else "Warsaw"),
        "languages": langs,
        "work_authorization": cand.get("work_authorization") or ad.get("work_authorization", ""),
        "work_mode": work_mode,
        "contract": pref.get("contract") or ad.get("contract", ""),
        "min_rate": min_rate,
        "currency": pref.get("currency") or ("PLN" if min_rate is not None else ""),
        "rate_period": pref.get("rate_period") or ("hour" if min_rate is not None else ""),
    }


def _context(cfg: dict, run_dir: Path, focus: str = "") -> Path:
    con = db.connect()
    urls = run_dir / "known_urls.txt"
    urls.write_text("\n".join(r[0] for r in con.execute("SELECT url FROM jobs") if r[0]), encoding="utf-8")
    d = cfg.get("discovery") or {}
    known = sorted({c["name"] for c in cfg.get("companies", [])} | {s["name"] for s in load_suggestions()})
    prof = _profile(cfg)
    budget = max(1, int(d.get("timeout_sec", 900)) // 60 - 3)
    now = datetime.now()
    ctx = {
        "today": date.today().isoformat(),
        "time_budget_min": budget,
        "started": now.strftime("%Y-%m-%d %H:%M"),
        "deadline": (now + timedelta(minutes=budget)).strftime("%Y-%m-%d %H:%M"),
        "max_searches": int(d.get("max_searches", 25)),
        "max_fetches": int(d.get("max_fetches", 60)),
        "max_vacancies": int(d.get("max_vacancies", 20)),
        "vacancies_dir": str(run_dir / "vacancies"),
        "known_companies": known,
        "known_domains": sorted(BOARD_DOMAINS[s] for s in cfg.get("sources", []) if s in BOARD_DOMAINS)
                         + (["pracuj.pl", "theprotocol.it"] if prof["country"].lower() in ("poland", "polska") else [])
                         + ["linkedin.com"],
        "known_urls_file": str(urls),
        "avoid_companies": cfg.get("avoid_companies", []),
        "focus": focus or d.get("focus", ""),
        **prof,
    }
    p = run_dir / "context.json"
    p.write_text(json.dumps(ctx, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def _run_skill(cfg: dict, focus: str = "") -> Tuple[dict, Path]:
    run_dir = DIR / datetime.now().strftime("%Y-%m-%d_%H%M")
    run_dir.mkdir(parents=True, exist_ok=True)
    ctx = _context(cfg, run_dir, focus)
    out = run_dir / "result.json"
    (run_dir / "vacancies").mkdir(exist_ok=True)
    d = cfg.get("discovery") or {}
    cmd = claude_cmd(cfg, "discovery", f"/job-discovery {out} {ctx}") + [
        "--permission-mode", "acceptEdits", "--max-turns", str(int(d.get("max_turns", 90))),
        "--allowedTools", *TOOLS, "--add-dir", str(run_dir)]
    log.info("Discovery: searching the web for up to %d min", int(d.get("timeout_sec", 900)) // 60)
    try:
        p = subprocess.run(cmd, cwd=db.ROOT, capture_output=True, text=True,
                           timeout=int(d.get("timeout_sec", 900)), env=claude_env())
        (run_dir / "claude_stdout.json").write_text(p.stdout or "", encoding="utf-8")
        (run_dir / "claude_stderr.txt").write_text(p.stderr or "", encoding="utf-8")
    except subprocess.TimeoutExpired:
        log.info("Discovery: time budget used up, taking partial results")
    return _collect(run_dir, out), run_dir


def _collect(run_dir: Path, out: Path) -> dict:
    """result.json (bookkeeping, maybe vacancies from an older skill version) + one file per vacancy in vacancies/.
    The per-vacancy files survive a timeout or the turn limit even when result.json was never written."""
    try:
        res = json.loads(out.read_text(encoding="utf-8"))
    except Exception:
        res = {}
    vac = list(res.get("vacancies") or [])
    seen = {v.get("url") for v in vac if isinstance(v, dict)}
    for f in sorted((run_dir / "vacancies").glob("*.json")):
        try:
            v = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if isinstance(v, dict) and v.get("url") not in seen:
            vac.append(v)
            seen.add(v.get("url"))
    if vac:
        res["vacancies"] = vac
    return res


def _to_job(v: dict) -> Job:
    url = (v.get("url") or "").strip()
    return Job(
        source="discovery",
        external_id=hashlib.sha1(url.encode()).hexdigest()[:16],
        title=(v.get("title") or "").strip(), company=(v.get("company") or "").strip(), url=url,
        workplace=(v.get("workplace") or "").strip().lower(), location=v.get("location") or "",
        seniority=(v.get("seniority") or "").lower(), salary=v.get("salary") or "",
        skills=[s for s in v.get("skills") or [] if isinstance(s, str)],
        description=(("Employer type: agency\n" if str(v.get("employer_type", "")).lower() == "agency" else "")
                     + (v.get("description") or ""))[:15000], apply_url=v.get("apply_url") or url,
        published_at=v.get("posted") or "", details_loaded=True,
    )


def load_suggestions() -> List[dict]:
    try:
        return json.loads(SUGGESTIONS.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_suggestions(cfg: dict, found: List[dict]) -> int:
    from .sources.ats import ADAPTERS
    have = load_suggestions()
    known = {c["name"].lower() for c in cfg.get("companies", [])} | {(c.get("ats"), c.get("slug")) for c in cfg.get("companies", [])}
    seen = {(s.get("ats"), str(s.get("slug", "")).lower()) for s in have}
    added = 0
    for c in found or []:
        ats, slug = c.get("ats"), str(c.get("slug") or "").strip()
        if ats not in ADAPTERS or not slug or not c.get("name"):
            continue
        if c["name"].lower() in known or (ats, slug) in known or (ats, slug.lower()) in seen:
            continue
        have.append({"name": c["name"], "ats": ats, "slug": slug, "region": c.get("region") or "",
                     "url": c.get("url") or "", "why": c.get("why") or "", "found": date.today().isoformat(),
                     "status": "new"})
        seen.add((ats, slug.lower()))
        added += 1
    SUGGESTIONS.parent.mkdir(parents=True, exist_ok=True)
    SUGGESTIONS.write_text(json.dumps(have, ensure_ascii=False, indent=2), encoding="utf-8")
    return added


def discover(cfg: dict, from_file: str = "", focus: str = "") -> dict:
    """Run the skill, ingest its vacancies, store company suggestions. Returns stats for the report."""
    from .pipeline import process_jobs
    stats = {"seen": 0, "new": 0, "matched": 0, "rejected": 0, "errors": 0, "error_details": [],
             "found": 0, "new_companies": 0, "searches": 0}
    d = cfg.get("discovery") or {}
    if not d.get("enabled", True):
        return stats
    if from_file:  # ingest a saved result (e.g. from a run that was stopped)
        run_dir = Path(from_file).expanduser().parent
        res = _collect(run_dir, Path(from_file).expanduser())
    else:
        res, run_dir = _run_skill(cfg, focus)
    if not res:
        stats["errors"] += 1
        stats["error_details"].append(f"поиск: скилл не вернул результат, см. {run_dir}")
        return stats
    max_age = (date.today() - timedelta(days=int(d.get("max_age_days", 30)))).isoformat()
    jobs = []
    for v in res.get("vacancies") or []:
        if not isinstance(v, dict) or not str(v.get("url", "")).startswith("http"):
            continue
        posted = str(v.get("posted") or "")
        if posted and posted[:10] < max_age:
            continue
        jobs.append(_to_job(v))
    stats["found"] = len(jobs)
    stats["searches"] = int(res.get("searches_used") or 0)
    process_jobs(db.connect(), cfg, "discovery", jobs, lambda j: j, stats)
    stats["new_companies"] = _save_suggestions(cfg, res.get("new_companies") or [])
    log.info("Discovery: %d vacancies found, %d matched, %d new companies", stats["found"], stats["matched"],
             stats["new_companies"])
    return stats


def companies_cmd(cfg_path: Path, action: str = "", num: int = 0) -> str:
    """./jh companies [add|ignore N]: review company boards suggested by discovery."""
    items = load_suggestions()
    if action in ("add", "ignore"):
        if not 1 <= num <= len(items):
            return f"Нет компании с номером {num}"
        c = items[num - 1]
        if action == "add":
            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            entry = {"name": c["name"], "ats": c["ats"], "slug": c["slug"], "group": "found by discovery"}
            if c.get("region"):
                entry["region"] = c["region"]
            cfg.setdefault("companies", []).append(entry)
            cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            c["status"] = "added"
        else:
            c["status"] = "ignored"
        SUGGESTIONS.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        return f"{c['name']}: {'добавлена в config.json, будет парситься со следующего запуска' if action == 'add' else 'больше не предлагается'}"
    lines = [f"[{i}] {c['status']:<8} {c['name']} ({c['ats']}: {c['slug']}) — {c.get('why', '')}" for i, c in enumerate(items, 1)]
    return "\n".join(lines) or "Пока нет предложенных компаний."
