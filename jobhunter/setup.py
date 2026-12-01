"""`./jh setup` — first-run wizard: profile, CV import, search settings, notifications, schedule.

Writes config.json (personal, not in git) and data/profile/ (base_cv.json, the original CV).
Every step can be re-run on its own: ./jh setup --step profile|cv|search|secrets|schedule
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import List

from . import config
from .db import ROOT

PROFILE_DIR = ROOT / "data" / "profile"
IMPORT_PROMPT = ROOT / "scripts" / "import_cv_prompt.md"
IT_SOURCES = ["justjoin", "nofluffjobs", "solidjobs", "bulldogjob", "djinni", "remoteok", "remotive", "weworkremotely"]
STEPS = ["profile", "cv", "search", "secrets", "schedule"]


# ---------- small input helpers ----------

def ask(q: str, default: str = "") -> str:
    hint = f" [{default}]" if default else ""
    try:
        v = input(f"{q}{hint}: ").strip()
    except EOFError:
        v = ""
    return v or default


def ask_list(q: str, default: List[str] = None) -> List[str]:
    v = ask(q + " (через запятую)", ", ".join(default or []))
    return [x.strip() for x in v.split(",") if x.strip()]


def ask_choice(q: str, options: List[str], default: str) -> str:
    while True:
        v = ask(f"{q} ({' / '.join(options)})", default).lower()
        if v in options:
            return v
        print("  выбери один из вариантов")


def yes(q: str, default: bool = True) -> bool:
    v = ask(f"{q} (да/нет)", "да" if default else "нет").lower()
    return v.startswith(("д", "y"))


def ask_num(q: str, default: float = 0) -> float:
    while True:
        v = ask(q, str(int(default)) if default else "")
        if not v:
            return 0
        try:
            return float(v.replace(" ", "").replace(",", "."))
        except ValueError:
            print("  нужно число")


def title(s: str) -> None:
    print(f"\n── {s} " + "─" * max(3, 60 - len(s)))


# ---------- steps ----------

def check_tools(cfg: dict) -> bool:
    title("Проверка инструментов")
    ok = True
    cb = config.claude_bin(cfg)
    if Path(cb).exists() or shutil.which("claude"):
        print(f"✓ Claude Code: {cb}")
    else:
        ok = False
        print("✗ Claude Code не найден. Установи: https://claude.com/claude-code  (нужна подписка), затем запусти setup снова.")
    office = shutil.which("soffice") or Path("/Applications/LibreOffice.app").exists()
    pages = Path("/Applications/Pages.app").exists()
    if office:
        print("✓ LibreOffice (для PDF)")
    elif pages:
        print("✓ Pages (для PDF). Надёжнее LibreOffice:  brew install --cask libreoffice")
    else:
        print("✗ Нет LibreOffice и Pages — PDF не соберутся. Установи:  brew install --cask libreoffice")
    return ok


def step_profile(cfg: dict) -> None:
    title("1. О тебе")
    c = dict(cfg.get("candidate") or {})
    c["name"] = ask("Имя и фамилия латиницей (как в CV)", c.get("name", ""))
    c["email"] = ask("E-mail для откликов", c.get("email", ""))
    c["phone"] = ask("Телефон с кодом страны", c.get("phone", ""))
    c["linkedin"] = ask("Ссылка на LinkedIn (можно пусто)", c.get("linkedin", ""))
    c["city"] = ask("Город проживания", c.get("city", ""))
    c["country"] = ask("Страна проживания (по-английски, напр. Germany)", c.get("country", ""))
    c["nationality"] = ask("Гражданство", c.get("nationality", ""))
    c["work_authorization"] = ask("Право на работу (напр. 'EU citizen' / 'work permit in Germany')", c.get("work_authorization", ""))
    langs = ask_list("Языки с уровнем, напр. English B2, German C1",
                     [f"{x['language']} {x['level']}" for x in c.get("languages", [])])
    c["languages"] = [{"language": " ".join(x.split()[:-1]) or x, "level": x.split()[-1] if len(x.split()) > 1 else ""}
                      for x in langs]
    c["cv_language"] = ask("На каком языке делать CV и письма (en, de, pl…)", c.get("cv_language", "en"))
    c["ui_language"] = c.get("ui_language", "ru")
    cfg["candidate"] = c
    cfg.setdefault("cv_skill", "cv-tailor")


def _import_cv(src: Path, country: str = "") -> dict:
    """Runs scripts/import_cv_prompt.md through claude -p: writes data/profile/base_cv.json and suggestions.json."""
    from .secrets import claude_env
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    dst = PROFILE_DIR / f"source_cv{src.suffix.lower()}"
    shutil.copy2(src, dst)
    base, sugg = PROFILE_DIR / "base_cv.json", PROFILE_DIR / "suggestions.json"
    prompt = IMPORT_PROMPT.read_text(encoding="utf-8")
    prompt += f"\n\nCV_FILE: {dst}\nBASE_CV_OUT: {base}\nPROFILE_OUT: {sugg}\n" + (f"COUNTRY: {country}\n" if country else "")
    print("Читаю CV через Claude (1–3 минуты)…")
    p = subprocess.run([config.claude_bin(), "-p", prompt, "--output-format", "text", "--permission-mode", "acceptEdits",
                        "--allowedTools", "Read", "Write", "Bash(python3:*)", "Bash(unzip:*)", "Bash(textutil:*)", "Bash(pdftotext:*)",
                        "--add-dir", str(PROFILE_DIR)],
                       cwd=PROFILE_DIR, capture_output=True, text=True, timeout=900, env=claude_env())
    if not base.exists():
        print("Не получилось прочитать CV:", (p.stderr or p.stdout or "")[-400:])
        return {}
    return _suggestions()


def _suggestions() -> dict:
    """search_profile from the CV import, flattened for the wizard's defaults."""
    try:
        s = json.loads((PROFILE_DIR / "suggestions.json").read_text(encoding="utf-8"))
    except Exception:
        return {}
    terms = s.get("search_terms")
    if isinstance(terms, dict):
        terms = list(dict.fromkeys((terms.get("en") or []) + (terms.get("local") or [])))
    s["search_terms"] = terms or []
    s.setdefault("title_exclude", s.get("exclude_title_keywords") or ["intern", "internship"])
    return s


