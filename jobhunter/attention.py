"""Vacancies that need a human look, written to "<project_dir>/Требуют внимания.txt".

Rebuilt after every fetch / run / tailor / recheck (and by ./jh attention). Applied / skipped vacancies are never listed.
Sections:
  1. Ставка подтверждена — the top of the range reaches the desired minimum: apply first
  2. Не удалось сделать CV — cv-creator failed: retry or tailor by hand
  3. Чуть ниже желаемой ставки — passed thanks to the tolerance (top below the desired rate): negotiate
  4. Формат работы не указан — CV made / will be made with a remote proposal, but ask the recruiter
  5. Remote только из Украины — may require living in Ukraine
  6. Отклик требует аккаунта или письма — djinni account, or an e-mail application
  7. Компания, куда ты уже откликался — a new role at a company with an earlier application
  8. Новые компании — career boards found by the job-discovery skill, waiting for your yes/no
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

from . import db, excel, salary

RECENT_DAYS = 14   # rejected vacancies older than this are not shown


def _rate_top(job) -> float:
    return salary.top_rate(job)


def collect(cfg: dict) -> Dict[str, List[str]]:
    con = db.connect()
    rmin = salary.min_rate(cfg)
    rmin_txt = salary.fmt_user(rmin, cfg) if rmin else ""
    country = ((cfg.get("candidate") or {}).get("country") or "Poland").lower()
    recent = (datetime.now() - timedelta(days=RECENT_DAYS)).isoformat(timespec="seconds")
    legacy = excel.legacy_companies(cfg)
    sec: Dict[str, List[str]] = {k: [] for k in (
        f"🔥 Ставка от {rmin_txt} подтверждена — откликнуться в первую очередь",
        "⚠️ Не удалось сделать CV — повтори в ./jh review (вкладка «Ошибки») или сделай вручную",
        f"💬 Чуть ниже желаемой ставки — CV делаем, на собеседовании торгуйся до {rmin_txt}",
        "❓ Формат работы не указан — уточни у рекрутера remote",
        "🇺🇦 Remote только из Украины — проверь, подходит ли",
        "🔑 Отклик через аккаунт djinni или по e-mail — нужно действие руками",
        "↩️ Компания, куда ты уже откликался — новая роль, реши сам",
        "📉 CV ниже цели по ATS — не хватает честных совпадений, реши, отправлять ли",
        "🆕 Новые компании, найденные поиском — добавить в список? (./jh companies add <№> / ignore <№>)",
    )}
    keys = list(sec)

    def line(row, job, note: str = "") -> str:
        bits = [f"{job.company} — {job.title}"]
        if job.rate_pln_h:
            bits.append(salary.display(job.rate_pln_h, cfg))
        if note:
            bits.append(note)
        return " | ".join(bits) + f"\n      {job.url}"

    for row in con.execute("SELECT * FROM jobs WHERE status IN ('matched','cv_ready','cv_error','cv_skipped')"):
        job = db.job_from_row(row)
        st = row["status"]
        if st in ("cv_error", "cv_skipped"):
            sec[keys[1]].append(line(row, job, (row["reason"] or "")[:120]))
            continue
        state = "CV готово" if st == "cv_ready" else "CV в очереди"
        top = _rate_top(job)
        if rmin and top >= rmin:
            sec[keys[0]].append(line(row, job, state))
        elif rmin and top:
            sec[keys[2]].append(line(row, job, state))
        if not job.workplace:
            sec[keys[3]].append(line(row, job))
        loc = (job.location or "").lower()
        if country == "poland" and "ukraine" in loc and not re.search(r"poland|europe|emea|worldwide|anywhere|\beu\b", loc):
            sec[keys[4]].append(line(row, job, job.location))
        info = json.loads(row["cv_info"] or "{}")
        if st == "cv_ready" and info.get("below_target"):
            miss = ", ".join(info.get("missing") or [])[:150]
            sec[keys[7]].append(line(row, job, f"ATS {info.get('coverage')}%" + (f"; нет: {miss}" if miss else "")))
        if job.source == "djinni":
            sec[keys[5]].append(line(row, job, "нужен аккаунт djinni"))
        elif job.apply_email:
            sec[keys[5]].append(line(row, job, f"отклик на {job.apply_email}"))
        prev = legacy.get(job.company.strip().lower())
        if prev:
            sec[keys[6]].append(line(row, job, prev))

    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()

    # the same vacancy may be stored twice (another source, legacy sheet import): already applied → nothing to decide
    applied_urls, applied_roles = set(), set()
    for r in con.execute("SELECT url, company, title FROM jobs WHERE status='applied'"):
        if r["url"]:
            applied_urls.add(r["url"].rstrip("/").removesuffix("/apply"))
        applied_roles.add((norm(r["company"]), norm(r["title"])))

    for row in con.execute("SELECT * FROM jobs WHERE status='rejected' AND updated_at >= ?", (recent,)):
        reason = row["reason"] or ""
        if reason.startswith("CV already made earlier"):
            job = db.job_from_row(row)
            if ((job.url or "").rstrip("/").removesuffix("/apply") in applied_urls
                    or (norm(job.company), norm(job.title)) in applied_roles):
                continue
            sec[keys[6]].append(line(row, job, reason.replace("CV already made earlier: ", "CV уже есть: ")))
    from .discovery import load_suggestions
    for i, c in enumerate(load_suggestions(), 1):
        if c.get("status") == "new":
            sec[keys[8]].append(f"[{i}] {c['name']} ({c['ats']}: {c['slug']}) — {c.get('why', '')}\n      {c.get('url', '')}")
    return sec


def write(cfg: dict) -> int:
    sec = collect(cfg)
    total = sum(len(v) for v in sec.values())
    out = ["ВАКАНСИИ, КОТОРЫЕ ТРЕБУЮТ ТВОЕГО ВНИМАНИЯ",
           f"Обновлено: {datetime.now():%Y-%m-%d %H:%M}   ·   всего пунктов: {total}",
           "Отправленные и пропущенные вакансии сюда не попадают. Очередь откликов: ./jh review", ""]
    for title, items in sec.items():
        if not items:
            continue
        out.append(f"{title} ({len(items)})")
        out += [f"  • {x}" for x in items]
        out.append("")
    if total == 0:
        out.append("Сейчас ничего не требует внимания.")
    path = Path(cfg.get("project_dir", "~/Job Hunter")).expanduser() / "Требуют внимания.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return total
