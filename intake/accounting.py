"""Thin client for the accounting API. Standard library only, so it has no extra failure modes.

The API's specification is fixed; this module only translates its envelope
({"success", "data", "error"}) into a Python result.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class ApiResult:
    ok: bool
    status: int
    data: Any = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    error_details: Any = None


class AccountingApi:
    def __init__(self, base_url: str, api_key: str, timeout: float = 10.0):
        self.base_url = base_url
        self.api_key = api_key
        self.timeout = timeout

    def _call(self, method: str, path: str, body: Optional[dict] = None) -> ApiResult:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, method=method)
        request.add_header("X-API-Key", self.api_key)
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as e:  # 4xx/5xx still carry the JSON envelope
            status, raw = e.code, e.read()
        except urllib.error.URLError as e:
            return ApiResult(False, 0, error_code="CONNECTION_ERROR", error_message=str(e.reason))

        try:
            envelope = json.loads(raw)
        except json.JSONDecodeError:
            return ApiResult(False, status, error_code="BAD_RESPONSE", error_message=raw[:200].decode("utf-8", "replace"))

        error = envelope.get("error") or {}
        return ApiResult(
            ok=bool(envelope.get("success")),
            status=status,
            data=envelope.get("data"),
            error_code=error.get("code"),
            error_message=error.get("message"),
            error_details=error.get("details"),
        )

    def health(self) -> ApiResult:
        return self._call("GET", "/health")

    def partners(self) -> list[dict]:
        result = self._call("GET", "/partners")
        if not result.ok:
            raise RuntimeError(f"GET /partners failed: {result.error_code} {result.error_message}")
        return result.data["partners"]

    def tax_codes(self) -> dict[str, float]:
        result = self._call("GET", "/tax-codes")
        if not result.ok:
            raise RuntimeError(f"GET /tax-codes failed: {result.error_code} {result.error_message}")
        return {t["tax_code"]: t["rate"] for t in result.data["tax_codes"]}

    def invoices(self) -> list[dict]:
        result = self._call("GET", "/invoices")
        if not result.ok:
            raise RuntimeError(f"GET /invoices failed: {result.error_code} {result.error_message}")
        return result.data["invoices"]

    def register(self, payload: dict) -> ApiResult:
        return self._call("POST", "/invoices", payload)

    def delete_all(self) -> ApiResult:
        return self._call("DELETE", "/invoices")