def step_cv(cfg: dict) -> dict:
    title("2. Твоё CV")
    print("Нужен твой актуальный CV-файл (.docx, .pdf, .txt или .md). Из него Claude соберёт базу для подгонки под вакансии.")
    print("Ничего не выдумывается: в CV под вакансию попадёт только то, что есть в этом файле.")
    while True:
        path = Path(ask("Путь к файлу CV (можно перетащить файл в окно терминала)").strip("'\" ")).expanduser()
        if path.is_file():
            break
        print("  файл не найден")
    sugg = _import_cv(path, (cfg.get("candidate") or {}).get("country", ""))
    if (PROFILE_DIR / "base_cv.json").exists():
        b = json.loads((PROFILE_DIR / "base_cv.json").read_text(encoding="utf-8"))
        print(f"✓ CV прочитано: {b.get('name', '')} — {b.get('headline') or b.get('file_title', '')}, мест работы: {len(b.get('experience', []))}")
        print(f"  проверить и поправить можно в {PROFILE_DIR / 'base_cv.json'}")
    if sugg.get("notes"):
        print(f"  ⚠ проверь: {sugg['notes']}")
    if sugg:
        cfg["_suggestions"] = sugg
    return sugg


def step_search(cfg: dict) -> None:
    title("3. Что ищем")
    s = cfg.get("_suggestions") or _suggestions()
    c, p = cfg.setdefault("candidate", {}), dict(cfg.get("preferences") or {})
    c["target_roles"] = ask_list("Должности, на которые подаёмся", c.get("target_roles") or s.get("target_roles", []))
    c["industries"] = ask_list("Отрасли (можно пусто)", c.get("industries") or s.get("industries", []))
    c["years_experience"] = ask("Лет опыта", str(c.get("years_experience") or s.get("years_experience", "")))
    c["summary"] = c.get("summary") or s.get("summary", "")
    p["search_terms"] = ask_list("Слова для поиска вакансий (на английском и местном языке)",
                                 p.get("search_terms") or s.get("search_terms", []))
    cfg["title_must_match_any"] = ask_list("Слова, одно из которых должно быть в названии вакансии",
                                           cfg.get("title_must_match_any") or s.get("title_keywords", []))
    cfg["title_exclude_any"] = ask_list("Слова, с которыми вакансия НЕ подходит (напр. intern, junior)",
                                        cfg.get("title_exclude_any") or s.get("title_exclude", ["intern", "internship"]))
    p["work_mode"] = ask_choice("Формат работы", ["remote", "hybrid", "onsite", "any"], p.get("work_mode", "any"))
    cfg["remote_only"] = p["work_mode"] == "remote"
    if p["work_mode"] == "remote":
        cfg["location_ok_any"] = ask_list("Remote-вакансии для каких регионов подходят",
                                          cfg.get("location_ok_any") or ["worldwide", "anywhere", "europe", "eu", "emea",
                                                                         c.get("country", "").lower()])
    p["contract"] = ask("Тип договора (напр. 'employment', 'B2B only', 'freelance', 'any')", p.get("contract", "any"))
    p["currency"] = ask("Валюта зарплаты (EUR, PLN, USD, GBP…)", p.get("currency", "EUR")).upper()
    p["rate_period"] = ask_choice("Период ставки", ["hour", "month", "year"], p.get("rate_period", "month"))
    p["min_rate"] = ask_num(f"Минимальная ставка в {p['currency']} за {p['rate_period']} (0 — не фильтровать)", p.get("min_rate", 0))
    p["expected_rate"] = ask("Желаемая ставка текстом для форм (напр. '5 000 EUR gross/month')", p.get("expected_rate", ""))
    p["availability"] = ask("Когда можешь выйти (напр. ASAP, 1 month notice)", p.get("availability", "ASAP"))
    cfg["preferences"] = p
    if "b2b" in p["contract"].lower() and p["currency"] == "PLN":
        cfg.setdefault("salary", {})["uop_to_b2b"] = 1.25
    cfg["avoid_companies"] = ask_list("Компании, куда не подаём (можно пусто)", cfg.get("avoid_companies", []))
    if yes("Ты в IT и ищешь работу в Польше/Европе? Тогда подключу IT-доски (justjoin, nofluffjobs, djinni…)",
           bool(cfg.get("sources"))):
        cfg["sources"] = cfg.get("sources") or IT_SOURCES
    else:
        cfg["sources"] = []
        print("  Вакансии будут приходить из еженедельного поиска по интернету и карьерных сайтов компаний,")
        print("  которые он найдёт (добавляются командой ./jh companies add N).")
    cfg["project_dir"] = ask("Папка для CV, таблицы и отчётов", cfg.get("project_dir", "~/Job Hunter"))
    cfg["cv_output_dir"] = str(Path(cfg["project_dir"]) / "CVs")
    cfg["excel_file"] = str(Path(cfg["project_dir"]) / "Job Hunter - Applications.xlsx")
    Path(cfg["cv_output_dir"]).expanduser().mkdir(parents=True, exist_ok=True)


