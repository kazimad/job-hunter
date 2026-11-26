"""Telegram notifications through your own bot.

Setup (once): ./jh telegram
  1. Create a bot with @BotFather in Telegram (/newbot) and copy its token.
  2. Run ./jh telegram, paste the token (input is hidden), then send any message to your bot.
  3. The chat id is detected automatically; token + chat id are saved to data/telegram.json (chmod 600, not in git).
"""
from __future__ import annotations

import getpass
import json
import os
import time
import urllib.parse
import urllib.request
from typing import Optional

from .db import ROOT

CREDS = ROOT / "data" / "telegram.json"
API = "https://api.telegram.org/bot{token}/{method}"


def _load() -> Optional[dict]:
    try:
        c = json.loads(CREDS.read_text(encoding="utf-8"))
        return c if c.get("token") and c.get("chat_id") else None
    except Exception:
        return None


def enabled() -> bool:
    return _load() is not None


def _call(token: str, method: str, params: dict, timeout: int = 20) -> dict:
    data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(API.format(token=token, method=method), data=data, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def send(html_text: str) -> Optional[str]:
    """Send an HTML-formatted message. Returns an error string or None. No-op if not configured."""
    c = _load()
    if not c:
        return None
    # Telegram limit is 4096 chars per message
    chunks = [html_text[i:i + 3900] for i in range(0, len(html_text), 3900)] or [""]
    try:
        for ch in chunks:
            _call(c["token"], "sendMessage", {"chat_id": c["chat_id"], "text": ch, "parse_mode": "HTML",
                                               "disable_web_page_preview": "true"})
        return None
    except Exception as e:
        return f"Telegram: {e}"


def setup() -> int:
    print("Telegram setup.\n1) В Telegram открой @BotFather → /newbot → скопируй токен бота.")
    token = getpass.getpass("2) Вставь токен (ввод скрыт): ").strip()
    try:
        me = _call(token, "getMe", {})
    except Exception as e:
        print(f"Токен не подошёл: {e}")
        return 1
    name = me["result"]["username"]
    print(f"Бот @{name} найден. 3) Открой https://t.me/{name} , нажми Start или напиши любое сообщение. Жду до 3 минут…")
    offset, chat_id = 0, None
    deadline = time.time() + 180
    while time.time() < deadline and not chat_id:
        try:
            upd = _call(token, "getUpdates", {"offset": offset, "timeout": 25}, timeout=35)
        except Exception:
            time.sleep(3)
            continue
        for u in upd.get("result", []):
            offset = u["update_id"] + 1
            msg = u.get("message") or u.get("edited_message") or {}
            if msg.get("chat", {}).get("type") == "private":
                chat_id = msg["chat"]["id"]
    if not chat_id:
        print("Сообщение не пришло. Запусти ./jh telegram ещё раз.")
        return 1
    CREDS.parent.mkdir(parents=True, exist_ok=True)
    CREDS.write_text(json.dumps({"token": token, "chat_id": chat_id}), encoding="utf-8")
    os.chmod(CREDS, 0o600)
    err = send("✅ <b>Job Hunter</b> подключён. Сюда будут приходить отчёты после каждого запуска.")
    print(err or "Готово: тестовое сообщение отправлено в Telegram.")
    return 1 if err else 0
