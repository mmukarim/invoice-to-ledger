# Submission

- Name: Md. Minhaz Ul Karim
- Submission date (YYYY-MM-DD): 2026-12-16
- Hours actually spent: 9
- Repository / how to run it: https://github.com/mmukarim/invoice-to-ledger. `./run.sh` (details in README.md). No API key is needed for the demo: the real Gemini results for the 12 samples are committed and replayed from the cache. To call Gemini live, set your own `GEMINI_API_KEY` in `.env` and run `./run.sh process --refresh`. Screenshots of a full run, in order: `docs/screenshots/` (01 to 08).

## 1. Understanding the request

**The problem the client described:** typing invoices by hand is slow, month-end close means overtime, and a typo nearly caused a double payment. He asks whether AI can read the invoices.

**The problem I set out to solve:** get invoices into the books with less typing **without letting a wrong or duplicate invoice in**. The near-miss he mentions is the expensive failure; overtime is the visible one. So the system is built around a line between what can be registered without a person and what cannot, and it errs towards asking. The goal is that a clerk's time moves from typing every invoice to checking the few that need judgement.

What I built is the "something working first" he asked for: it runs on his 12 samples, registers 7 of them on its own, and stops the other 5 with a reason a clerk can act on. Each of the 5 stops for a real reason: a duplicate scan, a supplier missing from the master, a supplier's arithmetic error, and two invoices with handwriting.

## 2. What you would have asked the client

| What you wanted to ask | The assumption you made | Why |
|---|---|---|
| Should anything be registered with no person looking at it? | Yes, but only when every check passes; everything else waits for review | A wrong entry costs more than a 30-second review, and the CEO named a near-double-payment as the pain |
| When the printed total disagrees with the lines (invoice 09: 1 yen), which wins? | Neither automatically. It goes to review marked as a probable supplier error | What to pay is an accounting decision; silently "fixing" a supplier's document is not my call to make |
| Do handwritten notes change the data (invoice 08: due date changed to 3/15)? | Handwriting is never applied automatically. It is shown to the reviewer; printed values are kept until they decide | A note may come from the supplier or from the client's own staff, and the model misread this one (section 5) |
| What should happen with suppliers missing from the partner master (invoice 10)? | Hold with the printed name and registration number so accounting can add the supplier | This API cannot add partners, and inventing a partner code is unsafe |
| Is the invoice registration number the trusted supplier key? | Yes: match on it first, then on name and aliases; disagreement goes to review | It is unique and printed on every sample, while names vary (invoice 06 uses an alias) |
| How is a duplicate defined? Can a supplier re-issue a corrected invoice under the same number? | Same supplier + invoice number = duplicate, blocked before the API (which also blocks it). A re-issue needs a person | Matches the API's rule; a corrected re-issue is rare and needs judgement anyway |
| How should discounts be recorded? | As a negative line (△30,000 on invoice 12), taxed at the line's rate | The API accepts negative amounts and then agrees with the printed totals |
| How many invoices arrive per month, and how (email, scanner, shared folder)? | A folder of files; costed at 1,000 per month as the brief asks | 12 samples over 2 months suggests a small volume today; a folder is the simplest input to replace later |
| May invoice images be sent to an external AI service? | Yes for this demo on the Gemini free tier; production must use a paid tier | Free-tier data may be used to improve Google's products; paid-tier data is not. The client should approve this |
| Should descriptions stay in Japanese? | Yes, copied as printed | The staff read Japanese, and translation adds a source of error |

## 3. Scoping decisions

**What you built**, in the order I built it:

1. One command (`./run.sh`) that starts the mock API and runs everything, so the result can be checked first.
2. Extraction with Gemini into a strict schema, values copied as printed, with a cache so reruns are free.
3. Deterministic checks (section 4) and a score against my own hand reading of all 12 invoices (`./run.sh evaluate`: 98/98 fields, 12/12 routes).
4. Registration with plain-English API errors and an audit log, then review: first in the terminal, then a small browser screen with the invoice image beside editable fields.

The checks came before the review screen because they decide what a person has to look at at all; a good screen over bad routing would still let errors through.

**What you left out, and why**

