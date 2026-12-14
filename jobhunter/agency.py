"""Direct employer or intermediary? Used to put vacancies from the end customer ahead of agencies / outsourcing / outstaff
(direct employers usually pay more and have no margin on top of the rate).

agency_reason(job, cfg) -> "" for a direct employer (or unknown), else a short reason. Signals, in order:
  1. config "agency_companies" (names; "EPAM" matches "EPAM Systems", same rule as avoid_companies);
  2. config "companies" entries with group "outsourcing" / "consulting" / "agency";
  3. words in the company name (recruitment, staffing, talent, consulting, outsourcing, software house, ...);
  4. phrases in the description ("our client", "on behalf of", "staff augmentation", "dla naszego klienta", ...).
"""
from __future__ import annotations

import re

_NAME_RX = re.compile(
    r"\b(recruit\w*|rekrutac\w*|staffing|headhunt\w*|talent|outsourc\w*|outstaff\w*|software\s*house|consult\w*|agency|"
    r"manpower|randstad|adecco|hays|antal|harvey\s*nash|b2bnetwork)\b", re.I)
_DESC_RX = re.compile(
    r"employer type: agency|\bour client\b(?!s)|\bon behalf of (?:our|a|the) (?:client|customer)|\bfor (?:our|one of our|a) client\b|"
    r"\bthe client (?:is|operates|offers)\b|staff augmentation|\boutstaff\w*|body leasing|\bdla naszego klienta\b|"
    r"\bw imieniu (?:naszego )?klienta\b|\bclient is (?:a|an|the)\b", re.I)
_AGENCY_GROUPS = {"outsourcing", "consulting", "agency"}


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _prefixes(company: str) -> set:
    words = re.findall(r"[a-z0-9]+", (company or "").lower())
    return {"".join(words[:i]) for i in range(1, len(words) + 1)}


def agency_reason(job, cfg: dict) -> str:
    company = getattr(job, "company", "") or ""
    pre = _prefixes(company)
    for name in cfg.get("agency_companies", []):
        if _squash(name) in pre:
            return f"agency list: {name}"
    for c in cfg.get("companies", []):
        if str(c.get("group", "")).lower() in _AGENCY_GROUPS and _squash(c.get("name", "")) in pre:
            return f"company group: {c.get('group')}"
    m = _NAME_RX.search(company)
    if m:
        return f"company name: {m.group(0)}"
    m = _DESC_RX.search((getattr(job, "description", "") or "")[:4000])
    if m:
        return f"description: {m.group(0)[:40]}"
    return ""
