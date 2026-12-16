"""A small local review screen: the invoice image beside its editable fields.

Standard library only (http.server), so it adds no dependency and starts with
the same one command. It reuses the command-line review's edit, register and
reject functions, so both screens record the same history and audit log.
Local use only: no login, bound to 127.0.0.1.
"""

from __future__ import annotations

import getpass
import html
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pymupdf

from . import config
from .accounting import AccountingApi
from .pipeline import load_state, save_state
from .register import register, reject
from .review import HEADER_FIELDS, LINE_FIELDS, edit

PORT = 8765
STATUS_COLOUR = {"registered": "#1a7f37", "needs_review": "#b26b00", "held": "#b42318", "rejected": "#666"}

CSS = """
body{font-family:-apple-system,'Hiragino Sans','Noto Sans JP',sans-serif;margin:0;color:#1d1d1f}
header{padding:12px 20px;border-bottom:1px solid #ddd}a{color:#0a58ca}
main{display:flex;gap:20px;padding:16px 20px}.doc{flex:1 1 50%;max-height:88vh;overflow:auto;border:1px solid #ddd}
.doc img{width:100%;display:block}.form{flex:1 1 50%}table{border-collapse:collapse;width:100%}
td,th{border-bottom:1px solid #eee;padding:4px 6px;text-align:left;font-size:14px}input{font:inherit;width:100%;box-sizing:border-box}
.num input{text-align:right}.issue{background:#fff7e6;border-left:4px solid #b26b00;padding:6px 10px;margin:6px 0;font-size:14px}
.hold{background:#fdecea;border-color:#b42318}.msg{padding:8px 12px;background:#eef6ff;margin:8px 0}
button{font:inherit;padding:8px 16px;margin-right:8px;cursor:pointer}.badge{color:#fff;padding:2px 8px;border-radius:10px;font-size:13px}
"""


def page(title: str, body: str) -> bytes:
    return (f"<!doctype html><meta charset=utf-8><title>{html.escape(title)}</title>"
            f"<style>{CSS}</style><header><a href='/'>Invoice review</a> / {html.escape(title)}</header>{body}").encode()


def badge(status: str) -> str:
    return f"<span class=badge style='background:{STATUS_COLOUR.get(status, '#666')}'>{status}</span>"