- **Email or scanner intake**: a folder proves the idea; how invoices arrive is a question I could not ask.
- **Database, users and logins**: a JSON state file and one local user keep it to one command. Needed before more than one clerk uses it.
- **A second model or second pass to compare answers**: the arithmetic and master checks already catch most misreads for free. First item for another 8 hours.
- **Adding suppliers to the master**: the API has no endpoint for it.
- **Docker, deployment, automated tests beyond the evaluation script**: one command and the ground-truth score were the better use of the time.

## 4. Design and technology choices

```
file ─▶ page images (+ PDF text layer) ─▶ Gemini: JSON, values as printed
     ─▶ checks in Python ─▶ all pass? ─ yes ─▶ POST /invoices ─▶ registered
                                       └ no ─▶ review (browser or terminal) ─▶ approve ─▶ POST / reject
```

**The model only reads; code decides.** Gemini copies what is printed: dates as text, amounts as integers, a tax rate per line, handwriting in a separate list, and the names of fields it is unsure of. Everything that is a rule lives in Python, where it is exact and testable: era-year dates (令和8年 → 2026), tax codes, supplier matching, and the arithmetic.

**Checks, in order of value**

1. **Arithmetic done the way the API does it**: quantity × unit price = amount, lines = subtotal, tax per tax code rounded down, subtotal + tax = total. A misread digit almost never keeps every sum consistent, so this catches most reading errors without trusting the model. It also caught the supplier's own 1-yen error on invoice 09.
2. **Supplier match** by registration number, then name and aliases.
3. **Duplicates** against the API and within the batch (invoice 07 is a skewed scan of 01).
4. **Dates** must be real, and due date must not be before issue date.
5. **Text layer** (text PDFs): every amount read from the image must also appear in the PDF's own text.
6. **People-only signals**: handwriting, fields the model marks uncertain, an addressee other than us.

The payload always carries the **printed** totals, never my recalculation. If they are wrong, the API refuses them too (`AMOUNT_MISMATCH`), which gives a second, independent check.

**LLM: Gemini `gemini-3.5-flash-lite`, free tier.** It reads Japanese scans directly, handles multi-page PDFs in one request, supports schema-constrained JSON output, and the free tier (15 requests/minute, 500/day) covers the samples. Temperature 0. Every page is sent as an image, including text PDFs, so there is one path for all 12 files; the text layer is kept as a second source.

**Where results are saved** (all under `data/`):

- `data/extractions/<file>.<key>.json`: the raw Gemini result for each invoice, with model, prompt version, timing and token counts. The key is a hash of the file, model and prompt version, so a rerun reuses it and makes no API call. The results for the 12 samples are committed, so the demo runs without a key.
- `data/state.json`: the current state of each invoice: status, the issues found, the payload sent to the API, the accounting ID, and its history.
- `data/audit.jsonl`: an append-only log of every registration, edit (old and new value) and rejection, with who did it.

**Decided against:** a separate OCR engine (one more service, and the model reads the scans well), letting the model do the tax maths (code is exact), auto-correcting totals to satisfy the API, and a web framework for the review screen (the standard library is enough and keeps it to one command).

## 5. How you used AI, and how you checked it

**What you delegated to AI**

- **Reading the invoices** (Gemini): constrained to a JSON schema, told to copy values exactly as printed, never calculate or correct, and keep handwriting separate.
- **Writing the code** (Claude, as a pair programmer): before any code was written, I read the brief and the 12 invoices, then set the plan, the checks and where automation stops. That included choices like sending anything handwritten to review, sending the printed totals to the API instead of correcting them, and keeping the review screen on the standard library. Claude wrote the first draft of each file from that plan. I read every file before committing it, ran it end to end against the mock API, and asked for changes when something didn't match my intent. Two examples: I added the web review screen after first trying the CLI-only version, and I made the demo run without an API key so reviewers can run it straight away.

**How you verified the output**

