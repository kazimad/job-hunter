"""Salary normalisation: every vacancy range is converted to PLN per hour, B2B-equivalent,
so it can be compared with the desired rate (config "desired_rate").

Conversions (all configurable in config.json → "salary"):
  period:   hour × 1 | day ÷ hours_per_day (8) | month ÷ hours_per_month (168) | year ÷ hours_per_year (2016)
  currency: NBP (National Bank of Poland) table A mid rates, cached for a day in data/rates.json
  contract: UoP / employment gross → B2B-equivalent × uop_to_b2b (1.25): B2B rates are higher because the
            contractor pays own ZUS/taxes and has no paid leave
"""
from __future__ import annotations

import json
import re
import time
from typing import Iterable, List, Optional, Tuple

from .db import ROOT
from .http import get_json

RATES_CACHE = ROOT / "data" / "rates.json"
FALLBACK_RATES = {"PLN": 1.0, "EUR": 4.25, "USD": 3.65, "GBP": 4.9, "CHF": 4.55, "UAH": 0.088, "SEK": 0.39, "CZK": 0.17}
DEFAULTS = {"hours_per_day": 8, "hours_per_month": 168, "hours_per_year": 2016, "uop_to_b2b": 1.25}

_rates: Optional[dict] = None


def rates() -> dict:
    """PLN value of 1 unit of each currency."""
    global _rates
    if _rates is not None:
        return _rates
    try:
        c = json.loads(RATES_CACHE.read_text())
        if time.time() - c.get("ts", 0) < 86400:
            _rates = c["rates"]
            return _rates
    except Exception:
        pass
    try:
        table = get_json("https://api.nbp.pl/api/exchangerates/tables/A?format=json", retries=2)[0]
        r = {x["code"]: float(x["mid"]) for x in table["rates"]}
        r["PLN"] = 1.0
        RATES_CACHE.parent.mkdir(parents=True, exist_ok=True)
        RATES_CACHE.write_text(json.dumps({"ts": time.time(), "date": table.get("effectiveDate"), "rates": r}))
        _rates = r
    except Exception:
        _rates = dict(FALLBACK_RATES)
    return _rates


def _period(p: str) -> str:
    p = (p or "").lower()
    if p.startswith(("h", "godz")):
        return "hour"
    if p.startswith(("d", "dzie")):
        return "day"
    if p.startswith(("y", "a", "rok", "year", "annual")):
        return "year"
    return "month"


def _ctype(t: str) -> str:
    t = (t or "").lower()
    if "b2b" in t or "contract" in t or "freelance" in t:
        return "b2b"
    if any(x in t for x in ("uop", "permanent", "employment", "umowa o prac", "full_time", "full-time")):
        return "uop"
    return t or "unknown"


def make_range(lo, hi, currency: str, period: str, ctype: str = "") -> Optional[dict]:
    try:
        lo = float(lo) if lo not in (None, "", 0) else None
        hi = float(hi) if hi not in (None, "", 0) else None
    except (TypeError, ValueError):
        return None
    if lo is None and hi is None:
        return None
    lo, hi = lo or hi, hi or lo
    per = _period(period)
    # sanity fixes for mislabelled periods (e.g. "90-120 PLN / month" that is clearly an hourly rate)
    if per == "month" and hi < 1000:
        per = "hour"
    elif per == "hour" and hi > 2000:
        per = "month"
    elif per == "year" and hi < 20000:
        per = "month"
    return {"min": lo, "max": hi, "currency": (currency or "PLN").upper(), "period": per, "type": _ctype(ctype)}


def to_pln_hour_b2b(r: dict, cfg: dict) -> Tuple[float, float]:
    s = {**DEFAULTS, **(cfg.get("salary") or {})}
    rate = rates().get(r["currency"].upper())
    if rate is None:
        raise KeyError(r["currency"])
    div = {"hour": 1, "day": s["hours_per_day"], "month": s["hours_per_month"], "year": s["hours_per_year"]}[r["period"]]
    k = rate / div * (s["uop_to_b2b"] if r["type"] == "uop" else 1.0)
    return r["min"] * k, r["max"] * k


def best_rate(ranges: Iterable[dict], cfg: dict) -> Optional[Tuple[float, float]]:
    """Highest B2B-equivalent PLN/h range among the offered contract types."""
    best = None
    for r in ranges or []:
        try:
            lo, hi = to_pln_hour_b2b(r, cfg)
        except Exception:
            continue
        if best is None or hi > best[1]:
            best = (lo, hi)
    return best


# ---- parsing salary text ("20 000 - 25 000 PLN net/month B2B", "do 150 PLN/h", "$120K - $150K") ----
_CUR = r"(PLN|zł|zl|EUR|€|USD|\$|GBP|£|CHF)"
_NUM = r"(\d[\d\s.,]*\d|\d)\s*([kK])?"
_TXT = re.compile(
    rf"(?:{_CUR}\s*)?{_NUM}\s*(?:-|–|—|to|do)\s*(?:{_CUR}\s*)?{_NUM}\s*{_CUR}?"
    rf"|(?:do|up to|max\.?)\s*(?:{_CUR}\s*)?{_NUM}\s*{_CUR}?", re.I)