def step_secrets(cfg: dict) -> None:
    from . import secrets, telegram
    title("4. Доступы (вводятся скрыто, хранятся только на этом Mac)")
    if yes("Подключить долгоживущий токен Claude для фоновых запусков по расписанию? (рекомендуется)"):
        secrets.setup_claude_token()
    if yes("Подключить Telegram-бота для отчётов?"):
        telegram.setup()
    if yes("Подключить проверку почты (Gmail, пароль приложения) для ответов работодателей?"):
        secrets.setup_mail()


def step_schedule(cfg: dict) -> None:
    title("5. Расписание")
    days = {"пн": 1, "вт": 2, "ср": 3, "чт": 4, "пт": 5, "сб": 6, "вс": 7}
    sch = cfg.get("schedule") or {}
    inv = {v: k for k, v in days.items()}
    for key, label, d, h in (("run", "сбор вакансий и CV", 1, 14), ("discover", "поиск новых вакансий в интернете", 2, 14)):
        cur = sch.get(key) or {}
        day = ask_choice(f"День для «{label}»", list(days), inv.get(cur.get("weekday", d), "пн"))
        hour = int(ask_num("Час (0–23)", cur.get("hour", h)) or h)
        sch[key] = {"weekday": days[day], "hour": hour}
    cfg["schedule"] = sch
    config.save({k: v for k, v in cfg.items() if not k.startswith("_suggestions")})
    if yes("Установить расписание сейчас?"):
        subprocess.run([str(ROOT / "scripts" / "install_schedule.sh")], check=False)


def run(step: str = "") -> int:
    cfg = json.loads(config.CONFIG.read_text(encoding="utf-8")) if config.CONFIG.exists() else {}
    print("Job Hunter — настройка. Enter оставляет значение в [скобках].")
    if not check_tools(cfg):
        return 1
    steps = [step] if step else STEPS
    for st in steps:
        if st not in STEPS:
            print(f"Неизвестный шаг: {st}. Есть: {', '.join(STEPS)}")
            return 1
        {"profile": step_profile, "cv": step_cv, "search": step_search,
         "secrets": step_secrets, "schedule": step_schedule}[st](cfg)
        config.save({k: v for k, v in cfg.items() if k != "_suggestions"})
    title("Готово")
    print(f"Настройки: {config.CONFIG}\nПрофиль и CV: {PROFILE_DIR}")
    print("Первый запуск вручную:  ./jh discover  (поиск в интернете), потом  ./jh tailor  (CV под найденное).")
    print("Обычная работа идёт по расписанию; отчёты — в Telegram и в папке проекта.")
    return 0
