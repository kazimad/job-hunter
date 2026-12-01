"""Local approval queue: http://localhost:<port>

For every vacancy with a ready CV you see the job, the generated CV / cover letter,
and three actions:
  "Открыть отклик"  — opens the vacancy's apply page in your browser and the CV folder in Finder;
                      you submit the application yourself.
  "Отправил"        — marks it as applied.
  "Пропустить"      — marks it as skipped.
Nothing is ever submitted automatically.
"""
from __future__ import annotations

import html
import json
import subprocess
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import db, excel, salary

cfg_ref: dict = {}

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#1d2433;--muted:#667085;--line:#e4e7ec;--acc:#2f6fed;--ok:#12805c;--warn:#b54708}
@media (prefers-color-scheme:dark){:root{--bg:#111418;--card:#1a1f26;--fg:#e6e9ef;--muted:#98a2b3;--line:#2b323c;--acc:#6b9bff;--ok:#3ccb8f;--warn:#f79009}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif}
main{max-width:980px;margin:0 auto;padding:24px 16px}h1{font-size:22px;margin:0 0 4px}.sub{color:var(--muted);margin-bottom:20px}
nav a{margin-right:14px;color:var(--acc);text-decoration:none}nav a.on{font-weight:600;text-decoration:underline}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px 18px;margin:14px 0}
.t{font-size:17px;font-weight:600}.m{color:var(--muted);font-size:13px;margin:2px 0 8px}.chips span{display:inline-block;border:1px solid var(--line);border-radius:999px;padding:1px 9px;margin:2px 4px 2px 0;font-size:12px}
.row{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px;align-items:center}
button,.btn{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:8px;padding:6px 12px;cursor:pointer;text-decoration:none}
button.p{background:var(--acc);border-color:var(--acc);color:#fff}button.ok{color:var(--ok)}button.sk{color:var(--muted)}
.cov{font-size:13px;color:var(--ok)}.why{font-size:13px;color:var(--warn)}details{margin-top:8px;font-size:13px}pre{white-space:pre-wrap;font:12px/1.45 ui-monospace,monospace;max-height:320px;overflow:auto}
table{width:100%;border-collapse:collapse;font-size:13px}td{border-top:1px solid var(--line);padding:6px 4px;vertical-align:top}
"""

TABS = [("queue", "Очередь", ("cv_ready",)), ("applied", "Отправлено", ("applied",)),
        ("skipped", "Пропущено", ("skipped",)), ("errors", "Ошибки", ("cv_error", "cv_skipped")),
        ("matched", "Ждут CV", ("matched",)), ("rejected", "Отсеяно", ("rejected",))]


def esc(s) -> str:
    return html.escape(str(s or ""))


def page(tab: str, cv_root: Path) -> str:
    con = db.connect()
    counts = {t: len(db.by_status(con, *st)) for t, _, st in TABS}
    statuses = dict((t, st) for t, _, st in TABS).get(tab, ("cv_ready",))
    rows = db.by_status(con, *statuses)
    if tab in ("queue", "matched"):
        rows = sorted(rows, key=lambda r: salary.priority(db.job_from_row(r), cfg_ref.get("cfg", {})))
    nav = "".join(f'<a class="{"on" if t == tab else ""}" href="/?tab={t}">{label} ({counts[t]})</a>' for t, label, _ in TABS)
    body = []
    if tab == "rejected":
        body.append("<table>" + "".join(
            f'<tr><td><a href="{esc(r["url"])}" target="_blank">{esc(r["title"])}</a></td><td>{esc(r["company"])}</td><td>{esc(r["reason"])}</td></tr>'
            for r in rows) + "</table>")
    else:
        for r in rows:
            body.append(card(r, cv_root))
    if not rows:
        body.append('<p class="sub">Пусто.</p>')
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Job Hunter</title><style>{CSS}</style></head><body><main>
<h1>Job Hunter</h1><div class="sub">Вакансии с готовым CV ждут твоего решения. Отправляешь всегда ты сам.</div>
<nav>{nav}</nav>{''.join(body)}</main>
<script>
async function act(key, action){{
  const r = await fetch('/action', {{method:'POST', headers:{{'Content-Type':'application/json'}}, body: JSON.stringify({{key, action}})}});
  if(!r.ok){{alert(await r.text()); return;}}
  const msg = await r.text();
  if(msg && msg !== 'ok') alert(msg);
  if(action !== 'open') location.reload();
}}
</script></body></html>"""


def card(r, cv_root: Path) -> str:
    job = db.job_from_row(r)
    info = json.loads(r["cv_info"] or "{}")
    k = esc(r["key"])
    files = ""
    folder = Path(r["cv_folder"]) if r["cv_folder"] else None
    if folder and folder.is_dir():
        links = [f'<a class="btn" target="_blank" href="/file?p={urllib.parse.quote(str(f))}">{esc(f.name.split("-")[0])} PDF</a>'
                 for f in sorted(folder.glob("*.pdf"))]
        files = "".join(links)
    mail = ""
    if job.apply_email:
        mail = f'<a class="btn" href="mailto:{esc(job.apply_email)}?subject={urllib.parse.quote("Application: " + job.title)}">Email {esc(job.apply_email)}</a>'
    cov = f'<span class="cov">ATS {esc(info.get("coverage"))}%</span>' if info.get("coverage") else ""
    why = f'<div class="why">{esc(r["reason"])}</div>' if r["reason"] else ""
    if not job.workplace:
        why += '<div class="why">Формат работы не указан — в cover letter предложен полный remote</div>'
    emb = f'<div class="m">Приукрашено: {esc(info.get("embellishments"))}</div>' if info.get("embellishments") else ""
    actions = ""
    if r["status"] == "cv_ready":
        actions = (f'<button class="p" onclick="act(\'{k}\',\'open\')">Открыть отклик</button>'
                   f'<button class="ok" onclick="act(\'{k}\',\'applied\')">✓ Отправил</button>'
                   f'<button class="sk" onclick="act(\'{k}\',\'skipped\')">Пропустить</button>')
    elif r["status"] in ("cv_error", "cv_skipped", "skipped"):
        actions = f'<button onclick="act(\'{k}\',\'retry\')">Повторить генерацию CV</button>'
    chips = "".join(f"<span>{esc(s)}</span>" for s in job.skills[:12])
    return f"""<div class="card"><div class="t"><a href="{esc(job.url)}" target="_blank">{esc(job.title)}</a></div>
<div class="m">{esc(job.company)} · {esc(job.source)} · {esc(job.workplace)} · {esc(job.seniority)} · {esc(job.salary)} <b>{esc(salary.display(job.rate_pln_h))}</b></div>
<div class="chips">{chips}</div>{why}{emb}
<div class="row">{actions}{files}{mail}{cov}</div>
<details><summary>Текст вакансии</summary><pre>{esc(job.description)}</pre></details></div>"""


def serve(cfg: dict) -> None:
    cfg_ref["cfg"] = cfg
    port = int(cfg.get("review_port", 8765))
    cv_root = Path(cfg.get("cv_output_dir", "~/Job Hunter/CVs")).expanduser().resolve()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code: int, body: bytes, ctype: str = "text/html; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urllib.parse.urlparse(self.path)
            q = urllib.parse.parse_qs(u.query)
            if u.path == "/":
                return self._send(200, page(q.get("tab", ["queue"])[0], cv_root).encode())
            if u.path == "/file":
                p = Path(q.get("p", [""])[0]).resolve()
                if cv_root not in p.parents or not p.is_file():
                    return self._send(404, b"not found", "text/plain")
                ctype = "application/pdf" if p.suffix == ".pdf" else "application/octet-stream"
                return self._send(200, p.read_bytes(), ctype)
            self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/action":
                return self._send(404, b"not found", "text/plain")
            # only accept same-origin requests from this page
            origin = self.headers.get("Origin", "")
            if origin and not origin.startswith((f"http://localhost:{port}", f"http://127.0.0.1:{port}")):
                return self._send(403, b"forbidden", "text/plain")
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            con = db.connect()
            row = db.get(con, data.get("key", ""))
            if not row:
                return self._send(404, b"unknown job", "text/plain")
            action = data.get("action")
            if action == "open":
                job = db.job_from_row(row)
                target = job.apply_url or job.url
                if target.startswith(("http://", "https://")):
                    subprocess.run(["open", target], check=False)
                if row["cv_folder"] and Path(row["cv_folder"]).is_dir():
                    subprocess.run(["open", row["cv_folder"]], check=False)
            elif action in ("applied", "skipped"):
                db.set_status(con, row["key"], action)
                err = excel.sync(cfg)
                if err:
                    return self._send(200, err.encode(), "text/plain; charset=utf-8")
            elif action == "retry":
                db.set_status(con, row["key"], "matched")
            else:
                return self._send(400, b"bad action", "text/plain")
            self._send(200, b"ok", "text/plain")

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    url = f"http://localhost:{port}"
    print(f"Review queue: {url}  (Ctrl+C to stop)")
    subprocess.run(["open", url], check=False)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
