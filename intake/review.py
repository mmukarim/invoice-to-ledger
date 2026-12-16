"""Command-line review for invoices a person must look at.

The reviewer sees why the invoice was stopped, can open the original file,
correct a field, then approve (register) or reject it. Every edit is kept in
the invoice's history and in data/audit.jsonl with the old and new value.
"""

from __future__ import annotations

import copy
import getpass
import subprocess
import sys

from . import config
from .accounting import AccountingApi
from .pipeline import load_state, now, save_state
from .register import audit, register, reject

HEADER_FIELDS = ["partner_code", "invoice_number", "issue_date", "due_date", "subtotal", "tax_amount", "total_amount"]
INT_FIELDS = {"subtotal", "tax_amount", "total_amount", "quantity", "unit_price", "amount"}
LINE_FIELDS = ["description", "quantity", "unit", "unit_price", "amount", "tax_code"]

HELP = """  a  approve and register        e  edit a field, e.g.  e due_date 2026-03-15
  o  open the invoice file        e line 2 amount 6800
  r  reject, e.g.  r duplicate of invoice_01               s  skip    q  quit"""


def show(name: str, record: dict) -> None:
    p = record.get("payload") or record.get("normalized") or {}
    print("\n" + "=" * 78)
    print(f"{name}   status: {record['status'].upper()}")
    partner = record.get("partner") or {}
    print(f"  supplier       {record['extraction'].get('supplier_name')}  -> {partner.get('partner_code')} ({partner.get('method')})")
    for f in HEADER_FIELDS[1:]:
        value = p.get(f)
        print(f"  {f:14} {value:,}" if isinstance(value, int) else f"  {f:14} {value}")
    print("  lines:")
    for i, line in enumerate(p.get("lines", []), 1):
        q = "" if line["quantity"] is None else f"{line['quantity']} x {line['unit_price']:,} "
        print(f"   {i:>2}. {line['description'][:28]:28} {q:>16}{line['unit']:4} {line['amount']:>11,}  {line['tax_code']}")
    print("  why it stopped:")
    for issue in record.get("issues", []):
        print(f"   - [{issue['severity']}] {issue['code']}: {issue['message']}")


def open_file(settings: config.Settings, name: str) -> None:
    path = settings.invoice_dir / name
    opener = {"darwin": "open", "win32": "start"}.get(sys.platform, "xdg-open")
    try:
        subprocess.run([opener, str(path)], check=False)
    except FileNotFoundError:
        print(f"  Open it yourself: {path}")


def edit(settings: config.Settings, name: str, record: dict, args: list[str], reviewer: str) -> None:
    # Edit a copy: "normalized" keeps what the model read, for evaluation and audit.
    p = record.get("payload") or copy.deepcopy(record.get("normalized"))
    if p is None:
        print("  Nothing to edit.")
        return
    try:
        if args[0] == "line":
            index, field, raw = int(args[1]) - 1, args[2], " ".join(args[3:])
            if field not in LINE_FIELDS:
                raise ValueError(f"line field must be one of {LINE_FIELDS}")
            target, label = p["lines"][index], f"line {index + 1} {field}"
        else:
            field, raw = args[0], " ".join(args[1:])
            if field not in HEADER_FIELDS:
                raise ValueError(f"field must be one of {HEADER_FIELDS}")
            target, label = p, field
        value = None if raw.lower() == "null" else int(raw.replace(",", "")) if field in INT_FIELDS else raw
    except (IndexError, ValueError) as e:
        print(f"  Could not edit: {e}")
        return
    old = target.get(field)
    target[field] = value
    record["payload"] = p  # an edited record becomes registrable once the reviewer says so
    record.setdefault("history", []).append({"at": now(), "event": f"{reviewer}: {label} {old!r} -> {value!r}"})
    audit(settings, {"file": name, "actor": reviewer, "action": "edit", "field": label, "old": old, "new": value})
    print(f"  {label}: {old!r} -> {value!r}")


def review(settings: config.Settings) -> int:
    if not sys.stdin.isatty():
        print("Review needs an interactive terminal. Run: ./run.sh review")
        return 0
    state = load_state(settings)
    queue = [n for n, r in sorted(state.items(), key=lambda kv: (kv[1]["status"] != "needs_review", kv[0]))
             if r["status"] in ("needs_review", "held")]
    if not queue:
        print("Nothing to review.")
        return 0

    api = AccountingApi(settings.api_url, settings.api_key)
    reviewer = getpass.getuser()
    print(f"{len(queue)} invoices need a person. Reviewer: {reviewer}")
    for name in queue:
        record = state[name]
        show(name, record)
        while True:
            print(HELP)
            try:
                answer = input(f"{name}> ").strip()
            except EOFError:
                answer = "q"
            if not answer:
                continue
            cmd, *args = answer.split()
            if cmd == "q":
                save_state(settings, state)
                return 0
            if cmd == "s":
                break
            if cmd == "o":
                open_file(settings, name)
            elif cmd == "e":
                edit(settings, name, record, args, reviewer)
                save_state(settings, state)
            elif cmd == "r":
                reason = " ".join(args) or input("  reason: ").strip()
                reject(settings, name, record, reviewer, reason)
                save_state(settings, state)
                print("  rejected; it will not be registered")
                break
            elif cmd == "a":
                if not record.get("payload"):
                    print("  Cannot register yet: fill in the missing fields (e.g. partner_code) first.")
                    continue
                ok, message = register(settings, api, name, record, actor=reviewer)
                save_state(settings, state)
                print(f"  {'OK' if ok else 'REFUSED'}: {message}")
                if ok:
                    break
            else:
                print("  unknown command")
    print("\nReview queue finished.")
    return 0
