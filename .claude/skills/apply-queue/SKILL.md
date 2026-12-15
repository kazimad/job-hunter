---
name: apply-queue
description: Send Job Hunter applications for vacancies whose CV is ready (status cv_ready), in parallel browser workers, starting each one as soon as its CV is done. Use when the user approves sending ("отправляй", "отправь очередь", "откликнись на …") in an interactive session. Never from unattended runs.
---

# Apply queue (interactive)

The user's message in this session is the approval: one "отправляй" covers every vacancy in the batch they named
(or the whole `cv_ready` queue). Don't list the queue back and ask again.

## Don't wait for the whole batch

When CVs are still being generated (`./jh tailor` or a tailoring run in the background), do not wait for it to finish.
A vacancy is ready to send the moment its row has `status = 'cv_ready'` and its `cv_info.cv_pdf` exists.
- Start a worker for each ready vacancy right away; while tailoring runs, check the DB again every time a worker
  finishes (or on the tailoring task's output) and start workers for newly ready rows.
- Keep at most 4 workers running at once (one browser, rate limits on job boards). Never start two workers for the
  same key, and keep a list of keys already handed out.

## One worker per vacancy

Each worker is a subagent (Agent tool, general-purpose) with a complete brief: key, apply URL, company, title,
CV PDF path (and cover letter PDF), the answers from `config.json → application_defaults`, the rate to enter, and the
rules below. Workers run in the background; the main session collects their reports.

Worker rules:
- Browser: the user's Chrome (Claude in Chrome tools, `mcp__claude-in-chrome__*`), where they are signed in.
  Open a NEW tab of its own (`tabs_create_mcp`) and act only in that tab; close it at the end. Never touch other tabs.
- Before filling anything, read the vacancy page: if it requires hybrid / office days / relocation, or the vacancy
  is closed, stop at once and report `skipped: <reason>` — no application.
- Rate field: follow `application_defaults._rate_rule`: always the top of the vacancy's range; with no range, by
  level (config desired_rate.ask_by_level). Put the number from `./jh list cv_ready` (`ask: N PLN/h`)
  into each brief. If the user set a rate for this batch, use that instead. An `ask:` line marked "set by you for this
  vacancy" is the user's own rate for it: enter exactly that (its currency and period), never the rule's number.
- Questions like "biggest challenge", "hardest problem you solved", "what are you most proud of", "key achievement":
  answer with `application_defaults.biggest_challenge_or_proudest` (shorten or translate to fit; keep the facts).
  Put its text into every worker's brief.
- "Share your apps / portfolio / Google Play links": `application_defaults.app_links` (also in every brief).
- Contract: B2B only.
- Checkboxes and fields: tick EVERY required checkbox (privacy / GDPR / terms / truthfulness declarations, and a
  required "marketing consent" too — the form won't submit without it; this is the user's standing decision) and fill EVERY
  required field from `application_defaults` and the CV. Optional consents stay OFF (marketing, newsletters, SMS /
  WhatsApp, sharing with partners, job-alert subscriptions) — except "future recruitments", which is always ticked.
  Truthfulness still wins: a required question with no truthful answer in `application_defaults` / the CV → `held`.
- Upload: Chrome extension `file_upload` with the absolute CV path; the built-in browser can upload only from
  `data/upload/` (copy there, delete afterwards).
- Never type passwords, never create accounts, never solve captchas: stop and report `held: <reason>` instead.
  Same for a screening question with no truthful answer in application_defaults / the CV.
- Submit only once the form is complete; success = the board's confirmation page or message.
- Report one line: `sent | held | skipped` + key + what was entered in the rate field + reason when not sent.

## After each worker

Main session marks the result right away (project venv):
```
.venv/bin/python -c "from jobhunter import db; db.set_status(db.connect(), KEY, 'applied', 'sent via <board>, rate <N> PLN/h')"
```
`held` stays `cv_ready` (tell the user what is needed); `skipped` → `rejected` with the reason.
When the batch is done run `./jh excel` once and report: sent / held (with what the user must do) / skipped.

pracuj.pl vacancies follow the same flow, with the pracuj-specific steps in the pracuj-offers skill.
