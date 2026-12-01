from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import List, Optional


class NeedsBrowser(Exception):
    """fetch_details() can't load this page unattended (bot protection): the vacancy waits in status
    'needs_details' until an interactive session opens it in the built-in browser."""


@dataclass
class Job:
    source: str              # "justjoin" | "nofluffjobs"
    external_id: str         # slug on the source site
    title: str
    company: str
    url: str                 # public vacancy page
    workplace: str = ""      # "remote" | "hybrid" | "office" | ""
    location: str = ""       # allowed candidate location for remote jobs, e.g. "Worldwide", "Europe", "USA only"
    seniority: str = ""
    salary: str = ""
    salary_ranges: List[dict] = field(default_factory=list)  # [{"min","max","currency","period","type"}], see salary.py
    rate_pln_h: str = ""     # "≈ 150–180 PLN/h B2B", filled by the salary filter
    skills: List[str] = field(default_factory=list)
    nice_skills: List[str] = field(default_factory=list)
    languages: List[dict] = field(default_factory=list)  # [{"code": "pl", "level": "C2"}]
    description: str = ""    # plain text, filled by fetch_details()
    apply_url: str = ""
    apply_email: str = ""
    published_at: str = ""
    details_loaded: bool = False

    @property
    def key(self) -> str:
        return f"{self.source}:{self.external_id}"

    def as_vacancy_text(self) -> str:
        """Full vacancy text handed to cv-creator."""
        parts = [
            f"Title: {self.title}",
            f"Company: {self.company}",
            f"Work mode: {self.workplace or 'not stated'}",
            *([f"Candidate location: {self.location}"] if self.location else []),
            f"Seniority: {self.seniority or 'not stated'}",
        ]
        if self.salary:
            parts.append(f"Salary / contract: {self.salary}" + (f" ({self.rate_pln_h})" if self.rate_pln_h else ""))
        if self.skills:
            parts.append("Must-have skills: " + ", ".join(self.skills))
        if self.nice_skills:
            parts.append("Nice-to-have skills: " + ", ".join(self.nice_skills))
        if self.languages:
            parts.append("Languages: " + ", ".join(f"{l.get('code')} {l.get('level')}" for l in self.languages))
        parts.append(f"Vacancy URL: {self.url}")
        parts.append("")
        parts.append(self.description)
        return "\n".join(parts)


def html_to_text(s: Optional[str]) -> str:
    if not s:
        return ""
    s = re.sub(r"(?s)<!--.*?-->", "", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</li>|</h\d>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "- ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n\n", s)
    return s.strip()
