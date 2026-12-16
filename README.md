# invoice-to-ledger

Reads supplier invoices (PDFs and scans, Japanese) with Gemini, checks what was
read, registers the safe ones in the accounting system, and sends the rest to
a person with the reason.

Screenshots of a full run, in order: [`docs/screenshots/`](docs/screenshots/) (01 to 08).

## Run it

Requires Python 3.9+. No API key is needed to run the 12 samples: their Gemini
results are committed in `data/extractions/`, so the run is served from that cache.
To read new invoices (or `--refresh`), put your own Gemini key in `.env`
(the free tier is enough).

```bash
./run.sh                    # creates .env from .env.example on first run
```

`./run.sh` creates a virtual environment on first use, starts the mock accounting
API (`accounting_api.py`, unchanged from the brief), reads and checks every
invoice in `samples/invoices/`, registers the ones that pass every check, and
opens the review screen at http://localhost:8765. Press Ctrl+C to stop; the mock
API stops with it (it keeps data in memory only).

Other commands, each run as `./run.sh <command>`:

| Command | What it does |
|---|---|
| `check` | Is the accounting API reachable, which partners and tax codes it knows, is the key set |
| `extract [--refresh]` | Read invoices with Gemini only and print what was read |
| `process [--refresh]` | Read, check, and register invoices that pass every check |
| `web` | Review screen in the browser: invoice image beside editable fields |
| `review` | The same review in the terminal |
| `status` | One table of every invoice and its state |
| `evaluate` | Score the last run against hand-read ground truth (`expected/expected.json`) |
| `reset` | Empty the accounting API and forget results, to run the demo again |

Gemini results are cached in `data/extractions/`, keyed by file content, model and
prompt version, so reruns make no API calls. `--refresh` forces new calls.

## How it decides

```
invoice file ─▶ page images (+ PDF text layer) ─▶ Gemini: JSON, values as printed
            ─▶ checks in plain Python ─▶ all pass?  yes ─▶ POST /invoices
                                                    no  ─▶ review screen ─▶ approve / reject
```

The model only reads. Code decides what is safe:

1. **Arithmetic, the API's way**: quantity × unit price, lines vs subtotal, tax per
   rate rounded down, subtotal + tax vs total.
2. **Supplier**: registration number (T + 13 digits) first, then name and aliases.
3. **Duplicates**: same supplier and invoice number, in the API or earlier in the batch.
4. **Dates**: parsed in code, including Japanese era years (令和8年 = 2026).
5. **Second source**: for text PDFs, every amount must also appear in the text layer.
6. **People decide**: handwriting, fields the model marks uncertain, wrong addressee.

Outcomes: `registered`, `needs_review`, `held` (cannot be registered as is: unknown
supplier, duplicate), `rejected` (by a person). The payload always carries the
**printed** totals, never our recalculation, so the API's own check is a second line
of defence. Every action is appended to `data/audit.jsonl` with the payload and,
for edits, the old and new value.

## Layout

```
intake/
  documents.py   files -> page images and PDF text layer
  models.py      the JSON schema Gemini must fill
  extract.py     Gemini call, rate limiting, retries, cache
  normalize.py   dates, era years, supplier matching
  checks.py      verification rules and the API payload
  pipeline.py    process a folder, keep data/state.json
  register.py    POST to the API, plain-English errors, audit log
  review.py      terminal review
  web.py         browser review (standard library only)
  evaluate.py    accuracy against expected/expected.json
accounting_api.py  the mock API from the brief, unchanged
samples/invoices/  the 12 sample invoices
```
