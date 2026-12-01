---
name: pracuj-offers
description: Load pracuj.pl vacancies that Job Hunter found in pracuj.pl recommendation emails and that wait in status needs_details, by opening each offer page in the built-in browser, and apply to queued pracuj.pl vacancies in that browser. Interactive sessions only. Use when the user says "обработай pracuj", "pracuj.pl вакансии", or approves sending ("отправляй") a queue that has pracuj.pl vacancies.
---

# pracuj.pl offers (interactive, built-in browser)

pracuj.pl blocks unattended HTTP clients (Cloudflare). Job Hunter reads the recommendation emails itself and keeps the
vacancies whose title / salary / company pass the filters in status `needs_details`. Their pages are opened here, in
the built-in browser, the way a person would open them. Never try to get around the bot check: if a page shows a
challenge or CAPTCHA, stop and ask the user to open that page once in the browser pane themselves.

## Load the details

1. `./jh pracuj` prints a JSON list of `{key, url, title, company}`.
2. For each item: open `url` in the built-in browser (`navigate`), take the text with `get_page_text`
   (max_chars 20000), write it to a file in the scratchpad, then run
   `./jh pracuj details <key> <file>`. It prints `matched` or `rejected — <reason>` and the work mode it found.
   Don't summarize or edit the page text; Job Hunter parses it.
3. Report in one short list: matched (title | company | work mode) and how many were rejected and why.
   Matched vacancies get their CVs in the next `./jh tailor` / weekly run, or now with `./jh tailor --key <key>`.

## Apply (only after the user's "отправляй" for the queue)

For each `cv_ready` vacancy with a key starting `pracuj:`:
- Open its URL. The user must already be signed in to pracuj.pl in the browser pane; if the page asks to log in,
  stop and ask them to sign in there (never type a password).
- Click «Aplikuj» / «Aplikuj szybko». If it leads to the employer's own site (Workday, SmartRecruiters, …) and that
  needs an account, skip it and tell the user.
- Attach the CV PDF from the vacancy's `cv_folder` (and the cover letter if there is a field for it). Use only data
  already in the pracuj.pl profile or in config.json → candidate; never invent answers to screening questions —
  ask the user when one has no known answer.
- After sending, mark it applied in the review UI flow the user normally uses (or tell the user which ones were sent).
