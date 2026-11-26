"""Short summary of why vacancies were filtered out: reason -> count. No vacancy names.

Written to "<project_dir>/Причины отсеивания.txt" after every fetch / run / recheck (and by ./jh reasons).
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Tuple

from . import db

# (regex on the stored reason, human label). First match wins; order matters.
RULES: List[Tuple[str, str]] = [
    (r"^title: not android", "Название не про Android / mobile"),
    (r"^title contains '(ios|flutter|react native)'", "Другая мобильная платформа (iOS, Flutter, React Native)"),
    (r"^title contains '(qa|aqa|tester|test engineer)'", "Тестирование / QA"),
    (r"^title contains '(german|niemieck\w*|deutsch|french|dutch)'", "Нужен немецкий / другой язык (в названии)"),
    (r"^title contains '(junior|intern)'", "Junior / стажировка"),
    (r"^title contains", "Не та роль (дизайнер, менеджер, маркетинг и т.п.)"),
    (r"^seniority:", "Неподходящий уровень (junior, менеджер)"),
    (r"^work mode: hybrid", "Гибрид, не полностью remote"),
    (r"^work mode: office", "Офис, не remote"),
    (r"^work mode", "Формат работы не указан как remote"),
    (r"^location:", "Remote только для другой страны / региона"),
    (r"^requires language pl", "Требуется польский C1+"),
    (r"^requires language", "Требуется другой иностранный язык (немецкий и т.п.)"),
    (r"^salary:", "Ставка ниже желаемой (минус допуск)"),
    (r"^description doesn't mention", "В описании нет Android"),
    (r"^duplicate of", "Дубликат (та же вакансия в другом городе / на другом сайте)"),
    (r"^already \d+ vacancies from this company", "Лимит вакансий на одну компанию"),
    (r"^cv already made", "CV под эту компанию уже делали раньше"),
    (r"^already applied earlier", "Уже откликался на эту вакансию (по твоим таблицам)"),
    (r"^(excluded|avoided) company", "Компания во временном стоп-листе"),
    (r"^vacancy page not found", "Вакансия уже закрыта"),
]


def label(reason: str) -> str:
    r = (reason or "").lower()
    for rx, lab in RULES:
        if re.search(rx, r):
            return lab
    return "Другое"


def build(cfg: dict) -> str:
    con = db.connect()
    week_ago = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
    total, week = Counter(), Counter()
    for row in con.execute("SELECT reason, updated_at FROM jobs WHERE status='rejected'"):
        lab = label(row["reason"])
        total[lab] += 1
        if (row["updated_at"] or "") >= week_ago:
            week[lab] += 1
    seen = con.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
    passed = con.execute("SELECT COUNT(*) FROM jobs WHERE status NOT IN ('rejected','new')").fetchone()[0]
    rejected = sum(total.values())

    want = cfg.get("desired_rate") or {}
    lines = [
        "ПРИЧИНЫ ОТСЕИВАНИЯ ВАКАНСИЙ",
        f"Обновлено: {datetime.now():%Y-%m-%d %H:%M}",
        "",
        f"Всего вакансий просмотрено: {seen}",
        f"Отсеяно фильтрами:          {rejected}",
        f"Прошли фильтры:             {passed}",
        f"Желаемая ставка: {want.get('min_pln_hour_b2b', '?')}–{want.get('max_pln_hour_b2b', '?')} PLN/h B2B, "
        f"допуск {want.get('tolerance_pct', 0)}%",
        "",
        f"{'Причина':<62}{'Всего':>8}{'За 7 дней':>12}",
        "-" * 82,
    ]
    for lab, n in total.most_common():
        lines.append(f"{lab:<62}{n:>8}{week.get(lab, 0):>12}")
    lines += ["-" * 82,
              "«Название не про Android» — это в основном вакансии других специальностей с общих досок",
              "(solid.jobs, weworkremotely и карьерные сайты компаний отдают все вакансии сразу)."]
    return "\n".join(lines) + "\n"


def write(cfg: dict) -> Path:
    path = Path(cfg.get("project_dir", "~/Desktop/Job Hunter")).expanduser() / "Причины отсеивания.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build(cfg), encoding="utf-8")
    return path
