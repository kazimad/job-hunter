from __future__ import annotations

import argparse
import json
import logging
import sys
import traceback
from pathlib import Path

import html

from . import attention, config, db, excel, reasons, replies, secrets, telegram
from .discovery import companies_cmd, discover
from .pipeline import fetch, notify, rebuild_low_coverage, recheck, tailor_matched
from .review import serve

LOGS = {"run": "weekly", "discover": "discovery", "mail": "mail"}  # launchd log file per scheduled command
log = logging.getLogger("jobhunter")


def load_cfg() -> dict:
    return config.load()


def _names(items, n: int = 4) -> str:
    items = list(dict.fromkeys(items))
    s = ", ".join(items[:n])
    return s + (f" +{len(items) - n}" if len(items) > n else "")


def report(f: dict = None, t: dict = None, excel_err: str = None, d: dict = None) -> tuple:
    """-> (subtitle, text) for the notification; also logged."""
    parts, lines = [], []
    if f is not None:
        parts.append(f"новых {f['new']}, подходят {f['matched']}")
        if f["errors"]:
            lines.append(f"Ошибок парсинга: {f['errors']}")
    if d is not None and (d.get("found") or d.get("errors")):
        parts.append(f"поиском найдено {d['found']}, подходят {d['matched']}")
        if d.get("new_companies"):
            lines.append(f"Новых компаний: {d['new_companies']}")
    if t is not None:
        parts.append(f"CV готово {t['cv_ready']}")
        if t["done"]:
            lines.append("CV: " + _names(d["company"] for d in t["done"]))
        if t["cv_error"]:
            lines.append(f"Ошибок генерации: {t['cv_error']}")
        if t.get("limit"):
            lines.append("Упёрлись в лимит Claude — остальные CV в следующий запуск")
        if t["left"]:
            lines.append(f"Ещё ждут CV: {t['left']}")
    pending = len(db.by_status(db.connect(), "cv_ready"))
    if pending:
        lines.append(f"В очереди на отклик: {pending} → ./jh review")
    att = sum(len(v) for v in attention.collect(load_cfg()).values())
    if att:
        lines.append(f"Требуют внимания: {att}")
    if excel_err:
        lines.append(excel_err)
    subtitle = ", ".join(parts).capitalize()
    text = ". ".join(lines) or "Ничего нового."
    log.info("REPORT: %s | %s", subtitle, text)
    return subtitle, text


def telegram_report(title: str, f: dict = None, t: dict = None, excel_err: str = None, d: dict = None) -> str:
    e = html.escape
    out = [f"<b>{e(title)}</b>"]
    if f is not None:
        out.append(f"🔎 Просмотрено: {f['seen']}, новых: {f['new']}, подходят: <b>{f['matched']}</b>, отсеяно: {f['rejected']}")
        if f.get("needs_details"):
            out.append(f"🌐 pracuj.pl / Indeed / Glassdoor: {f['needs_details']} вакансий ждут открытия в браузере (скажи Claude «обработай pracuj»)")
        if f["errors"]:
            out.append(f"⚠️ Ошибок парсинга: {f['errors']}")
            out += [f"   – {e(x)}" for x in f.get("error_details", [])]
    if d is not None:
        out.append(f"🔭 Поиск в интернете: найдено {d.get('found', 0)}, подходят <b>{d.get('matched', 0)}</b>, "
                   f"новых компаний {d.get('new_companies', 0)} (поисков: {d.get('searches', 0)})")
        out += [f"   – {e(x)}" for x in d.get("error_details", [])]
    if t is not None:
        out.append(f"📄 CV готово: <b>{t['cv_ready']}</b>" + (f", ошибок: {t['cv_error']}" if t["cv_error"] else "")
                   + (f", пропущено скиллом: {t['cv_skipped']}" if t["cv_skipped"] else ""))
        for d in t["done"]:
            cov = f" · ATS {d['coverage']}%" if d.get("coverage") else ""
            out.append(f"• <a href=\"{e(d['url'])}\">{e(d['company'])} — {e(d['title'])}</a>{cov}")
        if t.get("failed"):
            out.append("⚠️ Не удалось сделать CV:")
            for d in t["failed"]:
                out.append(f"   – <a href=\"{e(d['url'])}\">{e(d['company'])} — {e(d['title'])}</a>: {e(d['reason'] or 'без деталей')}")
            out.append("   Повторить: вкладка «Ошибки» в ./jh review")
        if t.get("limit"):
            out.append(f"⛽ Упёрлись в лимит подписки Claude: {e(t['limit'])}. Остальные вакансии ждут следующего запуска.")
        if t["left"]:
            out.append(f"⏳ Ещё ждут CV: {t['left']} (сделаются в следующий запуск или ./jh tailor)")
    pending = len(db.by_status(db.connect(), "cv_ready"))
    out.append(f"📬 В очереди на отклик: <b>{pending}</b> → /queue или <code>./jh review</code>" if pending else "📭 Очередь на отклик пуста")
    sec = attention.collect(load_cfg())
    att = sum(len(v) for v in sec.values())
    if att:
        out.append(f"👀 Требуют внимания: <b>{att}</b> (файл «Требуют внимания.txt»)")
        out += [f"   – {e(k.split(' — ')[0])}: {len(v)}" for k, v in sec.items() if v]
    if excel_err:
        out.append("⚠️ " + e(excel_err))
    if (f and f["errors"]) or (t and t["cv_error"]) or (d and d.get("errors")) or excel_err:
        out[0] = "⚠️ " + out[0] + " (с ошибками)"
    return "\n".join(out)


