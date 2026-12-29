"""Rule-based matching. Two passes:
  quick_check(job)  — on listing data (title, seniority, work mode) before fetching details
  full_check(job)   — after details are loaded (real work mode, description, languages)
Each returns "" when the job passes, otherwise a short rejection reason.
"""
from __future__ import annotations

import re

from . import salary
from .models import Job


def _has_any(text: str, words) -> str:
    t = text.lower()
    for w in words:
        if re.search(r"(?<![a-z])" + re.escape(w.lower()) + r"(?![a-z])", t):
            return w
    return ""


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def avoided_company(company: str, cfg: dict) -> str:
    """Name from config "avoid_companies" that this company matches ("EPAM" matches "EPAM Systems", "TheFork" matches "The Fork")."""
    words = re.findall(r"[a-z0-9]+", (company or "").lower())
    prefixes = {"".join(words[:i]) for i in range(1, len(words) + 1)}  # "the fork sa" -> the, thefork, theforksa
    for name in cfg.get("avoid_companies", []) + cfg.get("excluded_companies", []):
        if _squash(name) in prefixes:
            return name
    return ""


# A vacancy limited to a region on paper ("Remote - USA") can still be open to a contractor abroad: companies hire
# freelancers / B2B contractors worldwide through Deel, Remote, Oyster or a direct service agreement. contractor_open()
# finds that wording; a hard residency / work-authorization requirement cancels it.
_CONTRACTOR_RX = re.compile(
    r"independent contractors?|\bcontractors?\b[^.\n]{0,80}\b(?:worldwide|globally|anywhere|internationally|europe\w*|outside (?:of )?the (?:us|u\.s\.|united states))\b|"
    r"\b(?:worldwide|globally|anywhere|international|europe\w*)\b[^.\n]{0,80}\bcontractors?\b|"
    r"\bb2b (?:contract\w*|agreement|basis|invoice\w*|engagement|cooperation)\b|\b(?:on|via|through|as) (?:a )?b2b\b|\bcontract b2b\b|"
    r"service agreement|contractor agreement|\bpaid (?:via|through) (?:deel|remote\.com|oyster|wise|payoneer)\b|"
    r"\b(?:via|through|using) (?:deel|oyster|remote\.com)\b", re.I)
_RESIDENCY_RX = re.compile(
    r"(?:must|need to|required to|have to) (?:be )?(?:legally )?(?:authori[sz]ed|eligible|permitted) to work in the (?:us|u\.s\.|united states|usa)|"
    r"(?:must|need to|required to|have to) (?:be )?(?:located|based|reside|live|residing|living) (?:in|within) the (?:us|u\.s\.|united states|usa)|"
    r"(?:us|u\.s\.|usa)[- ](?:based|residents?|citizens?)(?: only)?\b|\bus (?:work )?authori[sz]ation|"
    r"(?:no|not) (?:able to )?(?:provide )?(?:visa )?sponsorship[^.\n]{0,40}(?:us|united states)|"
    r"(?:only|must) (?:consider|hire|accept)[^.\n]{0,40}(?:us|u\.s\.|united states) (?:residents|citizens|candidates)", re.I)


def contractor_open(job: Job) -> str:
    """Contractor-friendly wording in a REMOTE vacancy ("independent contractor", "B2B contract", "contractors worldwide",
    "via Deel", ...) and no hard US residency / work-authorization requirement; "" otherwise. Physical-office vacancies
    never qualify: only a remote role can be done from abroad."""
    if job.workplace != "remote":
        return ""
    text = f"{job.title}\n{job.location}\n{(job.description or '')[:8000]}"
    if _RESIDENCY_RX.search(text):
        return ""
    m = _CONTRACTOR_RX.search(text)
    return m.group(0)[:40] if m else ""


# Office presence hidden in the description of a vacancy that the board lists as "remote"
# ("1 dzień w miesiącu biuro w Warszawie", "4 days in the office", "hybrid model").
_OFFICE_RX = [re.compile(p, re.I) for p in (
    r"\bhybrid\s+(?:work\w*|model|mode|role|position|setup|arrangement|schedule|format|policy|environment|basis)\b",
    r"\b(?:work\w*|role|position|job)\s+(?:is\s+|will be\s+)?(?:in\s+(?:a\s+)?)?hybrid\b(?!\s+(?:app|mobile|develop|framework))",
    r"\b(?:prac\w*|model\w*|tryb\w*|system\w*|form\w*)\s+hybrydow\w*|\bhybrydow\w*\s+(?:prac|model|tryb)\w*",
    r"\b(?:\d|one|two|three|four|five)(?:\s*-\s*\d)?\s*(?:x\s*)?days?\b[^.\n]{0,30}?\b(?:in|at|from)\s+(?:the\s+|our\s+)?(?:office|site)\b",
    r"\b(?:on-?site|in-office|office-based)\s+(?:work|role|position|presence|days?|attendance)\b",
    r"\b(?:\d|jeden|jeden|dwa|trzy|cztery)\s*(?:dzie[nń]|dni)\b[^.\n]{0,30}?\bbiur\w*",
    r"\bprac\w*\s+(?:stacjonarn\w*|z\s+biura|w\s+biurze)",
)]
_OPTIONAL_RX = re.compile(
    r"\b(?:optional\w*|if you (?:prefer|wish|want|like)|you can (?:also )?work from|not required|no need|"
    r"no office|without (?:any )?office|fully remote\w*|100% remote\w*|or (?:in )?(?:a )?hybrid|możliwoś\w*|mozliwos\w*|opcjonaln\w*|"
    r"jeśli chcesz|jesli chcesz|nie wymag\w*|nie ma obowiązku)\b", re.I)


