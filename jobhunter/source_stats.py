"""`jh sources`: how each vacancy source performs week by week (new vacancies, passed the filters, applied)."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta


def _week(ts: str) -> str:
    y, w, _ = datetime.fromisoformat(ts[:19]).isocalendar()
    return f"{y}-W{w:02d}"


def report(con, sources=None, weeks: int = 6) -> str:
    since = (datetime.now() - timedelta(weeks=weeks)).strftime("%Y-%m-%d")
    q = "SELECT source, first_seen, status, reason FROM jobs WHERE first_seen >= ?"
    args = [since]
    if sources:
        q += " AND source IN (%s)" % ",".join("?" * len(sources))
        args += list(sources)
    per = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))  # source -> week -> [new, passed, applied]
    why = defaultdict(Counter)
    for src, ts, status, reason in con.execute(q, args):
        if not ts:
            continue
        cell = per[src][_week(ts)]
        cell[0] += 1
        cell[1] += status != "rejected"
        cell[2] += status == "applied"
        if status == "rejected":
            why[src][(reason or "?").split(":")[0][:40]] += 1
    if not per:
        return "No vacancies in the period."
    out = []
    for src in sorted(per):
        out.append(f"\n{src}  (week: new / passed filters / applied)")
        for wk in sorted(per[src]):
            n, p, a = per[src][wk]
            out.append(f"  {wk}: {n} / {p} / {a}")
        top = ", ".join(f"{r} {c}" for r, c in why[src].most_common(3))
        if top:
            out.append(f"  main rejection reasons: {top}")
    return "\n".join(out)