def telegram_level() -> str:
    """config.json → "telegram": {"level": "important" | "all"}. important (default): only news that needs you."""
    try:
        return ((load_cfg().get("telegram") or {}).get("level") or "important").lower()
    except Exception:
        return "important"


def important_report(title: str, f: dict = None, t: dict = None, excel_err: str = None, d: dict = None) -> str:
    """Short report with only what needs the user: new CVs in the queue, things to do by hand, errors.
    Empty string when there is nothing worth a message."""
    e = html.escape
    out = []
    if t is not None and t["done"]:
        out.append(f"📄 Новые CV: <b>{len(t['done'])}</b> → /queue")
        out += [f"• <a href=\"{e(x['url'])}\">{e(x['company'])} — {e(x['title'])}</a>" for x in t["done"][:8]]
        if len(t["done"]) > 8:
            out.append(f"• и ещё {len(t['done']) - 8}")
    # with "browser_offers_auto" a scheduled Claude session opens them: nothing for the user to do
    if f is not None and f.get("needs_details") and not load_cfg().get("browser_offers_auto"):
        out.append(f"🌐 pracuj.pl / Indeed / Glassdoor: {f['needs_details']} вакансий ждут браузер (скажи Claude «обработай pracuj»)")
    if d is not None and d.get("new_companies"):
        out.append(f"🏢 Поиск предложил новых компаний: {d['new_companies']} → /companies")
    errs = []
    if f is not None:
        errs += f.get("error_details", [])
    if d is not None:
        errs += d.get("error_details", [])
    if t is not None:
        errs += [f"CV {x['company']} — {x['title']}: {x['reason'] or 'без деталей'}" for x in t.get("failed", [])]
        if t.get("limit"):
            errs.append(f"упёрлись в лимит подписки Claude ({t['limit']}), остальные CV в следующий запуск")
    if excel_err:
        errs.append(excel_err)
    if errs:
        out.append("⚠️ Нужно посмотреть:")
        out += [f"   – {e(x)}" for x in errs[:8]]
    if not out:
        return ""
    return "\n".join([f"<b>{e(title)}</b>"] + out)


def refresh_docs(cfg: dict) -> int:
    """Rewrite the two Desktop documents; returns the number of items needing attention."""
    reasons.write(cfg)
    return attention.write(cfg)


def announce(title: str, f: dict = None, t: dict = None, excel_err: str = None, d: dict = None) -> None:
    subtitle, text = report(f=f, t=t, excel_err=excel_err, d=d)
    notify(title, text, subtitle)
    msg = telegram_report(title, f, t, excel_err, d) if telegram_level() == "all" else important_report(title, f, t, excel_err, d)
    if not msg:
        log.info("Telegram: nothing important, no message")
        return
    err = telegram.send(msg)
    if err:
        log.warning(err)