_SYM = {"zł": "PLN", "zl": "PLN", "€": "EUR", "$": "USD", "£": "GBP"}


def _num(s: str, k: Optional[str]) -> Optional[float]:
    s = s.replace("\xa0", "").replace(" ", "")
    if re.fullmatch(r"\d{1,3}([.,]\d{3})+", s):
        s = re.sub(r"[.,]", "", s)
    s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return v * 1000 if k else v


def parse_text(text: str, default_type: str = "", require_keyword: bool = False) -> List[dict]:
    """Best-effort ranges from free text. Requires a currency to avoid matching random numbers."""
    out = []
    for m in _TXT.finditer(text or ""):
        g = m.groups()
        if g[1] is not None:  # "A - B" form
            curs = [c for c in (g[0], g[3], g[6]) if c]
            lo, hi = _num(g[1], g[2]), _num(g[4], g[5])
        else:
            curs = [c for c in (g[7], g[10]) if c]
            lo, hi = None, _num(g[8], g[9])
        if not curs or hi is None:
            continue
        cur = _SYM.get(curs[0].lower(), curs[0].upper())
        # context words around the number, not crossing into a neighbouring "(...)" or another clause
        tail = re.split(r"[(;\n]", text[m.end():m.end() + 30])[0].lower()
        head = re.split(r"[);\n]", text[max(0, m.start() - 30):m.start()])[-1].lower()
        ctx = head + " " + m.group(0).lower() + " " + tail
        if re.search(r"/\s*h\b|/\s*godz|per hour|hourly|na godzin|an hour", ctx):
            period = "hour"
        elif re.search(r"/\s*d(ay|zień)?\b|per day|daily|dzienn", ctx):
            period = "day"
        elif re.search(r"year|annual|/\s*y\b|rocz|p\.a\.", ctx) or (hi and hi > 100000 and cur in ("USD", "EUR", "GBP")):
            period = "year"
        else:
            period = "month"
        ctype = "b2b" if re.search(r"b2b|contract|freelance", ctx) else \
            "uop" if re.search(r"uop|umowa o prac|brutto|gross|permanent|employment", ctx) else default_type
        if require_keyword and not re.search(
                r"salary|wynagrodzen|stawk|rate|compensation|pay\b|paid|budget|widełk|b2b|uop|brutto|netto|net\b|gross",
                text[max(0, m.start() - 80):m.end() + 30].lower()):
            continue  # a number with a currency in a description is often a bonus/budget, not the salary
        r = make_range(lo, hi, cur, period, ctype)
        if r and r["max"] >= (20 if period == "hour" else 100):
            out.append(r)
    return out


def describe(rng: Optional[Tuple[float, float]]) -> str:
    """Internal unit text stored in job.rate_pln_h (always PLN/h B2B-equivalent); shown to the user via display()."""
    if not rng:
        return ""
    lo, hi = rng
    return f"≈ {lo:.0f}–{hi:.0f} PLN/h B2B" if round(lo) != round(hi) else f"≈ {hi:.0f} PLN/h B2B"


# ---- the job seeker's own units ----
# Internally every rate is PLN per hour, B2B-equivalent. A user from another country sets
# preferences.currency / rate_period / min_rate (e.g. 4500 EUR per month) and sees amounts in those units.

def _div(period: str, cfg: dict) -> float:
    s = {**DEFAULTS, **(cfg.get("salary") or {})}
    return {"hour": 1, "day": s["hours_per_day"], "month": s["hours_per_month"], "year": s["hours_per_year"]}[period]


def user_unit(cfg: dict) -> Tuple[str, str]:
    p = cfg.get("preferences") or {}
    return (p.get("currency") or "PLN").upper(), _period(p.get("rate_period") or "hour")


def min_rate(cfg: dict) -> float:
    """Desired minimum in the internal unit (PLN/h B2B-equivalent); 0 = no salary filter."""
    p = cfg.get("preferences") or {}
    if p.get("min_rate"):
        cur, per = user_unit(cfg)
        try:
            return float(p["min_rate"]) * rates().get(cur, 0) / _div(per, cfg)
        except Exception:
            return 0.0
    return float((cfg.get("desired_rate") or {}).get("min_pln_hour_b2b", 0) or 0)


def to_user(value_pln_h: float, cfg: dict) -> float:
    cur, per = user_unit(cfg)
    r = rates().get(cur) or 1.0
    return value_pln_h * _div(per, cfg) / r


def fmt_user(value_pln_h: float, cfg: dict) -> str:
    cur, per = user_unit(cfg)
    v = to_user(value_pln_h, cfg)
    num = f"{v:,.0f}".replace(",", " ")
    if (cur, per) == ("PLN", "hour"):
        return f"{num} PLN/h"
    return f"{num} {cur}/{ {'hour': 'h', 'day': 'day', 'month': 'month', 'year': 'year'}[per] }"


