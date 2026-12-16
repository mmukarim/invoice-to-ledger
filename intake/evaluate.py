"""Score the pipeline against hand-read ground truth (expected/expected.json).

This answers "how do you know the AI read it right?" with numbers instead of a feeling.
It scores two things: the fields we send to the API, and the route each invoice took.
"""

from __future__ import annotations

import json
from pathlib import Path

FIELDS = ["partner_code", "invoice_number", "issue_date", "due_date", "subtotal", "tax_amount", "total_amount"]


def evaluate(state: dict, expected_path: Path) -> int:
    expected = {k: v for k, v in json.loads(expected_path.read_text(encoding="utf-8")).items() if not k.startswith("_")}
    field_ok = field_total = route_ok = 0
    rows = []
    for name, exp in expected.items():
        got = state.get(name)
        if not got:
            rows.append((name, "not processed", ""))
            continue
        p = got.get("normalized") or got.get("payload") or {}  # what the model read, before any reviewer edit
        ex = got["extraction"]
        wrong = []
        for f in FIELDS:
            if f not in exp:
                continue
            field_total += 1
            if p.get(f) == exp[f]:
                field_ok += 1
            else:
                wrong.append(f"{f}: got {p.get(f)!r}, expected {exp[f]!r}")
        amounts = [line["amount"] for line in ex["lines"]]
        if "line_amounts" in exp:
            field_total += 1
            if amounts == exp["line_amounts"]:
                field_ok += 1
            else:
                wrong.append(f"line amounts {amounts} != {exp['line_amounts']}")
        if "line_count" in exp:
            field_total += 1
            if len(amounts) == exp["line_count"]:
                field_ok += 1
            else:
                wrong.append(f"{len(amounts)} lines, expected {exp['line_count']}")
        if "line_tax_codes" in exp:
            field_total += 1
            codes = [line["tax_code"] for line in p.get("lines", [])]
            if codes == exp["line_tax_codes"]:
                field_ok += 1
            else:
                wrong.append(f"tax codes {codes} != {exp['line_tax_codes']}")
        # Score the route the checks chose, not what a reviewer did afterwards.
        checked = [h["event"][len("checked: "):] for h in got.get("history", []) if h["event"].startswith("checked: ")]
        status = checked[-1] if checked else got.get("status")
        route_ok += status == exp["status"]
        route = status if status == exp["status"] else f"{status} (expected {exp['status']})"
        rows.append((name, route, "; ".join(wrong) or "all fields correct"))

    for name, route, detail in rows:
        print(f"  {name:16} {route:34} {detail}")
    print(f"\nFields correct: {field_ok}/{field_total}   Routes as expected: {route_ok}/{len(expected)}")
    return 0 if field_ok == field_total and route_ok == len(expected) else 1
