"""Local secrets typed by you in the terminal (hidden input), stored in data/*.json with chmod 600, never in git.

- data/claude_token.json  long-lived Claude Code token from `claude setup-token`, used by unattended runs
- data/mail.json          IMAP login for the mailbox check (Gmail: an app password, not your account password)
"""
from __future__ import annotations

import getpass
import json
import os
from pathlib import Path
from typing import Optional

from .db import ROOT

DATA = ROOT / "data"


def _save(name: str, obj: dict) -> Path:
    p = DATA / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj), encoding="utf-8")
    os.chmod(p, 0o600)
    return p


def load(name: str) -> Optional[dict]:
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except Exception:
        return None


def claude_env() -> dict:
    """Environment for `claude -p`: adds CLAUDE_CODE_OAUTH_TOKEN when a long-lived token was saved."""
    env = os.environ.copy()
    t = load("claude_token.json")
    if t and t.get("token"):
        env["CLAUDE_CODE_OAUTH_TOKEN"] = t["token"]
    return env


def setup_claude_token() -> int:
    print("Долгоживущий токен Claude для фоновых запусков (launchd).\n"
          "1) В терминале выполни:  claude setup-token   и пройди вход в браузере.\n"
          "2) Скопируй токен, который он напечатает.")
    token = getpass.getpass("3) Вставь токен (ввод скрыт): ").strip()
    if not token:
        print("Пусто — ничего не сохранено.")
        return 1
    import subprocess
    print("Проверяю токен…")
    env = os.environ.copy()
    env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    try:
        from .config import claude_bin
        p = subprocess.run([claude_bin(), "-p", "Reply with exactly: OK",
                            "--output-format", "text"], capture_output=True, text=True, timeout=120, env=env)
        out = (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        out = str(e)
    if "OK" not in out or "401" in out or "authenticate" in out.lower():
        print("Токен не работает (" + " ".join(out.split())[:120] + ").\n"
              "Скорее всего, он скопировался не целиком. Выполни claude setup-token ещё раз и вставь токен полностью.")
        return 1
    _save("claude_token.json", {"token": token})
    print("Токен работает. Сохранено в data/claude_token.json (права 600). Фоновые запуски будут использовать его.")
    return 0


def setup_mail() -> int:
    print("Доступ к почте для проверки ответов работодателей (только чтение, IMAP).\n"
          "Для Gmail: включи IMAP (Gmail → Настройки → Пересылка и POP/IMAP) и создай пароль приложения:\n"
          "  https://myaccount.google.com/apppasswords  (нужна двухэтапная аутентификация).\n"
          "Пароль от аккаунта Google сюда НЕ вводи — только 16-значный пароль приложения.")
    host = input("IMAP-сервер [imap.gmail.com]: ").strip() or "imap.gmail.com"
    user = input("Адрес почты: ").strip()
    pwd = getpass.getpass("Пароль приложения (ввод скрыт): ").replace(" ", "").strip()
    if not user or not pwd:
        print("Пусто — ничего не сохранено.")
        return 1
    import imaplib
    try:
        m = imaplib.IMAP4_SSL(host, timeout=60)
        m.login(user, pwd)
        m.logout()
    except Exception as e:
        print(f"Не удалось войти: {e}")
        return 1
    _save("mail.json", {"host": host, "user": user, "password": pwd})
    print("Вход успешен. Сохранено в data/mail.json (права 600).")
    return 0
