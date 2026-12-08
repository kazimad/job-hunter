"""Commands to Job Hunter through your Telegram bot: ./jh bot

launchd keeps it running (scripts/install_schedule.sh installs com.jobhunter.bot once Telegram is connected).
It long-polls Telegram (getUpdates), so no server, webhook or open port is needed. It only answers while
the Mac is awake; messages sent meanwhile wait at Telegram and are handled after wake-up (older than
bot.max_age_hours are skipped with a note, so a forgotten /run does not start hours later).

Only messages from the chat saved by ./jh telegram are handled; everything else is ignored.

  /status /queue /attention /reasons /companies     instant answers from the local database
  /run /fetch /tailor /discover /mail /recheck /rebuild   start the same ./jh command in the background
  buttons under /queue                               ✓ Отправил / ⏭ Пропустить / 📄 CV, like ./jh review
  any other text                                     answered by `claude -p` in this folder with read-only
                                                     tools (see bot.allowed_tools); /new starts a fresh chat
Nothing is ever submitted to an employer from here.
"""
from __future__ import annotations

import html
import json
import logging
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from . import attention, config, db, excel, reasons, salary, telegram
from .config import claude_cmd
from .secrets import claude_env

log = logging.getLogger("jobhunter")
STATE = db.ROOT / "data" / "telegram_bot.json"
LOGS = db.ROOT / "data" / "logs"
e = html.escape

# /command -> ./jh arguments. "reports": the command sends its own Telegram report when it finishes.
JOBS = {
    "run": (["run"], True), "fetch": (["fetch"], True), "tailor": (["tailor"], True),
    "discover": (["discover"], True), "rebuild": (["rebuild-low"], True),
    "mail": (["mail"], False), "recheck": (["recheck"], False),
}
HEAVY = "run|fetch|tailor|discover|rebuild-low|recheck"  # never two of these at once (same DB rows, same Claude quota)

STATUS_RU = [("matched", "ждут CV"), ("cv_ready", "в очереди на отклик"), ("applied", "отправлено"),
             ("skipped", "пропущено"), ("cv_error", "ошибка CV"), ("needs_details", "ждут браузер (pracuj.pl, Indeed, Glassdoor)"),
             ("rejected", "отсеяно")]

DEFAULT_TOOLS = ["Read", "Grep", "Glob", "Bash(./jh list:*)", "Bash(./jh companies:*)", "Bash(./jh pracuj list)",
                 "Bash(sqlite3 -readonly:*)", "Edit(./config.json)"]
SECRET_FILES = ["telegram.json", "claude_token.json", "mail.json"]

HELP = """<b>Job Hunter — команды</b>
/status — сводка по вакансиям
/queue — очередь на отклик, с кнопками ✓ Отправил / ⏭ Пропустить / 📄 CV
/attention — что требует твоего внимания
/reasons — почему отсеивались вакансии
/companies — компании, предложенные поиском (<code>/companies add 3</code>, <code>/companies ignore 3</code>)

<b>Запуск в фоне</b> (отчёт придёт сюда):
/run — парсинг + CV · /fetch — только парсинг · /tailor — только CV
/discover — поиск в интернете · /mail — проверить почту
/recheck — перепроверить фильтры · /rebuild — пересобрать CV с низким ATS

<b>Любой другой текст</b> — вопрос к Claude про твои вакансии, настройки и отклики
(например «почему отсеяли вакансию в Allegro?»). Он помнит разговор; /new — начать заново.
Откликаться на вакансии бот не умеет: это делаешь ты или Claude в интерактивной сессии."""


def _cfg() -> dict:
    return config.load()


def _bot_cfg(cfg: dict) -> dict:
    return cfg.get("bot") or {}


def _state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _save_state(s: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s), encoding="utf-8")


def _reply(text: str, markup: Optional[dict] = None, plain: bool = False) -> None:
    err = telegram.send(text, markup, parse_mode="" if plain else "HTML")
    if err:
        log.warning(err)


