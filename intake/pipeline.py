"""Extract -> verify for every invoice in the folder, and save the result to data/state.json."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import config, documents
from .accounting import AccountingApi
from .checks import Verdict, verify
from .extract import Extractor


def state_path(settings: config.Settings) -> Path:
    return settings.data_dir / "state.json"


def load_state(settings: config.Settings) -> dict:
    path = state_path(settings)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_state(settings: config.Settings, state: dict) -> None:
    path = state_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run(settings: config.Settings, refresh: bool = False, auto_register: bool = True) -> list[Verdict]:
    api = AccountingApi(settings.api_url, settings.api_key)
    partners = api.partners()
    registered = {(r["partner_code"], r["invoice_number"]) for r in api.invoices()}
    extractor = Extractor(settings.gemini_api_key, settings.gemini_model, settings.data_dir / "extractions")
    state = load_state(settings)
    ours = sum(r.get("status") == "registered" for r in state.values())
    if ours > len(registered):
        print(f"WARNING: {ours} invoices are marked registered here, but the accounting API holds "
              f"{len(registered)}. The mock API keeps data in memory only; run './run.sh reset' to start over.")

    verdicts = []
    for path in documents.find_invoices(settings.invoice_dir):
        previous = state.get(path.name, {})
        if previous and not refresh:
            # Already processed: never overwrite a person's edits or a registration.
            # Still count it for the duplicate check, so a re-sent copy is caught.
            p = previous.get("payload") or previous.get("normalized") or {}
            if previous.get("status") != "rejected" and p.get("partner_code"):
                registered.add((p["partner_code"], p.get("invoice_number")))
            continue
        if previous.get("status") in ("registered", "rejected"):
            continue  # --refresh re-reads open invoices only

        doc = documents.load(path)
        try:
            ex, meta = extractor.extract(doc, use_cache=not refresh)
        except Exception as e:
            print(f"  {path.name}: extraction failed ({type(e).__name__}: {e}); will retry next run")
            continue

        verdict = verify(path.name, ex, partners, registered, doc.text_layer)
        if verdict.payload:
            registered.add((verdict.payload["partner_code"], verdict.payload["invoice_number"]))
        verdicts.append(verdict)
        state[path.name] = {
            **verdict.to_dict(),
            "extraction": ex.model_dump(),
            "extraction_meta": meta,
            "updated_at": now(),
            "history": previous.get("history", []) + [{"at": now(), "event": f"checked: {verdict.status}"}],
        }
        if auto_register and verdict.status == "ready":
            from .register import register  # local import: register.py imports from this module

            register(settings, api, path.name, state[path.name], actor="auto")
        save_state(settings, state)  # after every invoice, so a crash loses nothing
    return verdicts
