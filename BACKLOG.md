# Backlog

## Fewer Telegram messages: only what matters

The bot sends too much. Keep only messages that need an action or carry real news.

Sources of messages now:
- `announce()` in `jobhunter/__main__.py`: a full report after every `run` / `fetch` / `tailor` / `discover` /
  `test-notify`, even when nothing changed («Ничего нового», «Очередь на отклик пуста»).
- `mail_cmd()`: one message per positive employer reply, plus a summary of all replies with a rejection count.
- `rebuild-low`: a report after every rebuild.
- `jobhunter/bot.py`: «▶️ Запустил…» and «✅ готово» for every background command.
- Errors: a failed command (❌) and `./jh` that does not start (from the `jh` wrapper).

Keep:
- an offer or a next step from an employer (interview, test task);
- new CVs ready in the queue (count + /queue), new vacancies only if they reached the queue;
- errors that need the user to act (login, captcha, Claude limit, a site that broke).

Drop or fold in:
- reports where nothing new happened;
- rejection counts and the «Почта: …» summary (they are in Excel);
- per-step bot echoes; one short reply per command is enough.

Ideas: one daily digest instead of a message per run; a `telegram.level` setting
(`important` | `all`) in config.json, default `important`; `/status` stays for the full picture.
