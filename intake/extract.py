"""Read an invoice with Gemini into an InvoiceExtraction, with a disk cache.

The cache key covers the file bytes, the model and the prompt version, so a
rerun costs no API calls unless something that matters has changed.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from google import genai
from google.genai import errors, types

from .documents import Document
from .models import InvoiceExtraction

PROMPT_VERSION = "v1"

PROMPT = """You are reading a Japanese supplier invoice (請求書) for an accounting clerk.
Copy what is PRINTED on the document into the JSON schema. Rules:
- Never calculate, correct or round anything. If the printed numbers do not add up, copy them anyway.
- Amounts are whole yen: drop ¥ and commas. △ or ▲ before an amount means minus.
- Dates: copy the text exactly as printed (e.g. "2026年1月7日", "2026/01/18", "令和8年2月5日"). Do not convert.
- Read every page. Line items may continue onto a second page.
- Handwriting, stamps and notes added after printing go ONLY in handwritten_notes. Never let them change a printed field.
- If a field is not on the document, use null. List anything you are unsure of in uncertain_fields.
"""

MIN_SECONDS_BETWEEN_CALLS = 4.5  # free tier: 15 requests per minute
_last_call = 0.0


def cache_key(doc: Document, model: str) -> str:
    h = hashlib.sha256(doc.path.read_bytes())
    h.update(f"|{model}|{PROMPT_VERSION}".encode())
    return h.hexdigest()[:16]


class Extractor:
    def __init__(self, api_key: str, model: str, cache_dir: Path):
        # The client is created on the first real call, so a run that is fully
        # served from the cache (e.g. the committed sample results) needs no key.
        self.api_key = api_key
        self._client = None
        self.model = model
        self.cache_dir = cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)

    def client(self) -> genai.Client:
        if self._client is None:
            if not self.api_key:
                raise RuntimeError("GEMINI_API_KEY is not set and this file is not in the cache (see .env.example)")
            self._client = genai.Client(api_key=self.api_key)
        return self._client

    def extract(self, doc: Document, use_cache: bool = True) -> tuple[InvoiceExtraction, dict]:
        """Return the extraction and metadata (cache hit, timing, token usage)."""
        key = cache_key(doc, self.model)
        cache_file = self.cache_dir / f"{doc.path.stem}.{key}.json"
        if use_cache and cache_file.exists():
            saved = json.loads(cache_file.read_text(encoding="utf-8"))
            return InvoiceExtraction.model_validate(saved["extraction"]), {**saved["meta"], "cached": True}

        started = time.monotonic()
        response = self._generate(doc)
        extraction = response.parsed
        if extraction is None:  # schema parse failed; fall back to the raw text
            extraction = InvoiceExtraction.model_validate_json(response.text)

        usage = response.usage_metadata
        meta = {
            "file": doc.path.name,
            "model": self.model,
            "prompt_version": PROMPT_VERSION,
            "pages": len(doc.pages),
            "seconds": round(time.monotonic() - started, 2),
            "input_tokens": getattr(usage, "prompt_token_count", None),
            "output_tokens": getattr(usage, "candidates_token_count", None),
            "thinking_tokens": getattr(usage, "thoughts_token_count", None),
        }
        cache_file.write_text(
            json.dumps({"meta": meta, "extraction": extraction.model_dump()}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return extraction, {**meta, "cached": False}

    def _generate(self, doc: Document, attempts: int = 4):
        parts = [types.Part.from_bytes(data=p.image, mime_type=p.mime_type) for p in doc.pages]
        if doc.text_layer:
            parts.append(types.Part.from_text(text="PDF text layer of the same document (use it to confirm characters):\n" + doc.text_layer))
        parts.append(types.Part.from_text(text=PROMPT))
        config = types.GenerateContentConfig(
            temperature=0,
            response_mime_type="application/json",
            response_schema=InvoiceExtraction,
        )
        for attempt in range(1, attempts + 1):
            _throttle()
            try:
                return self.client().models.generate_content(model=self.model, contents=parts, config=config)
            except errors.APIError as e:
                retryable = e.code in (429, 500, 503)
                if not retryable or attempt == attempts:
                    raise
                wait = 15 * attempt
                print(f"    Gemini {e.code}; retrying in {wait}s ({attempt}/{attempts})")
                time.sleep(wait)
        raise AssertionError("unreachable")


def _throttle() -> None:
    global _last_call
    wait = MIN_SECONDS_BETWEEN_CALLS - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()
