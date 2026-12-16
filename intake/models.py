"""What the LLM must return. Kept close to the printed invoice, not to the API.

The model copies what it sees. Turning that into an API payload (dates, tax
codes, partner codes) is done later in plain code, where it can be tested.
"""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class Line(BaseModel):
    description: str = Field(description="品名・摘要, copied exactly, in Japanese")
    quantity: Optional[int] = Field(None, description="数量; null when the cell is blank")
    unit: Optional[str] = Field(None, description="単位, e.g. 個, 式, 箱; null when blank")
    unit_price: Optional[int] = Field(None, description="単価 in yen; null when blank")
    amount: int = Field(description="金額 in yen. A leading △ or ▲ or - means negative: return a negative integer")
    tax_rate: Optional[int] = Field(None, description="税率 printed on this line as a percent (8 or 10); null if the line has no rate column")


class TaxRow(BaseModel):
    rate: int = Field(description="Tax rate in percent, from 消費税 N%")
    taxable_amount: Optional[int] = Field(None, description="対象 amount printed in brackets; null if not printed")
    tax_amount: int = Field(description="Tax amount printed on that row")


class HandwrittenNote(BaseModel):
    text: str = Field(description="The handwritten or stamped text, as written")
    near_field: Optional[str] = Field(None, description="The printed field it sits next to or points at, e.g. 'due date', 'addressee'")
    meaning: Optional[str] = Field(None, description="Short English reading of what the note seems to say")


class InvoiceExtraction(BaseModel):
    is_invoice: bool = Field(description="True if this document is an invoice (請求書 / 御請求書)")
    invoice_number: Optional[str] = Field(None, description="請求書番号, exactly as printed")
    issue_date_text: Optional[str] = Field(None, description="発行日 exactly as printed, including any era name such as 令和")
    due_date_text: Optional[str] = Field(None, description="お支払期日 exactly as PRINTED. Ignore handwritten changes here; report them in handwritten_notes")
    supplier_name: Optional[str] = Field(None, description="Issuing company name, as printed")
    supplier_registration_no: Optional[str] = Field(None, description="登録番号: 'T' followed by 13 digits")
    bill_to: Optional[str] = Field(None, description="Addressee before 御中")
    currency: str = Field("JPY", description="Currency; JPY unless another is printed")
    lines: List[Line] = Field(description="Every line item on every page, in order. Do not include subtotal, tax or total rows")
    subtotal: Optional[int] = Field(None, description="小計 as printed")
    tax_rows: List[TaxRow] = Field(default_factory=list, description="Each 消費税 row as printed")
    total: Optional[int] = Field(None, description="合計 / 御請求金額 as printed")
    handwritten_notes: List[HandwrittenNote] = Field(default_factory=list, description="Anything handwritten, stamped or added after printing")
    uncertain_fields: List[str] = Field(default_factory=list, description="Names of fields you could not read with confidence")
