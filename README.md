# Bank Data Resolution Centre

A local, full-stack data-quality project for ingesting synthetic banking CSV records, detecting anomalies, suggesting corrections, and approving corrections before inserting them into a validated transaction table.

## Quick start (Windows, macOS or Linux)

1. Install Python 3.10 or newer.
2. Extract the ZIP and open a terminal in `bank-data-resolution-centre`.
3. Run:

   ```sh
   python app.py --seed
   ```

   On Windows, `py app.py --seed` also works. No Python dependencies are required for the local dashboard.
4. Open http://127.0.0.1:8000 in a browser. Stop with Ctrl+C. The API uses HTTP Basic login; create users with `core.create_user` before using a fresh database.

The `--seed` option imports three synthetic CSV files (20 records, 12 accepted and 8 pending). Re-running it will not duplicate identical files. A local SQLite database (`bank.db`) is created automatically. To start empty, omit `--seed` on a fresh installation. To reset the demo, stop the server and delete `bank.db` and any `bank.db-wal`/`bank.db-shm` files; this permanently deletes the local demo data.

## Demo walkthrough

1. Inspect the four KPI cards and the anomaly root-cause chart.
2. Locate `TX2002` in the pending resolution queue and select Review.
3. The original IFSC `TESX0000123` is invalid; select the suggestion `TEST0000123`. The currency `EURO` can be corrected to `EUR`.
4. Click **Validate & resubmit**. The backend creates a correction proposal; a different approver must approve it before insertion.
5. Change the queue filter to Resolved and open the record to view its audit history. Root cause counts continue reflecting the initial anomalies, even after resolution.
6. For a manual-only error, review `TX1006` (negative amount). A correction requires evidence from the source data; do not arbitrarily change real financial amounts. The demo permits editing all five fields.
7. Import a sample CSV using the browser upload. Possible duplicate details are flagged for review; duplicate IDs remain invalid.

## Architecture

```text
Remote SFTP folder ──> SFTP importer ──┐
Local CSV upload ────────────────────┤
                                     v
                          Ingestion and validation
                             /             \
                         valid          rejected
                           |                |
                           v                v
                   Transactions       Resolution queue
                           ^                |
                           |     Fuzzy suggestions + human edits
                           |                |
                           +──── revalidation / approval
                                            |
                                       Audit history

      Files + records + original errors ──> Analytics dashboard
```

**Stack:** Python standard library HTTP server, SQLite, HTML/CSS/JavaScript; optional Paramiko for SFTP. The matching engine uses Python `difflib.SequenceMatcher` and a small currency alias dictionary. Scores are string-similarity percentages, not calibrated probabilities or machine-learning confidence. No LLM, trained model, API key, or external AI service is required.

## CSV contract

```csv
transaction_id,transaction_date,ifsc,currency,amount
TX1001,2026-12-01,DEMO0000001,INR,12500.00
TX1002,2026-12-01,TESX0000123,EURO,500.00
```

Header must contain exactly the five specified fields (any order), UTF-8 encoding. Maximum 5 MB or 20,000 rows per import. Invalid headers or unreadable CSVs reject the entire file; structurally readable invalid rows enter the resolution queue. Dates must use YYYY-MM-DD; amounts must be positive, up to two decimal places and at most 10^12 (simplified demo rules, not a complete multicurrency monetary model). IFSC and currency codes must exist in the demo reference lists. IFSC codes are fictitious, not authoritative banking codes. Transaction IDs are unique among accepted transactions.

## Optional real SFTP ingestion

Use a test SFTP server you control. The browser is not the SFTP client; the CLI shares the same SQLite database as the dashboard.

```sh
python -m pip install -r requirements-sftp.txt
python sftp_ingest.py --host YOUR_SFTP_HOST --user YOUR_USER --directory /incoming --key PATH_TO_PRIVATE_KEY --known-hosts PATH_TO_KNOWN_HOSTS
```

Use a verified host key in `known_hosts` (or the system host-key store). Unknown host keys are rejected. SSH agent authentication is supported; password authentication can use the `SFTP_PASSWORD` environment variable. Do not store secrets in source control. The importer downloads regular `.csv` files once per invocation and deduplicates by content. Refresh the dashboard after running it. The SFTP connection requires a real server and credentials; it has not been exercised against a live server in this delivery. For polling, schedule the CLI externally. In a production workflow, the sender should publish only completed files (e.g. upload under a temporary name and atomically rename to `.csv`).

## Data model and APIs

| Table | Purpose |
|---|---|
| files | Source filename, checksum, import timestamp and row count |
| records | Original and current payload, validation errors, row number, state and version |
| transactions | Only valid or independently approved records |
| users | Login credentials and roles |
| approvals | Pending, approved or dismissed proposals |
| audit | Before/after data and validation result for every resubmission |

| Endpoint | Purpose |
|---|---|
| GET /api/analytics | KPIs, file rankings, root causes and daily ingestion trend |
| GET /api/records?status=pending&limit=100&offset=0 | Filter queue with bounded pagination |
| POST /api/ingest | Raw text/csv body, X-Filename header |
| POST /api/resolve/:id | JSON `{ "data": { ...five fields... }, "version": 0 }` |
| GET /api/audit/:id | Per-record resolution history |
| POST /api/approve/:id | Approve a proposal as a different approver |
| POST /api/dismiss/:id | Dismiss a proposal without inserting it |

Ingestion uses a transaction and unique file digest. Resolution uses `BEGIN IMMEDIATE`, a record version check (stale submissions return HTTP 409), validation and an atomic insert/update/audit write. A failed revalidation remains pending and is audited. No suggestions are ever auto-applied. Anomaly trends group by **ingestion date (UTC)**, not the transaction date; all seeded files imported at once therefore produce one date bar. File rankings count rejected rows, while root causes count individual failed fields, so root cause counts can exceed rejected rows.

## Tests

```sh
python -c "import tempfile,unittest; tempfile.tempdir='.test-tmp'; unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover('tests'))"
```

Tests cover ingestion, duplicate file detection, duplicate transaction detection, malformed rows, invalid dates and amounts, suggestion ranking, human approval, failed resubmission, stale reviews, and preservation of original error analytics.

## Files

- `app.py`: HTTP routes and demo startup.
- `core.py`: schema, validation, fuzzy matching, transactional ingestion and review, analytics.
- `sftp_ingest.py`: optional SFTP file import.
- `static/`: browser dashboard and interactive review form.
- `sample_data/`: three synthetic CSV files.
- `tests/`: automated pipeline tests.

## Scope and production limitations

This is a portfolio/demo application, not a production banking platform. The server binds only to localhost, there is no login/RBAC, the audit actor is a fixed demo identity, and the reference directories are simplified. For real banking data, use a vetted application server, authentication and role separation, encryption, approved authoritative reference data, verified amount/currency rules, hardened storage and access logging, immutable audit retention, reconciliation and maker-checker approval, secure SFTP credentials, and privacy/compliance review. Corrections to real financial identifiers or amounts must be verified against an authoritative source rather than trusting fuzzy scores.
