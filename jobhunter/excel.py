"""Excel tracker on the Desktop: one row per vacancy you got a CV for.

Columns A–M are filled by the system and refreshed on every sync.
Columns N–O ("Результат", "Заметки") are yours: the system never overwrites them.
Rows are matched by the hidden "Key" column, so sorting/filtering in Excel is safe.
If Excel has the file open (lock file "~$..."), the sync is postponed to the next run.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from . import db, salary

SHEET = "Отклики"
STATS = "Статистика"
COLUMNS = [  # (header, width)
    ("№", 5), ("Дата", 11), ("Компания", 24), ("Должность", 38), ("Сайт", 12), ("Формат", 9),
    ("Зарплата", 26), ("Вакансия", 12), ("Отклик", 12), ("Папка CV", 12), ("ATS %", 7),
    ("Статус", 13), ("Дата отклика", 12), ("Результат", 16), ("Заметки", 40), ("Key", 10),
]
COL = {h: i + 1 for i, (h, _) in enumerate(COLUMNS)}
MANUAL = ("Результат", "Заметки")
RESULTS = ["Нет ответа", "Отказ", "HR-интервью", "Тех. интервью", "Тестовое", "Финал", "Оффер", "Принял оффер", "Отказался"]
STATUS_RU = {"cv_ready": "CV готово", "applied": "Отправлено", "skipped": "Пропущено"}
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
MANUAL_FILL = PatternFill("solid", fgColor="FFF2CC")


def _path(cfg: dict) -> Path:
    return Path(cfg["excel_file"]).expanduser()


def is_locked(cfg: dict) -> bool:
    p = _path(cfg)
    return (p.parent / ("~$" + p.name)).exists()


def _new_workbook() -> Workbook:
    wb = Workbook()
    ws = wb.active
    ws.title = SHEET
    for i, (h, w) in enumerate(COLUMNS, 1):
        c = ws.cell(row=1, column=i, value=h)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = MANUAL_FILL if h in MANUAL else HEADER_FILL
        if h in MANUAL:
            c.font = Font(bold=True, color="7F6000")
        c.alignment = Alignment(vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.column_dimensions[get_column_letter(COL["Key"])].hidden = True
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}1"

    res = get_column_letter(COL["Результат"])
    dv = DataValidation(type="list", formula1='"' + ",".join(RESULTS) + '"', allow_blank=True)
    dv.add(f"{res}2:{res}5000")
    ws.add_data_validation(dv)
    for value, color in [("Оффер", "C6EFCE"), ("Принял оффер", "C6EFCE"), ("Отказ", "FFC7CE"),
                         ("HR-интервью", "DDEBF7"), ("Тех. интервью", "DDEBF7"), ("Тестовое", "DDEBF7"), ("Финал", "DDEBF7")]:
        ws.conditional_formatting.add(f"{res}2:{res}5000",
                                      CellIsRule(operator="equal", formula=[f'"{value}"'], fill=PatternFill("solid", fgColor=color)))

    st = wb.create_sheet(STATS)
    st.column_dimensions["A"].width = 26
    st.column_dimensions["B"].width = 10
    st["A1"], st["B1"] = "Показатель", "Кол-во"
    for c in (st["A1"], st["B1"]):
        c.font = Font(bold=True, color="FFFFFF"); c.fill = HEADER_FILL
    s = f"'{SHEET}'!"
    stat_col = get_column_letter(COL["Статус"])
    rows = [("Всего CV сделано", f"=COUNTA({s}{get_column_letter(COL['Key'])}2:{get_column_letter(COL['Key'])}5000)"),
            ("Отправлено", f'=COUNTIF({s}{stat_col}2:{stat_col}5000,"Отправлено")'),
            ("Ждёт решения (CV готово)", f'=COUNTIF({s}{stat_col}2:{stat_col}5000,"CV готово")'),
            ("Пропущено", f'=COUNTIF({s}{stat_col}2:{stat_col}5000,"Пропущено")'),
            ("", None)]
    rows += [(r, f'=COUNTIF({s}{res}2:{res}5000,"{r}")') for r in RESULTS]
    rows += [("", None),
             # B9..B15 = HR-интервью .. Отказался (all reached at least one interview); B13..B15 = got an offer
             ("Отклик → интервью, %", '=IFERROR(ROUND(SUM(B9:B15)/B3*100,1),0)'),
             ("Отклик → оффер, %", '=IFERROR(ROUND(SUM(B13:B15)/B3*100,1),0)')]
    for i, (label, formula) in enumerate(rows, 2):
        st.cell(row=i, column=1, value=label)
        if formula:
            st.cell(row=i, column=2, value=formula)
    return wb


def _row_values(row, legacy: Dict[str, str]) -> dict:
    job = db.job_from_row(row)
    info = json.loads(row["cv_info"] or "{}")
    note_prev = legacy.get(job.company.strip().lower())
    return {
        "Дата": (row["first_seen"] or "")[:10],
        "Компания": job.company,
        "Должность": job.title,
        "Сайт": job.source,
        "Формат": job.workplace or "не указан",
        "Зарплата": " ".join(x for x in [job.salary, f"({salary.display(job.rate_pln_h)})" if job.rate_pln_h else ""] if x),
        "Вакансия": job.url,
        "Отклик": job.apply_url or job.url,
        "Папка CV": row["cv_folder"] or "",
        "ATS %": info.get("coverage"),
        "Статус": STATUS_RU.get(row["status"], row["status"]),
        "Дата отклика": (json.loads(row["cv_info"] or "{}").get("applied_date") or None) if job.source == "history"
                        else ((row["updated_at"] or "")[:10] if row["status"] == "applied" else None),
        "Key": row["key"],
        "_prev": note_prev,
    }


def _apply_reply(ws, r: int, key: str, reply, mail_state: dict) -> None:
    """Latest employer reply → «Результат» (unless you changed it yourself) and a dated line in «Заметки»."""
    from .replies import CATEGORY_RU, RESULT_RU
    set_by_system = mail_state.setdefault("excel_results", {})
    res_cell = ws.cell(row=r, column=COL["Результат"])
    new_res = RESULT_RU.get(reply["category"])
    if new_res and (not res_cell.value or res_cell.value == set_by_system.get(key)):
        res_cell.value = new_res
        set_by_system[key] = new_res
    note = f"📧 {str(reply['received'])[:10]} {CATEGORY_RU.get(reply['category'], reply['category'])}: {reply['summary']}"
    if reply["next_step"]:
        note += f" → {reply['next_step']}"
    notes = ws.cell(row=r, column=COL["Заметки"])
    if note not in str(notes.value or ""):
        notes.value = (str(notes.value) + "\n" if notes.value else "") + note
        notes.alignment = Alignment(wrap_text=True, vertical="top")


def _set_link(cell, url: str, label: str) -> None:
    if not url:
        cell.value = None
        return
    target = url if url.startswith("http") else "file://" + url.replace(" ", "%20")
    cell.value = label
    cell.hyperlink = target
    cell.font = Font(color="0563C1", underline="single")


_legacy_cache: Optional[List[dict]] = None


def legacy_applications(cfg: dict) -> List[dict]:
    """Applications from your manual tracking sheets (config "legacy_tracking_sheets").

    Columns are found by header name (company / title / work type / status). Any column whose header
    mentions a password is never read.
    """
    global _legacy_cache
    if _legacy_cache is not None:
        return _legacy_cache
    paths = list(cfg.get("legacy_tracking_sheets") or [])
    if cfg.get("legacy_tracking_sheet"):
        paths.append(cfg["legacy_tracking_sheet"])
    out: List[dict] = []
    for p in dict.fromkeys(paths):
        path = Path(p).expanduser()
        if not path.exists():
            continue
        try:
            ws = load_workbook(path, read_only=True).active
            rows = ws.iter_rows(values_only=True)
            header = [str(h or "").strip().lower() for h in next(rows)]

            def col(*names):
                for i, h in enumerate(header):
                    if "password" in h or "парол" in h:
                        continue
                    if any(n in h for n in names):
                        return i
                return None
            ci, ti, wi, si = col("company"), col("title", "tittle"), col("work type", "location"), col("status")
            if ci is None or ti is None:
                continue
            for r in rows:
                if not r or ci >= len(r) or not r[ci] or not r[ti]:
                    continue
                out.append({"company": str(r[ci]).strip(), "title": str(r[ti]).strip(),
                            "work": str(r[wi]).strip() if wi is not None and r[wi] else "",
                            "status": str(r[si]).strip() if si is not None and r[si] else "applied"})
        except Exception:
            continue
    _legacy_cache = out
    return out


def legacy_companies(cfg: dict) -> Dict[str, str]:
    """Company (lowercase) -> short note about the earlier application."""
    return {a["company"].lower(): f"Раньше: {a['title']} ({a['work']}) — {a['status']}" for a in legacy_applications(cfg)}


def sync(cfg: dict) -> Optional[str]:
    """Write DB state into the Excel file. Returns an error string or None."""
    p = _path(cfg)
    if is_locked(cfg):
        return "Excel-файл открыт — таблица обновится при следующем запуске (или закрой Excel и запусти ./jh excel)"
    p.parent.mkdir(parents=True, exist_ok=True)
    wb = load_workbook(p) if p.exists() else _new_workbook()
    ws = wb[SHEET]

    existing: Dict[str, int] = {}
    for r in range(2, ws.max_row + 1):
        k = ws.cell(row=r, column=COL["Key"]).value
        if k:
            existing[k] = r

    con = db.connect()
    rows = list(reversed(db.by_status(con, "cv_ready", "applied", "skipped")))  # oldest first
    legacy = legacy_companies(cfg)
    from .replies import latest_by_job, state as mail_state_load
    replies_by_job = latest_by_job(con)
    mail_state = mail_state_load()
    next_row = max([ws.max_row] + list(existing.values())) + 1
    if ws.max_row == 1:
        next_row = 2
    for row in rows:
        v = _row_values(row, legacy)
        r = existing.get(row["key"])
        is_new = r is None
        if is_new:
            r = next_row
            next_row += 1
            ws.cell(row=r, column=COL["№"], value=r - 1)
        for h in ("Дата", "Компания", "Должность", "Сайт", "Формат", "Зарплата", "ATS %", "Статус", "Key"):
            ws.cell(row=r, column=COL[h], value=v[h])
        if v["Дата отклика"] and not ws.cell(row=r, column=COL["Дата отклика"]).value:
            ws.cell(row=r, column=COL["Дата отклика"], value=v["Дата отклика"])
        _set_link(ws.cell(row=r, column=COL["Вакансия"]), v["Вакансия"], "открыть")
        _set_link(ws.cell(row=r, column=COL["Отклик"]), v["Отклик"], "открыть")
        _set_link(ws.cell(row=r, column=COL["Папка CV"]), v["Папка CV"], "папка")
        if is_new:
            for h in MANUAL:
                ws.cell(row=r, column=COL[h]).fill = MANUAL_FILL
            if v["_prev"]:
                ws.cell(row=r, column=COL["Заметки"], value=v["_prev"])
        if row["source"] == "history" and "REJECTED" in (row["reason"] or "").upper():
            res = ws.cell(row=r, column=COL["Результат"])
            if not res.value:
                res.value = "Отказ"
        reply = replies_by_job.get(row["key"])
        if reply:
            _apply_reply(ws, r, row["key"], reply, mail_state)
    from .replies import save_state
    save_state(mail_state)
    try:
        wb.save(p)
    except PermissionError:
        return "Не удалось записать Excel-файл (он открыт?)"
    return None
