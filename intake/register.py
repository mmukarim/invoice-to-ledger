"""Send payloads to the accounting API and record what happened.

Every action (automatic or by a person) is appended to data/audit.jsonl, so
"who registered this, with which values, and why" can always be answered.
"""

from __future__ import annotations

import json
from typing import Optional

from . import config
from .accounting import AccountingApi, ApiResult
from .pipeline import now

# What each API refusal means for the person at the keyboard.
PLAIN_ERRORS = {
    "PARTNER_NOT_FOUND": "The supplier is not in the accounting system's partner master.",
    "UNKNOWN_TAX_CODE": "A line has a tax code the accounting system does not know (only T10 and T08).",
    "DUE_DATE_BEFORE_ISSUE_DATE": "The due date is earlier than the issue date.",
    "DUPLICATE_INVOICE": "This invoice number is already registered for this supplier. Do not pay it twice.",
    "AMOUNT_MISMATCH": "The accounting system recalculated the totals from the lines and they do not match.",
    "VALIDATION_ERROR": "A field has the wrong format (dates must be YYYY-MM-DD, amounts whole yen).",
    "UNAUTHORIZED": "The API key was refused. Check ACCOUNTING_API_KEY in .env.",
    "CONNECTION_ERROR": "The accounting system is not reachable. Is it running?",
}


def explain(result: ApiResult) -> str:
    plain = PLAIN_ERRORS.get(result.error_code or "", "The accounting system refused it.")
    details = f" Details: {json.dumps(result.error_details, ensure_ascii=False)}" if result.error_details else ""
    return f"{plain} ({result.error_code}: {result.error_message}){details}"


def audit(settings: config.Settings, event: dict) -> None:
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    with open(settings.data_dir / "audit.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), **event}, ensure_ascii=False) + "\n")


def register(settings: config.Settings, api: AccountingApi, file: str, record: dict, actor: str) -> tuple[bool, str]:
    """POST the record's payload. Updates the record in place. Returns (ok, message)."""
    result = api.register(record["payload"])
    if result.ok:
        record["status"] = "registered"
        record["accounting_id"] = result.data["accounting_id"]
        message = f"registered as {result.data['accounting_id']}"
    else:
        record["status"] = "needs_review"
        record.setdefault("issues", []).append(
            {"severity": "review", "code": f"API_{result.error_code}", "message": explain(result)}
        )
        message = explain(result)
    record.setdefault("history", []).append({"at": now(), "event": f"{actor}: {message}"})
    audit(settings, {"file": file, "actor": actor, "action": "register", "ok": result.ok,
                     "result": message, "payload": record["payload"]})
    return result.ok, message


def reject(settings: config.Settings, file: str, record: dict, actor: str, reason: Optional[str]) -> None:
    record["status"] = "rejected"
    record["rejected_reason"] = reason or ""
    record.setdefault("history", []).append({"at": now(), "event": f"{actor}: rejected ({reason})"})
    audit(settings, {"file": file, "actor": actor, "action": "reject", "reason": reason})
