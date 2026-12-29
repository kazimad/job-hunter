---
name: pracuj-offers
description: Load pracuj.pl, Indeed and Glassdoor vacancies that Job Hunter found in those sites' emails and that wait in status needs_details, by opening each offer page in Chrome, and apply to queued pracuj.pl vacancies in that browser. Interactive sessions, or the Claude app's daily scheduled task for loading details only (it never applies). Use when the user says "обработай pracuj", "обработай indeed", "обработай glassdoor", "pracuj.pl вакансии", "вакансии из писем", or approves sending ("отправляй") a queue that has pracuj.pl vacancies.
---

# pracuj.pl offers (interactive, the user's Chrome)

pracuj.pl blocks unattended HTTP clients (Cloudflare). Job Hunter reads the recommendation emails itself and keeps the
vacancies whose title / salary / company pass the filters in status `needs_details`. Their pages are opened here, in
the user's Chrome (Claude in Chrome tools), the way a person would open them. Never try to get around the bot check: if a page shows a
challenge or CAPTCHA, stop and ask the user to open that page once in Chrome themselves.

Indeed (`indeed:<jk>` keys) and Glassdoor (`glassdoor:<id>` keys) work the same way: Job Hunter reads their job
alert / match emails, and their job pages are opened here with the same commands. Indeed's page shows the work mode
in the job header ("Remote", "Hybrid work", "Zdalnie", "Hybrydowo"); keep the page text as it is.

In a scheduled run nobody is there to help: on a challenge, a CAPTCHA, a sign-in page or a missing Chrome, stop, run
`./jh pracuj blocked "<what and on which site>"` (one Telegram message) and finish. Never apply from a scheduled run.

## Load the details

0. In a scheduled run start with `./jh pracuj mail`: it reads the job sites' new emails first and prints the same list as step 1.
1. `./jh pracuj` prints a JSON list of `{key, url, title, company}`.
2. For each item: open `url` in Chrome (`navigate`), take the text with `get_page_text`
   (max_chars 20000), write it to a file in the scratchpad, then run
   `./jh pracuj details <key> <file>` (any key: pracuj, indeed, glassdoor). It prints `matched` or `rejected — <reason>` and the work mode it found.
   Don't summarize or edit the page text; Job Hunter parses it.
3. Report in one short list: matched (title | company | work mode) and how many were rejected and why.
   For every matched one also name what the offer requires that the candidate lacks (the `⚠` line, technologies,
   languages), in the same report, before any CV is made. Matched vacancies get their CVs in the next `./jh tailor` / weekly run, or now with `./jh tailor --key <key>`.

## Apply (only after the user's "отправляй" for the queue)

Sending is orchestrated by the apply-queue skill (a worker per vacancy as soon as its CV is ready, in parallel).
These are the pracuj-specific steps for a worker handling a `cv_ready` vacancy with a key starting `pracuj:`:
- Open its URL. The user must already be signed in to pracuj.pl in Chrome; if the page asks to log in,
  stop and ask them to sign in there (never type a password).
- Click «Aplikuj» / «Aplikuj szybko». Often pracuj.pl then says the employer wants its own form
  («Pracodawca prosi o wypełnienie swojego formularza»): «Kontynuuj aplikowanie» opens that form (sii.pl, elevato,
  Traffit, …) in a NEW tab, while the pracuj.pl tab already shows «Dziękujemy». That thank-you page means nothing —
  the application exists only once the employer's form in the new tab is submitted. If that form needs an account,
  skip it and tell the user.
- Answers for the employer's questions (rate, contract, work mode, start date, languages, consents) are in
  config.json → application_defaults; for a rate field follow its `_rate_rule` (top of the vacancy's range;
  no range -> by level: config desired_rate.ask_by_level; `./jh list` prints it). Checkboxes and fields: tick EVERY required checkbox (including a required
  "marketing consent" — the user's standing decision) and fill EVERY required field from `application_defaults` / the CV;
  optional consents (marketing, newsletters, SMS / WhatsApp, partners, job alerts) stay OFF, except "future recruitments"
  (always ticked); a required question with no truthful answer -> held. Never create an
  account on the employer's portal.
- The browser can upload only files inside the project folder: copy the CV PDF to `data/upload/` (git-ignored),
  upload it from there, and delete the copy afterwards.
- Attach the CV PDF from the vacancy's `cv_folder` (and the cover letter if there is a field for it). Use only data
  already in the pracuj.pl profile or in config.json → candidate; never invent answers to screening questions —
  ask the user when one has no known answer.
- After the employer's confirmation page, mark it applied: `db.set_status(con, key, "applied", "sent via …")`
  with the project's `.venv/bin/python`, then `./jh excel`.