def office_requirement(text: str) -> str:
    """Sentence of the description that requires office / hybrid presence, or ''."""
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+", text or ""):
        for rx in _OFFICE_RX:
            m = rx.search(sentence)
            if m and not _OPTIONAL_RX.search(sentence):
                return sentence.strip()[:120]
    return ""


# Requirements written only in the text of the offer ("Biegła znajomość języka polskiego", "React Native" under
# "Nasze wymagania"), which the structured language / skill fields of a board often miss.
_FLUENT = r"(?:fluen\w*|native(?!-)|proficien\w*|advanced|excellent|very good|c1|c2|biegł\w*|płynn\w*|bardzo dobr\w*|ojczyst\w*|b2|good|dobr\w*)"
_POLISH = r"(?:(?-i:Polish)\b|(?:język\w* |j )?polsk(?:i|iego|im)\b)"
# the words between the level and the language must not name another language ("fluent English, Polish is a plus")
_GAP = r"(?:(?!english|angielsk|german|niemieck)[^.;\n]){0,40}?"
_POLISH_RX = re.compile(rf"\b{_FLUENT}\b{_GAP}\b{_POLISH}|\b{_POLISH}{_GAP}\b{_FLUENT}\b|"
                        rf"\b{_FLUENT}\b[^.;\n]{{0,30}}?(?:english|angielsk\w*) ?(?:and|&|oraz|i) (?:(?:język\w* |j ?)?polsk(?:i|iego|im)\b|(?-i:Polish)\b)", re.I)
_NICE_RX = re.compile(r"\b(?:nice to have|good to have|a plus|as a plus|advantage\w*|preferred|bonus|optional\w*|is relevant|helpful|welcome\w*|"
                      r"mile widzian\w*|atut\w*|dodatkow\w* plus\w*)", re.I)
_REQ_HEAD_RX = re.compile(r"^\W*(?:wymagane|(?:nasze )?wymagania|oczekujemy|requirements|required\b.{0,30}|must[- ]haves?|"
                          r"what (?:we(?:'re| are)? (?:expect|look\w*)|you(?:'ll)? (?:need|bring)).{0,20}|"
                          r"(?:your )?(?:qualifications|skills)(?: (?:and|&) experience)?)\W*$", re.I)
_OTHER_HEAD_RX = re.compile(r"^\W*(?:mile widziane|nice[- ]to[- ]haves?|good to have|preferred\b.{0,30}|bonus\b.{0,20}|"
                            r"to oferujemy|oferujemy|we offer|what we offer|benefits|o projekcie|about\b.{0,30}|"
                            r"(?:twój )?zakres obowiązków|responsibilities|etapy rekrutacji)\W*$", re.I)
_ENGLISH_C_RX = re.compile(rf"(?:english|angielsk\w*){_GAP.replace('english|angielsk|', '')}\b(c1|c2)\b|"
                           r"\b(c1|c2)\b[^.;\n]{0,15}(?:english|angielsk)", re.I)


def _no_abbr_dots(text: str) -> str:
    """"min. C1", "j. polskiego": the dot of an abbreviation must not end the sentence."""
    return re.sub(r"(?i)\b(min|j|jęz)\.", r"\1", text or "")


def required_lines(text: str) -> list:
    """Lines of the offer's requirements sections (nice-to-have and other sections left out)."""
    out, inside = [], False
    for line in (text or "").split("\n"):
        if _REQ_HEAD_RX.match(line.strip()):
            inside = True
        elif _OTHER_HEAD_RX.match(line.strip()):
            inside = False
        elif inside and line.strip():
            out.append(line.strip())
    return out


def own_level(cfg: dict, code: str) -> str:
    """The candidate's own level, upper case, from config "language_levels", or '' when it is not set."""
    return str((cfg.get("language_levels") or {}).get(code, "")).upper()


