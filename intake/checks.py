"""Verify an extraction and build the API payload.

Each check returns Issues. Severity decides the route:
  hold   -> cannot be registered as it stands (unknown supplier, duplicate, not an invoice)
  review -> a person must look before it is registered
An invoice with no issues is registered automatically.

The main check is arithmetic done exactly as the API does it (tax per tax
code, rounded down). A misread digit almost never keeps every sum consistent,
so this catches most reading errors without trusting the model at all.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Optional

from .models import InvoiceExtraction
from .normalize import RATE_TO_TAX_CODE, PartnerMatch, match_partner, nfkc, parse_date

OUR_COMPANY = "サンプル商事"
HOLD, REVIEW = "hold", "review"


@dataclass
class Issue:
    severity: str
    code: str
    message: str


@dataclass
class Verdict:
    file: str
    status: str  # "ready", "needs_review", "held"
    issues: list[Issue] = field(default_factory=list)
    payload: Optional[dict] = None  # what will be POSTed; None when it cannot be registered as is
    normalized: Optional[dict] = None  # same shape, always filled (may contain None), for review and scoring
    partner: Optional[PartnerMatch] = None

    def to_dict(self) -> dict:
        return asdict(self)


def verify(
    file: str,
    ex: InvoiceExtraction,
    partners: list[dict],
    registered: set[tuple[str, str]],
    text_layer: str = "",
) -> Verdict:
    """registered: (partner_code, invoice_number) already in the API or earlier in this batch."""
    issues: list[Issue] = []

    def add(severity: str, code: str, message: str) -> None:
        issues.append(Issue(severity, code, message))

    if not ex.is_invoice:
        add(HOLD, "NOT_AN_INVOICE", "The model says this document is not an invoice")
    if ex.currency.upper() != "JPY":
        add(HOLD, "NOT_JPY", f"Currency is {ex.currency}; the accounting system takes JPY only")
    if ex.bill_to and OUR_COMPANY not in nfkc(ex.bill_to):
        add(REVIEW, "WRONG_ADDRESSEE", f"Addressed to '{ex.bill_to}', not to us")

    # --- required fields and dates
    if not ex.invoice_number:
        add(REVIEW, "MISSING_FIELD", "Invoice number not found")
    issue_date = parse_date(ex.issue_date_text)
    due_date = parse_date(ex.due_date_text)
    if not issue_date:
        add(REVIEW, "BAD_DATE", f"Issue date '{ex.issue_date_text}' is not a readable date")
    if not due_date:
        add(REVIEW, "BAD_DATE", f"Due date '{ex.due_date_text}' is not a readable date")
    if issue_date and due_date and due_date < issue_date:
        add(REVIEW, "DUE_BEFORE_ISSUE", f"Due date {due_date} is before issue date {issue_date}")
    if not ex.lines:
        add(REVIEW, "NO_LINES", "No line items found")

    # --- supplier
    partner = match_partner(ex.supplier_name, ex.supplier_registration_no, partners)
    if partner.method == "none":
        add(HOLD, "UNKNOWN_SUPPLIER", partner.detail + ". Add it to the partner master, then re-run.")
    elif partner.method == "conflict":
        add(REVIEW, "SUPPLIER_CONFLICT", partner.detail)
    elif partner.method == "name":
        add(REVIEW, "SUPPLIER_BY_NAME_ONLY", f"Matched {partner.detail} by name; registration no. missing or unknown")

    # --- duplicates
    if partner.partner_code and ex.invoice_number:
        if (partner.partner_code, ex.invoice_number) in registered:
            add(HOLD, "DUPLICATE", f"{ex.invoice_number} from {partner.detail} is already registered or earlier in this batch")

    # --- tax code per line
    single_rate = ex.tax_rows[0].rate if len(ex.tax_rows) == 1 else None
    line_codes: list[Optional[str]] = []
    for i, line in enumerate(ex.lines, 1):
        rate = line.tax_rate if line.tax_rate is not None else single_rate
        code = RATE_TO_TAX_CODE.get(rate) if rate is not None else None
        if code is None:
            add(REVIEW, "TAX_RATE_UNKNOWN", f"Line {i}: cannot tell the tax rate ({rate})")
        line_codes.append(code)

    # --- arithmetic, the way the API recalculates it
    for i, line in enumerate(ex.lines, 1):
        if line.quantity is not None and line.unit_price is not None:
            if line.quantity * line.unit_price != line.amount:
                add(REVIEW, "LINE_MATH", f"Line {i}: {line.quantity} x {line.unit_price} = "
                    f"{line.quantity * line.unit_price}, but amount reads {line.amount}")
    line_sum = sum(line.amount for line in ex.lines)
    if ex.subtotal is not None and ex.subtotal != line_sum:
        add(REVIEW, "SUBTOTAL_MISMATCH", f"Lines add up to {line_sum:,}, printed subtotal is {ex.subtotal:,}")

    base_by_code: dict[str, int] = {}
    for line, code in zip(ex.lines, line_codes):
        if code:
            base_by_code[code] = base_by_code.get(code, 0) + line.amount
    rate_of = {v: k for k, v in RATE_TO_TAX_CODE.items()}
    expected_tax = {code: math.floor(base * rate_of[code] / 100) for code, base in base_by_code.items()}
    printed_tax = {RATE_TO_TAX_CODE.get(row.rate, f"rate {row.rate}"): row.tax_amount for row in ex.tax_rows}
    if printed_tax and printed_tax != expected_tax:
        add(REVIEW, "TAX_MISMATCH", f"Tax recalculated per rate is {expected_tax}, printed is {printed_tax}")
    tax_total = sum(expected_tax.values())
    if ex.total is not None and ex.total != line_sum + tax_total:
        add(REVIEW, "TOTAL_MISMATCH", f"Lines + tax = {line_sum + tax_total:,}, printed total is {ex.total:,}. "
            "If the lines are right, the supplier's invoice is wrong: confirm with the supplier before paying")

    # --- second source: the PDF text layer must contain the numbers we read
    if text_layer:
        layer = nfkc(text_layer)
        numbers = [line.amount for line in ex.lines] + [x for x in (ex.subtotal, ex.total) if x is not None]
        missing = [n for n in numbers if f"{abs(n):,}" not in layer]
        if missing:
            add(REVIEW, "TEXT_LAYER_DISAGREES", f"Amounts not found in the PDF text layer: {missing}")

    # --- things only a person should judge
    for note in ex.handwritten_notes:
        where = f" near {note.near_field}" if note.near_field else ""
        add(REVIEW, "HANDWRITING", f"Handwritten '{note.text}'{where} (model reads it as: {note.meaning}). "
            "Printed values were kept; apply the note yourself if it is valid")
    for name in ex.uncertain_fields:
        add(REVIEW, "LOW_CONFIDENCE", f"Model was unsure about '{name}'")
    for i, line in enumerate(ex.lines, 1):
        if not line.unit:
            add(REVIEW, "MISSING_UNIT", f"Line {i} has no unit; the API needs one ('式' was filled in)")

    normalized = {
        "partner_code": partner.partner_code,
        "invoice_number": ex.invoice_number,
        "issue_date": issue_date,
        "due_date": due_date,
        "currency": "JPY",
        "lines": [
            {
                "description": line.description,
                "quantity": line.quantity,
                "unit": line.unit or "式",
                "unit_price": line.unit_price,
                "amount": line.amount,
                "tax_code": code or "",
            }
            for line, code in zip(ex.lines, line_codes)
        ],
        # Printed figures, never our recalculation: if they are wrong the API refuses
        # them too (AMOUNT_MISMATCH), and a person decides what to pay.
        "subtotal": ex.subtotal if ex.subtotal is not None else line_sum,
        "tax_amount": sum(r.tax_amount for r in ex.tax_rows) if ex.tax_rows else tax_total,
        "total_amount": ex.total if ex.total is not None else line_sum + tax_total,
    }
    registrable = partner.partner_code and issue_date and due_date and ex.invoice_number and ex.lines
    payload = normalized if registrable else None

    if any(i.severity == HOLD for i in issues):
        status = "held"
    elif issues:
        status = "needs_review"
    else:
        status = "ready"
    return Verdict(file, status, issues, payload, normalized, partner)