# ---------- instant commands ----------

def cmd_status(cfg: dict) -> str:
    con = db.connect()
    counts = dict(con.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status").fetchall())
    out = ["<b>Job Hunter — сводка</b>"]
    out += [f"{label}: <b>{counts[s]}</b>" for s, label in STATUS_RU if counts.get(s)]
    pos = con.execute("SELECT COUNT(*) FROM replies WHERE positive=1").fetchone()[0]
    if pos:
        out.append(f"позитивных ответов работодателей: <b>{pos}</b>")
    att = sum(len(v) for v in attention.collect(cfg).values())
    if att:
        out.append(f"👀 требуют внимания: <b>{att}</b> → /attention")
    running = _running()
    if running:
        out.append("⏳ сейчас идёт: " + e(", ".join(running)))
    return "\n".join(out)


def _job_card(row) -> tuple:
    job = db.job_from_row(row)
    info = json.loads(row["cv_info"] or "{}")
    meta = " · ".join(x for x in (job.company, job.source, job.workplace, salary.display(job.rate_pln_h)) if x)
    text = f"<b>{e(job.title)}</b>\n{e(meta)}"
    if info.get("coverage"):
        text += f"\nATS {e(str(info['coverage']))}%"
    if row["reason"]:
        text += f"\n<i>{e(row['reason'])}</i>"
    if job.apply_email:
        text += f"\n✉️ {e(job.apply_email)}"
    rid = row["rowid"]
    kb = [[{"text": "✓ Отправил", "callback_data": f"a:{rid}"}, {"text": "⏭ Пропустить", "callback_data": f"s:{rid}"}],
          [{"text": "📄 CV", "callback_data": f"c:{rid}"}]]
    target = job.apply_url or job.url
    if target.startswith(("http://", "https://")):
        kb[1].append({"text": "🔗 Вакансия", "url": target})
    return text, {"inline_keyboard": kb}


def cmd_queue(cfg: dict) -> None:
    con = db.connect()
    rows = con.execute("SELECT rowid, * FROM jobs WHERE status='cv_ready'").fetchall()
    if not rows:
        return _reply("📭 Очередь на отклик пуста.")
    rows = sorted(rows, key=lambda r: salary.priority(db.job_from_row(r), cfg))
    limit = int(_bot_cfg(cfg).get("queue_limit", 10))
    for r in rows[:limit]:
        _reply(*_job_card(r))
    if len(rows) > limit:
        _reply(f"Показано {limit} из {len(rows)}. Отметь эти, потом снова /queue.")


def cmd_file(cfg: dict, writer, name: str) -> None:
    writer(cfg)
    path = Path(cfg.get("project_dir", "~/Job Hunter")).expanduser() / name
    try:
        text = path.read_text(encoding="utf-8").strip()
    except Exception as ex:
        return _reply(f"Не удалось прочитать {e(name)}: {e(str(ex))}")
    _reply(text or "Пусто.", plain=True)


def cmd_companies(args: list) -> str:
    from .discovery import companies_cmd
    action = args[0] if args and args[0] in ("add", "ignore") else ""
    num = int(args[1]) if action and len(args) > 1 and args[1].isdigit() else 0
    out = companies_cmd(config.CONFIG, action, num)
    if action:
        from .__main__ import refresh_docs
        refresh_docs(_cfg())
    return out


# ---------- background ./jh commands ----------

def _running() -> list:
    p = subprocess.run(["pgrep", "-fl", f"jobhunter ({HEAVY}|mail)( |$)"], capture_output=True, text=True)
    names = []
    for line in p.stdout.splitlines():
        parts = line.split()
        if "jobhunter" in parts:
            i = parts.index("jobhunter")
            if i + 1 < len(parts):
                names.append(parts[i + 1])
    return sorted(set(names))


def start_job(name: str) -> None:
    args, reports = JOBS[name]
    running = _running()
    heavy = [r for r in running if r in HEAVY.split("|")]
    if (args[0] == "mail" and "mail" in running) or (args[0] != "mail" and heavy):
        return _reply(f"⏳ Уже идёт: <code>{e(', '.join(running))}</code>. Дождись отчёта и повтори.")
    LOGS.mkdir(parents=True, exist_ok=True)
    out = LOGS / f"bot-{name}.log"
    cmd = e(" ".join(args))
    # one message per command: the ack below is edited when the command ends; a report comes separately
    # only when ./jh has something important to say (config telegram.level)
    try:
        ack = telegram.api("sendMessage", {"chat_id": telegram.chat_id(), "parse_mode": "HTML",
                                           "text": f"▶️ <code>./jh {cmd}</code> идёт…"})["message_id"]
    except Exception as ex:
        log.warning("ack: %s", ex)
        ack = None

    def finish(text: str) -> None:
        try:
            if ack:
                return telegram.api("editMessageText", {"chat_id": telegram.chat_id(), "message_id": ack,
                                                        "parse_mode": "HTML", "text": text,
                                                        "disable_web_page_preview": "true"})
        except Exception as ex:
            log.warning("editMessageText: %s", ex)
        _reply(text)

    def wait():
        with open(out, "w", encoding="utf-8") as f:
            code = subprocess.run([str(db.ROOT / "jh"), *args], cwd=db.ROOT, stdout=f, stderr=subprocess.STDOUT).returncode
        if code != 0:
            return finish(f"❌ <code>./jh {cmd}</code> упала (подробности отдельным сообщением)")
        text = f"✅ <code>./jh {cmd}</code> готово"
        if not reports:
            tail = [l for l in out.read_text(encoding="utf-8", errors="replace").splitlines()
                    if l.strip() and " INFO " not in l][-15:]
            if tail:
                text += f"\n<pre>{e(chr(10).join(tail))[-3000:]}</pre>"
        elif "Telegram: nothing important" in out.read_text(encoding="utf-8", errors="replace"):
            text += " — ничего важного. Подробно: /status"
        finish(text)

    threading.Thread(target=wait, daemon=True).start()


# ---------- buttons ----------

def on_callback(cfg: dict, cq: dict) -> None:
    data = cq.get("data") or ""
    msg = cq.get("message") or {}
    act, _, rid = data.partition(":")
    note = ""
    con = db.connect()
    row = con.execute("SELECT rowid, * FROM jobs WHERE rowid=?", (rid,)).fetchone() if rid.isdigit() else None
    if act == "x":
        pass
    elif not row:
        note = "Вакансия не найдена"
    elif act == "c":
        folder = Path(row["cv_folder"]) if row["cv_folder"] else None
        pdfs = sorted(folder.glob("*.pdf")) if folder and folder.is_dir() else []
        note = "Отправляю файлы" if pdfs else "PDF не найден"
        for p in pdfs:
            err = telegram.send_document(p, f"{row['company']} — {row['title']}")
            if err:
                log.warning(err)
    elif act in ("a", "s", "u"):
        new = {"a": "applied", "s": "skipped", "u": "cv_ready"}[act]
        if act != "u" and row["status"] != "cv_ready":
            note = f"Уже в статусе {row['status']}"
        else:
            db.set_status(con, row["key"], new)
            err = excel.sync(cfg)
            note = {"applied": "Отмечено: отправлено", "skipped": "Пропущено", "cv_ready": "Вернул в очередь"}[new]
            if err:
                note += " (Excel: " + err[:60] + ")"
            if new == "cv_ready":
                kb = _job_card(con.execute("SELECT rowid, * FROM jobs WHERE rowid=?", (rid,)).fetchone())[1]
            else:
                label = "✓ Отправлено" if new == "applied" else "⏭ Пропущено"
                kb = {"inline_keyboard": [[{"text": label, "callback_data": "x"},
                                           {"text": "↩ Отменить", "callback_data": f"u:{rid}"}]]}
            try:
                telegram.api("editMessageReplyMarkup", {"chat_id": msg["chat"]["id"], "message_id": msg["message_id"],
                                                        "reply_markup": json.dumps(kb)})
            except Exception as ex:
                log.warning("editMessageReplyMarkup: %s", ex)
    try:
        telegram.api("answerCallbackQuery", {"callback_query_id": cq["id"], "text": note})
    except Exception as ex:
        log.warning("answerCallbackQuery: %s", ex)


# ---------- free text -> Claude ----------

_claude_lock = threading.Lock()


def _system_prompt(cfg: dict) -> str:
    lang = config.candidate(cfg).get("ui_language") or "ru"
    return f"""You answer the job seeker through their Telegram bot, inside the Job Hunter project folder.
Reply in the user's language (default: {lang}), short and concrete, plain text: no Markdown, no tables (Telegram shows them raw).
Data: SQLite data/jobs.sqlite (read it with `sqlite3 -readonly data/jobs.sqlite "..."`).
  jobs(key, source, title, company, url, data JSON, status, reason, cv_folder, cv_info JSON, first_seen, updated_at)
  status: new, rejected (reason = why filtered out), matched (waits for CV), needs_details, cv_ready (CV done, waits for the user),
          cv_error, cv_skipped, applied, skipped.
  replies(message_id, job_key, received, sender, subject, category, positive, summary, next_step) — employer emails.
Settings: config.json (filters, companies, schedule). Edit it only when the user clearly asks for a settings change, and say what you changed.
Commands you may run: ./jh list <status>, ./jh companies [add|ignore N], ./jh pracuj list.
You cannot run searches, generate CVs or apply to jobs from here: for that the user sends /run, /tailor, /discover, /queue in this chat.
Never print tokens, passwords or the contents of data/*.json secret files."""


def ask_claude(cfg: dict, text: str) -> None:
    if not _claude_lock.acquire(blocking=False):
        return _reply("🤔 Ещё отвечаю на предыдущий вопрос, подожди.")
    try:
        b = _bot_cfg(cfg)
        st = _state()
        session = st.get("session") if time.time() - st.get("session_at", 0) < float(b.get("session_hours", 3)) * 3600 else ""
        tools = b.get("allowed_tools") or DEFAULT_TOOLS
        cmd = claude_cmd(cfg, "bot", text) + [
            "--max-turns", str(int(b.get("max_turns", 15))),
            "--allowedTools", *tools,
            "--disallowedTools", *[f"Read(./data/{f})" for f in SECRET_FILES],
            "--append-system-prompt", _system_prompt(cfg)]
        if session:
            cmd += ["--resume", session]
        done = threading.Event()

        def typing():
            while not done.is_set():
                try:
                    telegram.api("sendChatAction", {"chat_id": telegram.chat_id(), "action": "typing"})
                except Exception:
                    pass
                done.wait(4.5)

        threading.Thread(target=typing, daemon=True).start()
        try:
            p = subprocess.run(cmd, cwd=db.ROOT, capture_output=True, text=True,
                               timeout=int(b.get("timeout_sec", 300)), env=claude_env())
        except subprocess.TimeoutExpired:
            return _reply("⌛ Claude не уложился по времени. Попробуй спросить проще.")
        finally:
            done.set()
        try:
            res = json.loads(p.stdout)
        except Exception:
            log.warning("claude: %s", (p.stderr or p.stdout)[-500:])
            return _reply("❌ Claude не ответил:\n" + (p.stderr or p.stdout or "нет вывода")[-500:], plain=True)
        st = _state()
        st.update(session=res.get("session_id") or session, session_at=time.time())
        _save_state(st)
        answer = (res.get("result") or "").strip()
        if res.get("subtype") == "error_max_turns":
            answer = (answer + "\n\n" if answer else "") + "(Упёрся в лимит шагов — уточни вопрос.)"
        _reply(answer or "(пустой ответ)", plain=True)
    finally:
        _claude_lock.release()


# ---------- loop ----------

def handle_message(cfg: dict, msg: dict) -> None:
    text = (msg.get("text") or "").strip()
    if not text:
        return _reply("Понимаю только текст. /help — список команд.")
    age_h = (time.time() - msg.get("date", time.time())) / 3600
    if age_h > float(_bot_cfg(cfg).get("max_age_hours", 12)):
        return _reply(f"Пропустил старое сообщение ({age_h:.0f} ч назад, Mac спал): «{e(text[:80])}». Повтори, если ещё нужно.")
    if not text.startswith("/"):
        return threading.Thread(target=ask_claude, args=(cfg, text), daemon=True).start()
    parts = text.split()
    name = parts[0][1:].split("@")[0].lower()
    if name in ("start", "help"):
        _reply(HELP)
    elif name == "status":
        _reply(cmd_status(cfg))
    elif name == "queue":
        cmd_queue(cfg)
    elif name == "attention":
        cmd_file(cfg, attention.write, "Требуют внимания.txt")
    elif name == "reasons":
        cmd_file(cfg, reasons.write, "Причины отсеивания.txt")
    elif name == "companies":
        _reply(cmd_companies(parts[1:]), plain=True)
    elif name == "new":
        st = _state()
        st.pop("session", None)
        _save_state(st)
        _reply("Начинаем разговор с Claude заново.")
    elif name in JOBS:
        start_job(name)
    else:
        _reply(f"Не знаю команду /{e(name)}. /help — список команд.")


COMMANDS = [("status", "сводка по вакансиям"), ("queue", "очередь на отклик с кнопками"),
            ("attention", "что требует внимания"), ("run", "парсинг + CV в фоне"),
            ("discover", "поиск в интернете в фоне"), ("mail", "проверить почту"),
            ("reasons", "причины отсеивания"), ("companies", "предложенные компании"),
            ("new", "новый разговор с Claude"), ("help", "все команды")]


def run() -> int:
    if not telegram.enabled():
        print("Telegram не настроен: сначала ./jh telegram")
        return 2
    owner = telegram.chat_id()
    try:
        telegram.api("setMyCommands", {"commands": json.dumps([{"command": c, "description": d} for c, d in COMMANDS])})
    except Exception as ex:
        log.warning("setMyCommands: %s", ex)
    log.info("Bot: listening for commands")
    backoff = 5
    while True:
        st = _state()
        try:
            updates = telegram.api("getUpdates", {"offset": st.get("offset", 0), "timeout": 50,
                                                  "allowed_updates": json.dumps(["message", "callback_query"])}, timeout=65)
            backoff = 5
        except Exception as ex:
            log.warning("getUpdates: %s (retry in %ds)", ex, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 300)
            continue
        if not updates:
            continue
        # remember the offset before handling, so a crash never repeats a /run
        st["offset"] = updates[-1]["update_id"] + 1
        _save_state(st)
        try:
            cfg = _cfg()
        except Exception as ex:
            _reply(f"❌ config.json не читается: {e(str(ex))}")
            continue
        for u in updates:
            try:
                if "callback_query" in u:
                    cq = u["callback_query"]
                    if (cq.get("from") or {}).get("id") == owner:
                        on_callback(cfg, cq)
                    continue
                msg = u.get("message") or {}
                if (msg.get("chat") or {}).get("id") != owner:
                    continue  # not the owner: ignore silently
                handle_message(cfg, msg)
            except Exception as ex:
                log.exception("bot update failed")
                _reply(f"❌ Ошибка: <code>{e(type(ex).__name__)}: {e(str(ex))[:300]}</code>")
