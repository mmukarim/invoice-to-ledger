"""Turn what the model read into what the accounting API accepts.

Deterministic on purpose: dates, era years, tax codes and supplier matching
are rules, so they live in code that can be tested, not in the prompt.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Optional

# Japanese eras still seen on invoices: year 1 of the era = this Gregorian year.
ERA_START = {"令和": 2019, "平成": 1989}

_ISO = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_SLASH = re.compile(r"^(\d{4})[/.](\d{1,2})[/.](\d{1,2})$")
_KANJI = re.compile(r"^(\d{4})年(\d{1,2})月(\d{1,2})日$")
_ERA = re.compile(r"^(令和|平成)(元|\d{1,2})年(\d{1,2})月(\d{1,2})日$")

RATE_TO_TAX_CODE = {10: "T10", 8: "T08"}


def nfkc(text: str) -> str:
    """Full-width digits and letters to half-width, and remove all whitespace."""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def parse_date(text: Optional[str]) -> Optional[str]:
    """Printed Japanese date -> 'YYYY-MM-DD', or None if it is not a real date."""
    if not text:
        return None
    s = nfkc(text)
    m = _ERA.match(s)
    if m:
        era, year, month, day = m.groups()
        year_num = 1 if year == "元" else int(year)
        y, mo, d = ERA_START[era] + year_num - 1, int(month), int(day)
    else:
        m = _ISO.match(s) or _SLASH.match(s) or _KANJI.match(s)
        if not m:
            return None
        y, mo, d = (int(g) for g in m.groups())
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


# ---- supplier matching -------------------------------------------------------

_COMPANY_FORMS = ["株式会社", "有限会社", "合同会社", "(株)", "(有)", "㈱", "㈲"]


def company_key(name: str) -> str:
    """Name without legal form or spaces: 株式会社山田製作所 -> 山田製作所."""
    s = nfkc(name)
    for form in _COMPANY_FORMS:
        s = s.replace(nfkc(form), "")
    return s


@dataclass
class PartnerMatch:
    partner_code: Optional[str]
    method: str  # "registration_no", "name", "conflict", "none"
    detail: str


def match_partner(name: Optional[str], registration_no: Optional[str], partners: list[dict]) -> PartnerMatch:
    by_reg = None
    if registration_no:
        reg = nfkc(registration_no).upper()
        by_reg = next((p for p in partners if p["registration_no"] == reg), None)

    by_name = None
    if name:
        key = company_key(name)
        for p in partners:
            keys = {company_key(p["name"])} | {company_key(a) for a in p.get("aliases", [])}
            if key in keys:
                by_name = p
                break

    if by_reg and by_name and by_reg["partner_code"] != by_name["partner_code"]:
        return PartnerMatch(None, "conflict",
                            f"registration no. points to {by_reg['name']}, name points to {by_name['name']}")
    if by_reg:
        return PartnerMatch(by_reg["partner_code"], "registration_no", by_reg["name"])
    if by_name:
        return PartnerMatch(by_name["partner_code"], "name", by_name["name"])
    return PartnerMatch(None, "none", f"'{name}' ({registration_no or 'no registration no.'}) is not in the partner master")