def text_requirement(job: Job, cfg: dict) -> str:
    """Hard requirement of the offer text that the candidate does not meet, or ''."""
    text = _no_abbr_dots(job.description)
    if "pl" in {k.lower() for k in cfg.get("required_language_blocklist", {})}:
        for line in text.split("\n"):
            for sentence in re.split(r"(?<=[.!?;])\s+", line):
                if _POLISH_RX.search(sentence) and not _NICE_RX.search(sentence):
                    own = own_level(cfg, "pl")
                    return f"requires {'Polish above ' + own if own else 'fluent Polish'} ('{sentence.strip()[:80]}')"
    for line in required_lines(text):
        tech = _has_any(line, cfg.get("missing_skills_blocklist", []))
        # "React Native or Kotlin", "Flutter lub natywnie": an alternative the candidate does meet
        if tech and not _NICE_RX.search(line) and not re.search(r"\b(?:or|lub|albo)\b", line, re.I):
            return f"requires {tech}, not in your CV"
    return ""


def fit_warnings(job: Job, cfg: dict) -> str:
    """Gaps that don't reject a vacancy but must be shown with it, or ''. Needs config "language_levels": {"en": …}."""
    own = own_level(cfg, "en")
    if not own:
        return ""
    m = _ENGLISH_C_RX.search(_no_abbr_dots(job.description))
    level = next((g for g in m.groups() if g), "") if m else ""
    level = level or next((str(l.get("level", "")) for l in job.languages if str(l.get("code", "")).lower() == "en"
                           and str(l.get("level", "")).lower() in ("c1", "c2") and l.get("type") != "NICE"), "")
    return f"требуют английский {level.upper()} (у тебя {own})" if level.upper() > own else ""


def quick_check(job: Job, cfg: dict) -> str:
    title = job.title
    avoided = avoided_company(job.company, cfg)
    if avoided:
        return f"avoided company: {avoided}"
    if not _has_any(title, cfg.get("title_must_match_any", [])):
        return "title: not target role"
    # "iOS / Android" style titles are fine: only exclude iOS when Android isn't in the title too
    excl = [w for w in cfg.get("title_exclude_any", [])
            if not (w.lower() == "ios" and "android" in title.lower())]  # "iOS / Android" titles
    bad = _has_any(title, excl)
    if bad:
        return f"title contains '{bad}'"
    allowed = [s.lower() for s in cfg.get("seniority_allowed", [])]
    # a level stated in the title wins: SmartRecruiters tags "Senior ..." roles as "associate" / "entry level"
    if job.seniority and allowed and not _has_any(title, allowed):
        # levels like "strong middle", "senior, lead": OK when any allowed word appears in any level
        levels = [s.strip() for s in job.seniority.lower().split(",") if s.strip()]
        if levels and not any(_has_any(l, allowed) for l in levels):
            return f"seniority: {job.seniority}"
    if cfg.get("remote_only") and job.workplace in ("hybrid", "office"):
        return f"work mode: {job.workplace}"
    if job.salary_ranges:  # structured salary already in the listing: no need to load details
        return salary.check(job, cfg)
    return ""


def full_check(job: Job, cfg: dict) -> str:
    # hybrid / office are rejected; an unstated work mode passes — the cover letter then proposes full remote
    if cfg.get("remote_only") and job.workplace in ("hybrid", "office"):
        return f"work mode: {job.workplace}"
    if cfg.get("remote_only"):
        office = office_requirement(job.description)
        if office:
            return f"work mode: office days in description ('{office}')"
    # International boards say where the remote candidate may live ("USA only", "Europe", "Worldwide")
    ok_locations = cfg.get("location_ok_any", [])
    # a bare "Remote" / "Remote job" without a country restricts nothing
    loc_rest = re.sub(r"(?i)\b(remote|job|jobs|fully|full|work from home|wfh|100%|only)\b|[^\w]", "", job.location or "")
    # Discovery vacancies are already checked against the candidate's country by the job-discovery skill, and their
    # "location" is a free-text note about the page ("100% Remote (page header shows Nairobi)"), not a list of allowed regions
    if (job.source != "discovery" and job.location and loc_rest and ok_locations
            and not _has_any(job.location, ok_locations) and not contractor_open(job)):
        return f"location: {job.location[:60]}"
    body = f"{job.title}\n{' '.join(job.skills)}\n{job.description}"
    must = cfg.get("body_must_mention_any", [])
    if must and not _has_any(body, must):
        return f"description doesn't mention {must[0]}"
    block = {k.lower(): [v.lower() for v in vals] for k, vals in cfg.get("required_language_blocklist", {}).items()}
    for lang in job.languages:
        code, level = str(lang.get("code", "")).lower(), str(lang.get("level", "")).lower()
        if lang.get("type") == "NICE":
            continue
        if code in block and level in block[code]:
            return f"requires language {code.upper()} {lang.get('level')}"
    gap = text_requirement(job, cfg)
    if gap:
        return gap
    return salary.check(job, cfg)
