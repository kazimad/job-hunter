"""Vacancies that need a human look, written to "<project_dir>/Требуют внимания.txt".

Rebuilt after every fetch / run / tailor / recheck (and by ./jh attention). Applied / skipped vacancies are never listed.
Sections:
  1. Высокая ставка — the top of the range reaches the desired maximum: apply first
  2. Не удалось сделать CV — cv-creator failed: retry or tailor by hand
  3. Чуть ниже желаемой ставки — rejected by the rate filter by less than NEAR_PCT: worth negotiating
  4. Формат работы не указан — CV made / will be made with a remote proposal, but ask the recruiter
  5. Remote только из Украины — may require living in Ukraine
  6. Отклик требует аккаунта или письма — djinni account, or an e-mail application
  7. Компания, куда ты уже откликался — a new role at a company with an earlier application
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List

from . import db, excel

NEAR_PCT = 10      # "almost passes" window below the minimum rate
RECENT_DAYS = 14   # rejected vacancies older than this are not shown


def _rate_top(job) -> float:
    m = re.findall(r"(\d+)\s*PLN/h", job.rate_pln_h or "")
    return float(m[-1]) if m else 0.0


def collect(cfg: dict) -> Dict[str, List[str]]:
    con = db.connect()
    want = cfg.get("desired_rate") or {}
    rmin = float(want.get("min_pln_hour_b2b", 0) or 0)
    rmax = float(want.get("max_pln_hour_b2b", 0) or 0)
    recent = (datetime.now() - timedelta(days=RECENT_DAYS)).isoformat(timespec="seconds")
    legacy = excel.legacy_companies(cfg)
    sec: Dict[str, List[str]] = {k: [] for k in (
        "🔥 Высокая ставка — откликнуться в первую очередь",
        "⚠️ Не удалось сделать CV — повтори в ./jh review (вкладка «Ошибки») или сделай вручную",
        "💬 Чуть ниже желаемой ставки — можно торговаться",
        "❓ Формат работы не указан — уточни у рекрутера remote",
        "🇺🇦 Remote только из Украины — проверь, подходит ли",
        "🔑 Отклик через аккаунт djinni или по e-mail — нужно действие руками",
        "↩️ Компания, куда ты уже откликался — новая роль, реши сам",
    )}
    keys = list(sec)

    def line(row, job, note: str = "") -> str:
        bits = [f"{job.company} — {job.title}"]
        if job.rate_pln_h:
            bits.append(job.rate_pln_h)
        if note:
            bits.append(note)
        return " | ".join(bits) + f"\n      {job.url}"

    for row in con.execute("SELECT * FROM jobs WHERE status IN ('matched','cv_ready','cv_error','cv_skipped')"):
        job = db.job_from_row(row)
        st = row["status"]
        if st in ("cv_error", "cv_skipped"):
            sec[keys[1]].append(line(row, job, (row["reason"] or "")[:120]))
            continue
        if rmax and _rate_top(job) >= rmax:
            sec[keys[0]].append(line(row, job, "CV готово" if st == "cv_ready" else "CV в очереди"))
        if not job.workplace:
            sec[keys[3]].append(line(row, job))
        loc = (job.location or "").lower()
        if "ukraine" in loc and not re.search(r"poland|europe|emea|worldwide|anywhere|\beu\b", loc):
            sec[keys[4]].append(line(row, job, job.location))
        if job.source == "djinni":
            sec[keys[5]].append(line(row, job, "нужен аккаунт djinni"))
        elif job.apply_email:
            sec[keys[5]].append(line(row, job, f"отклик на {job.apply_email}"))
        prev = legacy.get(job.company.strip().lower())
        if prev:
            sec[keys[6]].append(line(row, job, prev))

    for row in con.execute("SELECT * FROM jobs WHERE status='rejected' AND updated_at >= ?", (recent,)):
        reason = row["reason"] or ""
        m = re.match(r"salary: up to (\d+) PLN/h", reason)
        if m and rmin and float(m.group(1)) >= rmin * (1 - NEAR_PCT / 100):
            job = db.job_from_row(row)
            sec[keys[2]].append(line(row, job, f"верх вилки {m.group(1)} PLN/h"))
        elif reason.startswith("CV already made earlier"):
            job = db.job_from_row(row)
            sec[keys[6]].append(line(row, job, reason.replace("CV already made earlier: ", "CV уже есть: ")))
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
    path = Path(cfg.get("project_dir", "~/Desktop/Job Hunter")).expanduser() / "Требуют внимания.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return total