- Before writing any checks I read all 12 invoices by hand and recorded the expected values in `expected/expected.json`. `./run.sh evaluate` scores every run against them: **98/98 fields correct, 12/12 invoices routed as expected** on the final run.
- At runtime nothing the model says is trusted alone: the arithmetic, master and duplicate checks above, the text-layer cross-check, and finally the API's own recalculation.
- For generated code, I ran it end to end against the mock API, including the failure paths: a deliberately wrong edit (refused with the API's reason), approving a duplicate (refused), and rejecting.

**A case where the AI got it wrong**

Invoice 08 has a red handwritten note "→ 3/15 に変更" beside the printed due date (2026-02-25): the due date moves to 15 March. Gemini read it as `"1234567 5 に変更"` next to the bank account, and explained it as "change account number to 1234567 5". Had handwriting been applied automatically, this would have changed the payee's bank details, which is worse than a wrong date. Because handwriting only ever sends an invoice to review, the reviewer sees the image, ignores the model's interpretation, and sets the due date to 2026-03-15.

## 6. Integrating with the accounting system

Constraints handled before calling the API: dates to `YYYY-MM-DD` (including era years); integer yen; tax rate to tax code (10% → T10, 8% → T08), per line where the invoice prints it, otherwise from the single tax row; `partner_code` only from the master; `unit` is required, so a missing unit goes to review. API refusals are translated into plain sentences for the reviewer and logged.

| Invoice | Result | How you handled it |
|---|---|---|
| 01 | Registered | Clean text PDF |
| 02 | Registered | 2 pages, 26 lines: all pages in one request; line sum checked |
| 03 | Registered | Mixed 8% / 10% per line; tax per code rounded down (6,067.2 → 6,067) |
| 04 | Review → registered | Handwritten "received 1/20" stamp; harmless, but a person confirms |
| 05 | Registered | Lump-sum lines with no quantity or unit price: sent as `null` |
| 06 | Registered | Supplier printed under an alias; matched by registration number |
| 07 | Held, not registered | Duplicate of 01 (skewed scan); caught before the API, which would also return `DUPLICATE_INVOICE` |
| 08 | Review → registered | Handwritten due-date change; reviewer sets 2026-03-15 (model misread it, section 5) |
| 09 | Review | Printed total 147,497 vs lines + tax 147,496; the API also refuses it (`AMOUNT_MISMATCH`). Reviewer confirms with the supplier, or corrects and registers |
| 10 | Held, not registered | Supplier 新星ロジスティクス (T9090009000909) not in the master: shown with its details so accounting can add it |
| 11 | Registered | Era dates 令和8年 converted in code |
| 12 | Registered | △30,000 discount registered as a negative line |

## 7. Cost, limits, and risk in production

- **Cost per invoice**: measured on the 12 samples, about 1,500 input and 570 output tokens per invoice (the 26-line invoice: 3,400 in, 2,100 out). At paid-tier prices ($0.30 per million input tokens, $2.50 per million output), that is about **$0.002 per invoice**. Doubling for retries and longer invoices gives about $0.004. The real cost is the reviewer's time: about 40% of these samples need a person, at roughly a minute each.
- **Monthly cost at 1,000 invoices**: model about **$2–4**. Review: if 20–40% need a person, about 200–400 minutes of clerk time, against roughly 3–5 minutes per invoice to type all 1,000 by hand today. Hosting for a small internal service is negligible by comparison.
- **Processing time per invoice**: 4–7 seconds per call when the service is healthy; 20–60 seconds when Google returned 503 (busy) and the code retried, which happened on 4 of 12 calls. Checks and the API call take milliseconds.
- **Where this breaks first**: (1) the free tier: 500 requests a day, data used for training, and frequent 503s; production needs the paid tier and a queue with backoff. (2) Suppliers not in the master: every new supplier is held until someone adds it. (3) The JSON state file and single local user: fine for one clerk, not for several; it needs a database. (4) New layouts and heavy handwriting raise the review rate; the evaluation set must grow with real corrections.
- **How you would find out if something was registered incorrectly**: every registration is in `data/audit.jsonl` with the exact payload and who approved it. A daily reconciliation compares `GET /invoices` with what the system registered. A weekly random sample of auto-registered invoices is checked against the image, and every reviewer correction is added to the evaluation set so `evaluate` shows whether accuracy drifts. Supplier statements at month-end catch anything left.

## 8. What you would do with another 8 hours

1. **A second, independent read for auto-registered invoices** (a second model, or the same model asked again with a different prompt), registering only when both agree. It lowers the risk of a wrong auto-registration, which is the costliest failure.
2. **Intake from the real channel** (a mailbox or the copier's scan folder) and a database instead of the JSON file, so several clerks can use it daily.
3. **A supplier on-boarding step**: held invoices from unknown suppliers become a request to accounting with the details pre-filled, then the invoice is re-checked automatically once the supplier is added.