class Handler(BaseHTTPRequestHandler):
    settings: config.Settings
    api: AccountingApi
    reviewer = getpass.getuser()

    def log_message(self, *args):  # keep the terminal quiet
        pass

    def _send(self, body: bytes, content_type: str = "text/html; charset=utf-8", status: int = 200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, location: str):
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    # ---- GET
    def do_GET(self):
        path = urllib.parse.urlparse(self.path)
        parts = [urllib.parse.unquote(p) for p in path.path.strip("/").split("/")]
        if path.path == "/":
            return self._send(self.index())
        if parts[0] == "invoice" and len(parts) == 2:
            message = urllib.parse.parse_qs(path.query).get("msg", [""])[0]
            return self._send(self.detail(parts[1], message))
        if parts[0] == "image" and len(parts) == 3:
            return self.image(parts[1], int(parts[2]))
        self._send(b"not found", "text/plain", 404)

    def index(self) -> bytes:
        state = load_state(self.settings)
        order = {"needs_review": 0, "held": 1, "registered": 2, "rejected": 3}
        rows = []
        for name, r in sorted(state.items(), key=lambda kv: (order.get(kv[1]["status"], 9), kv[0])):
            p = r.get("payload") or r.get("normalized") or {}
            reasons = ", ".join(i["code"] for i in r.get("issues", []))
            rows.append(f"<tr><td><a href='/invoice/{urllib.parse.quote(name)}'>{html.escape(name)}</a></td>"
                        f"<td>{badge(r['status'])}</td><td>{html.escape(r.get('accounting_id', ''))}</td>"
                        f"<td>{html.escape(str(r['extraction'].get('supplier_name')))}</td>"
                        f"<td>{html.escape(str(p.get('invoice_number')))}</td>"
                        f"<td style='text-align:right'>{(p.get('total_amount') or 0):,}</td><td>{html.escape(reasons)}</td></tr>")
        table = ("<table><tr><th>File</th><th>Status</th><th>Accounting ID</th><th>Supplier</th>"
                 "<th>Invoice no.</th><th>Total (JPY)</th><th>Why stopped</th></tr>" + "".join(rows) + "</table>")
        return page("All invoices", f"<main style='display:block'>{table}</main>")

    def detail(self, name: str, message: str) -> bytes:
        state = load_state(self.settings)
        r = state.get(name)
        if not r:
            return page(name, "<main>Unknown invoice</main>")
        p = r.get("payload") or r.get("normalized") or {}
        pages = self.page_count(name)
        images = "".join(f"<img src='/image/{urllib.parse.quote(name)}/{i}'>" for i in range(pages))
        editable = r["status"] in ("needs_review", "held")
        ro = "" if editable else " readonly"

        def field(key: str, value, num: bool = False) -> str:
            v = "" if value is None else html.escape(str(value))
            return f"<td class={'num' if num else ''}><input name='{key}' value='{v}'{ro}></td>"

        head = "".join(f"<tr><th>{f}</th>{field(f, p.get(f), f.endswith('amount') or f == 'subtotal')}</tr>"
                       for f in HEADER_FIELDS)
        lines = "".join("<tr>" + "".join(field(f"line.{i}.{f}", line.get(f), f in ('quantity', 'unit_price', 'amount'))
                                         for f in LINE_FIELDS) + "</tr>"
                        for i, line in enumerate(p.get("lines", []), 1))
        issues = "".join(f"<div class='issue {i['severity']}'><b>{html.escape(i['code'])}</b>: {html.escape(i['message'])}</div>"
                         for i in r.get("issues", []))
        history = "".join(f"<li>{html.escape(h['at'])} {html.escape(h['event'])}</li>" for h in r.get("history", []))
        buttons = ("<p><button name=action value=approve>Save and register</button>"
                   "<button name=action value=save>Save only</button>"
                   "<input name=reason placeholder='reason, if rejecting' style='width:220px'> "
                   "<button name=action value=reject>Reject</button></p>") if editable else ""
        body = (f"<main><div class=doc>{images}</div><div class=form>"
                f"<h2>{html.escape(name)} {badge(r['status'])} {html.escape(r.get('accounting_id', ''))}</h2>"
                + (f"<div class=msg>{html.escape(message)}</div>" if message else "")
                + f"<p>Supplier on invoice: {html.escape(str(r['extraction'].get('supplier_name')))} "
                f"({html.escape(str(r['extraction'].get('supplier_registration_no')))})</p>{issues}"
                f"<form method=post action='/invoice/{urllib.parse.quote(name)}'><table>{head}</table><h3>Lines</h3>"
                f"<table><tr>{''.join(f'<th>{f}</th>' for f in LINE_FIELDS)}</tr>{lines}</table>{buttons}</form>"
                f"<h3>History</h3><ul>{history}</ul></div></main>")
        return page(name, body)

    def page_count(self, name: str) -> int:
        path = self.settings.invoice_dir / name
        if path.suffix.lower() != ".pdf":
            return 1
        with pymupdf.open(path) as pdf:
            return pdf.page_count

    def image(self, name: str, index: int):
        path = self.settings.invoice_dir / name
        if path.parent != self.settings.invoice_dir or not path.exists():
            return self._send(b"not found", "text/plain", 404)
        if path.suffix.lower() == ".pdf":
            with pymupdf.open(path) as pdf:
                return self._send(pdf[index].get_pixmap(dpi=110).tobytes("png"), "image/png")
        mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
        self._send(path.read_bytes(), mime)

    # ---- POST: save edits, then approve or reject
    def do_POST(self):
        name = urllib.parse.unquote(self.path.strip("/").split("/", 1)[1])
        length = int(self.headers.get("Content-Length") or 0)
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(length).decode(), keep_blank_values=True).items()}
        state = load_state(self.settings)
        r = state.get(name)
        if not r or r["status"] not in ("needs_review", "held"):
            return self._redirect(f"/invoice/{urllib.parse.quote(name)}")

        p = r.get("payload") or r.get("normalized") or {}
        changed = 0
        for key, raw in form.items():
            if key in HEADER_FIELDS:
                current, args = p.get(key), [key, raw or "null"]
            elif key.startswith("line."):
                _, i, f = key.split(".")
                current, args = p["lines"][int(i) - 1].get(f), ["line", i, f, raw or "null"]
            else:
                continue
            if ("" if current is None else str(current)) != raw.strip():
                edit(self.settings, name, r, args, self.reviewer)
                changed += 1

        action = form.get("action")
        message = f"Saved {changed} change(s)."
        if action == "approve":
            if not r.get("payload"):
                message += " Cannot register: required fields are missing."
            else:
                ok, result = register(self.settings, self.api, name, r, actor=self.reviewer)
                message += (" Registered: " if ok else " Refused by the accounting system: ") + result
        elif action == "reject":
            reject(self.settings, name, r, self.reviewer, form.get("reason", ""))
            message += " Rejected."
        save_state(self.settings, state)
        self._redirect(f"/invoice/{urllib.parse.quote(name)}?msg={urllib.parse.quote(message)}")


def serve(settings: config.Settings) -> int:
    Handler.settings = settings
    Handler.api = AccountingApi(settings.api_url, settings.api_key)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"Review screen: http://localhost:{PORT}   (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