def mail_cmd(cfg: dict, daily: bool) -> int:
    e = html.escape
    today = str(__import__("datetime").date.today())
    try:
        st = replies.check(cfg, daily=daily)
    except Exception as ex:
        s = replies.state()
        s["fail_count"] = int(s.get("fail_count", 0)) + 1
        replies.save_state(s)
        # hourly attempts: stay quiet on a one-off network hiccup, alert after 3 failed hours, at most once a day
        if daily and (s["fail_count"] < 3 or s.get("last_error_day") == today):
            log.warning("mail check failed (attempt %d), will retry next hour: %s", s["fail_count"], ex)
            return 3
        s["last_error_day"] = today
        replies.save_state(s)
        raise
    s = replies.state()
    if s.get("fail_count"):
        s["fail_count"] = 0
        replies.save_state(s)
    if st["skipped_today"]:
        return 0
    excel_err = excel.sync(cfg)
    refresh_docs(cfg)
    log.info("MAIL: %d new emails, %d about applications, %d positive, %d rejections, %d archived",
             st["emails"], st["relevant"], len(st["positive"]), st["negative"], st.get("archived", 0))
    for p in st["positive"]:
        icon = "🎉🎉 <b>ОФФЕР</b>" if p["category"] == "offer" else "✅ <b>Есть продолжение</b>"
        msg = [f"{icon}: {e(p['company'])}" + (f" — {e(p['title'])}" if p["title"] else ""),
               f"{e(replies.CATEGORY_RU.get(p['category'], p['category']))}: {e(p['summary'])}"]
        if p["next_step"]:
            msg.append(f"👉 {e(p['next_step'])}")
        msg.append(f"<i>{e(p['from'])} · {e(p['subject'])} · {e(p['date'][:16])}</i>")
        telegram.send("\n".join(msg))
        notify("Job Hunter — ответ работодателя", f"{p['company']}: {p['summary']}"[:200],
               "ОФФЕР" if p["category"] == "offer" else "Есть продолжение")
    if (st["positive"] or st["negative"]) and telegram_level() == "all":
        summary = f"📧 Почта: ответов по вакансиям {st['relevant']} — позитивных {len(st['positive'])}, отказов {st['negative']}. Результаты внесены в Excel." + (f" В архив: {st.get('archived', 0)}." if st.get("archived") else "")
        if excel_err:
            summary += f"\n⚠️ {e(excel_err)}"
        telegram.send(summary)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="jh", description="Job Hunter: find vacancies, tailor CVs, review & apply")
    sub = ap.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("setup", help="First-run setup: your profile, CV, job search, notifications, schedule")
    st.add_argument("--step", default="", help="Re-run one step: profile | cv | search | secrets | schedule")
    sub.add_parser("fetch", help="Parse sites and filter new vacancies")
    t = sub.add_parser("tailor", help="Generate CVs for matched vacancies via cv-creator")
    t.add_argument("--limit", type=int, default=0)
    t.add_argument("--key", default="", help="Only this job key (source:slug)")
    r = sub.add_parser("run", help="fetch + tailor + Excel + notification (weekly schedule)")
    r.add_argument("--limit", type=int, default=0)
    sub.add_parser("review", help="Open the local approval queue in the browser")
    sub.add_parser("excel", help="Sync the Excel tracker now")
    ds = sub.add_parser("discover", help="Search the open web for new vacancies (job-discovery skill; weekly schedule)")
    ds.add_argument("--from", dest="from_file", default="", help="Ingest a saved data/discovery/<run>/result.json instead of searching")
    ds.add_argument("--focus", default="", help="Search focus for this run, e.g. 'us-contractors' (see the job-discovery skill)")
    cp = sub.add_parser("companies", help="Company boards suggested by discovery: list | add N | ignore N")
    cp.add_argument("action", nargs="?", default="", choices=["", "add", "ignore"])
    cp.add_argument("num", nargs="?", type=int, default=0)
    ml = sub.add_parser("mail", help="Check the mailbox for employer replies (daily schedule)")
    ml.add_argument("--daily", action="store_true", help="Do nothing if a check already succeeded today")
    sub.add_parser("mail-setup", help="Save IMAP login for the mailbox check (hidden input)")
    sub.add_parser("claude-token", help="Save a long-lived Claude token for unattended runs (hidden input)")
    sub.add_parser("attention", help="Write the 'needs your attention' document to the project folder")
    sub.add_parser("reasons", help="Write the rejection-reasons summary to the project folder")
    rb = sub.add_parser("rebuild-low", help="Rebuild queued CVs whose ATS coverage is below ats_min_coverage")
    rb.add_argument("--limit", type=int, default=0)
    rb.add_argument("--force", action="store_true", help="Also retry CVs already marked as below target")
    sub.add_parser("recheck", help="Re-apply filters (rate, languages, ...) to vacancies waiting for a CV")
    sub.add_parser("telegram", help="Connect your Telegram bot for reports (interactive)")
    sub.add_parser("bot", help="Listen for commands sent to your Telegram bot (launchd keeps it running)")
    sub.add_parser("test-notify", help="Send a test report to macOS + Telegram")
    pj = sub.add_parser("pracuj", help="pracuj.pl / Indeed / Glassdoor offers waiting for the browser: list | mail | details KEY FILE | blocked REASON")
    pj.add_argument("action", nargs="?", default="list", choices=["list", "mail", "details", "blocked"])
    pj.add_argument("key", nargs="?", default="", help="vacancy key; for 'blocked': what stopped the browser")
    pj.add_argument("file", nargs="?", default="", help="text of the offer page, saved from the built-in browser")
    ss = sub.add_parser("sources", help="Per-source results by week: new / passed filters / applied")
    ss.add_argument("names", nargs="*", help="sources to show (default: all), e.g. himalayas hn_hiring")
    ss.add_argument("--weeks", type=int, default=6)
    ls = sub.add_parser("list", help="Print vacancies by status")
    ls.add_argument("status", nargs="?", default="cv_ready")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    if a.cmd == "setup":
        from .setup import run as setup_run
        return setup_run(a.step)
    try:
        cfg = load_cfg()
    except config.NotConfigured as e:
        print(e)
        return 2

    try:
        if a.cmd == "fetch":
            f = fetch(cfg)
            refresh_docs(cfg)
            announce("Job Hunter — поиск завершён", f=f)
        elif a.cmd == "tailor":
            t = tailor_matched(cfg, a.limit, a.key)
            refresh_docs(cfg)
            err = excel.sync(cfg)
            announce("Job Hunter — резюме готовы", t=t, excel_err=err)
        elif a.cmd == "run":
            f = fetch(cfg)
            t = tailor_matched(cfg, a.limit)
            refresh_docs(cfg)
            err = excel.sync(cfg)
            announce("Job Hunter — работа завершена", f=f, t=t, excel_err=err)
        elif a.cmd == "excel":
            err = excel.sync(cfg)
            print(err or f"OK: {excel._path(cfg)}")
        elif a.cmd == "mail":
            return mail_cmd(cfg, a.daily)
        elif a.cmd == "mail-setup":
            return secrets.setup_mail()
        elif a.cmd == "claude-token":
            return secrets.setup_claude_token()
        elif a.cmd == "discover":
            dsc = discover(cfg, a.from_file, a.focus)
            refresh_docs(cfg)
            announce("Job Hunter — поиск новых вакансий завершён", d=dsc)
        elif a.cmd == "companies":
            print(companies_cmd(config.CONFIG, a.action, a.num))
            refresh_docs(load_cfg())
        elif a.cmd == "rebuild-low":
            st = rebuild_low_coverage(cfg, a.limit, a.force)
            print(st)
            refresh_docs(cfg)
            excel.sync(cfg)
            msg = f"🔁 <b>Пересборка CV до ATS {int(cfg.get('ats_min_coverage', 95))}%</b>\nПересобрано: {st['rebuilt']}, достигли цели: {st['reached']}"
            if st["below"]:
                msg += "\nНиже цели (не хватает честных совпадений): " + html.escape(", ".join(st["below"]))
            if st.get("limit"):
                msg += f"\n⛽ Упёрлись в лимит Claude, осталось: {st['left']}"
            if st.get("limit") or telegram_level() == "all":
                telegram.send(msg)
        elif a.cmd == "recheck":
            print(recheck(cfg))
            refresh_docs(cfg)
        elif a.cmd == "reasons":
            print(reasons.write(cfg))
        elif a.cmd == "attention":
            print(f"{attention.write(cfg)} пунктов → Требуют внимания.txt")
        elif a.cmd == "telegram":
            return telegram.setup()
        elif a.cmd == "bot":
            from .bot import run as bot_run
            return bot_run()
        elif a.cmd == "test-notify":
            f0 = {"seen": 0, "new": 0, "matched": 0, "rejected": 0, "errors": 0}
            subtitle, text = report(f=f0)
            notify("Job Hunter — тест уведомлений", text, subtitle)
            telegram.send(telegram_report("Job Hunter — тест уведомлений", f=f0))
            print("Telegram:", "подключён" if telegram.enabled() else "не настроен (./jh telegram)")
        elif a.cmd == "review":
            serve(cfg)
        elif a.cmd == "pracuj":
            from .sources import indeed_mail, pracuj_mail
            if a.action == "details":
                mod = indeed_mail if a.key.split(":")[0] in ("indeed", "glassdoor") else pracuj_mail
                print(mod.ingest_page(cfg, a.key, Path(a.file).expanduser().read_text(encoding="utf-8")))
                from .filters import fit_warnings
                con = db.connect()
                row = db.get(con, a.key)
                warn = row and row["status"] == "matched" and fit_warnings(db.job_from_row(row), cfg)
                if warn:
                    print(f"  ⚠ {warn}")
                refresh_docs(cfg)
            elif a.action == "blocked":
                n = len(pracuj_mail.pending(db.connect()))
                err = telegram.send(f"🌐 <b>Не могу открыть вакансии в Chrome</b>\n{html.escape(a.key or 'причина не указана')}\nЖдут: {n}")
                print(err or "sent")
            else:
                if a.action == "mail":  # only the job sites' emails, no boards: new offers join the waiting list
                    fetch({**cfg, "companies": [], "sources": [s for s in cfg.get("sources", []) if s.endswith("_mail")]})
                    refresh_docs(cfg)
                print(json.dumps(pracuj_mail.pending(db.connect()), ensure_ascii=False, indent=1))
        elif a.cmd == "sources":
            from .source_stats import report
            print(report(db.connect(), a.names, a.weeks))
        elif a.cmd == "list":
            con = db.connect()
            from .salary import ask_rate
            for row in db.by_status(con, a.status):
                rate, why = ask_rate(db.job_from_row(row), cfg)
                ask = f"{rate} PLN/h B2B ({why})" if rate else "not set: fill desired_rate.ask_by_level in config.json"
                override = (json.loads(row["cv_info"] or "{}") or {}).get("ask_override")
                if override:  # a rate the user set for this one vacancy wins over the rule
                    ask = f"{override} (set by you for this vacancy)"
                from .agency import agency_reason
                ag = agency_reason(db.job_from_row(row), cfg)
                print(f"{row['key']}\n    {row['title']} | {row['company']} | {row['reason']} {row['cv_folder']}"
                      f"\n    ask: {ask}" + (f" | agency ({ag})" if ag else " | direct"))
                from .filters import fit_warnings
                if fit_warnings(db.job_from_row(row), cfg):
                    print(f"    ⚠ {fit_warnings(db.job_from_row(row), cfg)}")
    except Exception as e:
        log.error("FAILED: %s\n%s", e, traceback.format_exc())
        notify("Job Hunter — ошибка", f"{type(e).__name__}: {e}"[:200], f"Команда {a.cmd} упала, см. data/logs")
        err_text = html.escape(f"{type(e).__name__}: {e}")[:500]
        telegram.send(f"❌ <b>Job Hunter — ошибка</b>\nКоманда <code>{a.cmd}</code> упала:\n<code>{err_text}</code>\nЛог: data/logs/{LOGS.get(a.cmd, 'weekly')}.log")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
