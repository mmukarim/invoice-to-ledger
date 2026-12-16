"""Command-line entry point: python -m intake <command>."""

from __future__ import annotations

import argparse
import sys

from . import config
from .accounting import AccountingApi


def cmd_check(settings: config.Settings) -> int:
    """Confirm the accounting API is reachable and show what it accepts."""
    api = AccountingApi(settings.api_url, settings.api_key)
    health = api.health()
    if not health.ok:
        print(f"Accounting API not reachable at {settings.api_url}: {health.error_message}")
        return 1
    print(f"Accounting API OK ({health.data['registered_invoices']} invoices registered)")
    for p in api.partners():
        print(f"  {p['partner_code']}  {p['registration_no']}  {p['name']}")
    print(f"  tax codes: {api.tax_codes()}")
    print(f"Gemini key set: {'yes' if settings.gemini_api_key else 'NO'}   model: {settings.gemini_model}")
    return 0


def cmd_extract(settings: config.Settings, refresh: bool) -> int:
    """Read every invoice with Gemini and print a one-line summary of each (step 2 check)."""
    from . import documents
    from .extract import Extractor

    extractor = Extractor(settings.gemini_api_key, settings.gemini_model, settings.data_dir / "extractions")
    files = documents.find_invoices(settings.invoice_dir)
    print(f"Reading {len(files)} invoices with {settings.gemini_model}")
    for path in files:
        doc = documents.load(path)
        try:
            ex, meta = extractor.extract(doc, use_cache=not refresh)
        except Exception as e:  # keep going: one bad file must not stop the batch
            print(f"  {path.name}: FAILED {type(e).__name__}: {e}")
            continue
        source = "cache" if meta["cached"] else f"{meta['seconds']}s"
        notes = f"  notes={len(ex.handwritten_notes)}" if ex.handwritten_notes else ""
        print(
            f"  {path.name}: {ex.invoice_number}  {ex.supplier_name}  {ex.issue_date_text}"
            f"  lines={len(ex.lines)}  total={ex.total}{notes}  ({source})"
        )
    print(f"Saved to {settings.data_dir / 'extractions'}")
    return 0


def cmd_process(settings: config.Settings, refresh: bool) -> int:
    from .pipeline import load_state, run

    verdicts = run(settings, refresh=refresh)
    if not verdicts:
        print("No new invoices. Use 'status' to see all, or 'process --refresh' to re-read open ones.")
        return 0
    state = load_state(settings)
    for v in verdicts:
        record = state[v.file]
        codes = "; ".join(i["code"] for i in record["issues"])
        extra = record.get("accounting_id", "")
        print(f"  {v.file:16} {record['status'].upper():13} {extra} {codes}")
    print()
    return cmd_status(settings, header=False)


def cmd_status(settings: config.Settings, header: bool = True) -> int:
    from .pipeline import load_state

    state = load_state(settings)
    if header:
        for name, r in sorted(state.items()):
            p = r.get("payload") or r.get("normalized") or {}
            print(f"  {name:16} {r['status']:13} {r.get('accounting_id', ''):9} "
                  f"{p.get('invoice_number') or '':15} {p.get('total_amount') or 0:>11,}")
    counts: dict[str, int] = {}
    for r in state.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("Totals: " + ", ".join(f"{n} {s}" for s, n in sorted(counts.items())))
    return 0


def cmd_reset(settings: config.Settings) -> int:
    """Start the demo over: empty the accounting API and forget results (the Gemini cache is kept)."""
    api = AccountingApi(settings.api_url, settings.api_key)
    result = api.delete_all()
    print(f"Accounting API: removed {result.data['removed'] if result.ok else '?'} invoices")
    for name in ("state.json", "audit.jsonl"):
        path = settings.data_dir / name
        if path.exists():
            path.rename(path.with_suffix(path.suffix + ".bak"))
            print(f"Moved {name} to {name}.bak")
    return 0


def cmd_evaluate(settings: config.Settings) -> int:
    from .evaluate import evaluate
    from .pipeline import load_state

    return evaluate(load_state(settings), config.ROOT / "expected" / "expected.json")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="intake", description="Invoice intake for the accounting system")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="check the accounting API and settings")
    extract = sub.add_parser("extract", help="read invoices with Gemini (cached) and print what was read")
    extract.add_argument("--refresh", action="store_true", help="ignore the cache and call Gemini again")
    process = sub.add_parser("process", help="extract, verify and register new invoices")
    process.add_argument("--refresh", action="store_true", help="ignore the extraction cache")
    sub.add_parser("evaluate", help="score the last run against hand-read ground truth")
    sub.add_parser("review", help="review invoices that need a person")
    sub.add_parser("status", help="show the state of every invoice")
    sub.add_parser("web", help="open the review screen in a browser (http://localhost:8765)")
    sub.add_parser("reset", help="empty the accounting API and forget results (keeps the Gemini cache)")
    args = parser.parse_args(argv)

    settings = config.load()
    if args.command == "check":
        return cmd_check(settings)
    if args.command == "extract":
        return cmd_extract(settings, args.refresh)
    if args.command == "process":
        return cmd_process(settings, args.refresh)
    if args.command == "evaluate":
        return cmd_evaluate(settings)
    if args.command == "status":
        return cmd_status(settings)
    if args.command == "reset":
        return cmd_reset(settings)
    if args.command == "web":
        from .web import serve

        return serve(settings)
    if args.command == "review":
        from .review import review

        return review(settings)
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
