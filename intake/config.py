"""Settings, read once from the environment (.env)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

load_dotenv(ROOT / ".env")


@dataclass(frozen=True)
class Settings:
    gemini_api_key: str
    gemini_model: str
    api_url: str
    api_key: str
    invoice_dir: Path
    data_dir: Path


def load() -> Settings:
    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        api_url=os.getenv("ACCOUNTING_API_URL", "http://localhost:8080").rstrip("/"),
        api_key=os.getenv("ACCOUNTING_API_KEY", "demo-key-1234"),
        invoice_dir=ROOT / os.getenv("INVOICE_DIR", "samples/invoices"),
        data_dir=ROOT / "data",
    )