def display(rate_text: str, cfg: dict = None) -> str:
    """job.rate_pln_h ("≈ 150–180 PLN/h B2B") in the user's units; unchanged for PLN/h users."""
    if cfg is None:
        try:
            from .config import load
            cfg = load()
        except Exception:
            return rate_text or ""
    cur, per = user_unit(cfg)
    if not rate_text or (cur, per) == ("PLN", "hour"):
        return rate_text or ""
    nums = [float(x) for x in re.findall(r"(\d+)\s*(?=[–-]|\s*PLN/h)", rate_text)]
    if not nums:
        return rate_text
    cur_, per_ = fmt_user(nums[-1], cfg).split(" ")[-1], None
    vals = [f"{to_user(n, cfg):,.0f}".replace(",", " ") for n in nums]
    return "≈ " + "–".join(vals) + " " + cur_


def check(job, cfg: dict) -> str:
    """'' if the vacancy can pay the desired rate (or salary is unknown), else a rejection reason."""
    want = cfg.get("desired_rate") or {}
    rmin = min_rate(cfg)
    ranges = list(job.salary_ranges or [])
    if not ranges:
        ranges = parse_text(job.salary) or parse_text(job.description[:8000], require_keyword=True)
        job.salary_ranges = ranges
    best = best_rate(ranges, cfg)
    job.rate_pln_h = describe(best)
    if best is None or not rmin:
        return ""  # no minimum set, or salary not disclosed: keep, recruiters often pay more than they publish
    tolerance = float(want.get("tolerance_pct", 0) or 0) / 100
    if best[1] < rmin * (1 - tolerance):
        return f"salary: up to {fmt_user(best[1], cfg)} < {fmt_user(rmin * (1 - tolerance), cfg)}"
    return ""


def top_rate(job) -> float:
    """Top of the vacancy's range in PLN/h B2B (0 if unknown), parsed from job.rate_pln_h."""
    m = re.findall(r"(\d+)\s*PLN/h", getattr(job, "rate_pln_h", "") or "")
    return float(m[-1]) if m else 0.0


def priority(job, cfg: dict) -> tuple:
    """Sort key: direct employers before agencies; then confirmed >= desired rate, then salary unknown, then slightly
    below; higher rate first."""
    from .agency import agency_reason
    rmin = min_rate(cfg)
    top = top_rate(job)
    group = 0 if top and top >= rmin else 1 if not top else 2
    return (1 if agency_reason(job, cfg) else 0, group, -top)


# ---------------- the rate to ask for in an application ----------------
ASK_BY_LEVEL = {"mid": 0, "senior": 0, "lead": 0}  # PLN/h B2B when the vacancy states no range; set yours in config desired_rate.ask_by_level
_LEAD = r"(?<![a-z])(lead|tech lead|team lead|staff|principal|architect)(?![a-z])"
_SENIOR = r"(?<![a-z])(senior|sr\.?)(?![a-z])"
_MID = r"(?<![a-z])(mid|middle|regular|medior|intermediate)(?![a-z])"


def job_level(job) -> str:
    """'lead' | 'senior' | 'mid' | '' from the title, then from the description (stated level, required years)."""
    title = (job.title or "").lower()
    for level, rx in (("lead", _LEAD), ("senior", _SENIOR), ("mid", _MID)):
        if re.search(rx, title):
            return level
    text = (job.description or "")[:8000].lower()
    if re.search(r"(?<![a-z])(tech lead|team lead|lead (a|the) team|leading (a|the) team|staff engineer|principal engineer)(?![a-z])", text):
        return "lead"
    years = [int(y) for y in re.findall(r"(\d{1,2})\s*\+?\s*(?:-\s*\d+\s*)?(?:years|yrs|lat)", text) if 0 < int(y) < 20]
    if years:
        y = min(years)
        return "lead" if y >= 8 else "senior" if y >= 5 else "mid" if y >= 2 else ""
    if re.search(_SENIOR, text):
        return "senior"
    if re.search(_MID, text):
        return "mid"
    return ""


def ask_rate(job, cfg: dict) -> tuple:
    """(PLN/h B2B to ask for, why). Always the top of the vacancy's range; with no range, by level:
    config desired_rate.ask_by_level. Unclear level -> senior."""
    top = top_rate(job)
    if not top and (job.salary or job.description):
        check(job, {**cfg, "desired_rate": {}})  # fills job.rate_pln_h from the salary text
        top = top_rate(job)
    if top:
        return round(top), "top of the vacancy's range"
    table = {**ASK_BY_LEVEL, **((cfg.get("desired_rate") or {}).get("ask_by_level") or {})}
    level = job_level(job)
    return table[level or "senior"], f"no range; level: {level or 'unclear, taken as senior'}"
