# SPEC: reporting-exception-triage

Status: approved. Changes made during the build are listed in section 10.

## 1. Problem

A transaction-reporting pipeline rejects some reports. Each rejection becomes an
exception. An operations analyst has to decide, for every new exception:

1. Does it belong to a known issue, or is it something new?
2. If known, which transactions are impacted, including ones that never raised an
   exception?
3. What is the evidence?
4. What remediation applies, and does it need sign-off?
5. If it cannot be resolved automatically, who should look at it?

This repo automates that triage on synthetic data and measures how well it does
against planted ground truth.

Pipeline: input -> classification -> data retrieval -> investigation -> reasoning ->
validation -> action.

Everything is synthetic and seeded. The rejection codes, venues, system names and
people are invented. Nothing here implements real EMIR or MiFID II validation rules.

## 2. Data model (SQLite, `data/triage.db`, built by a command, not committed)

### 2.1 Operational tables (the pipeline may read these)

`business_days(day_idx INTEGER PK, d DATE UNIQUE)`
60 weekdays (no holidays). Days 1-45 are history, days 46-60 are the new batch.

`source_systems(system_id TEXT PK, asset_class TEXT)`
Ten invented systems, two per asset class:
EQ-ALPHA, EQ-BRAVO (equity); IR-CEDAR, IR-DELTA (rates); CR-EMBER, CR-FJORD
(credit); FX-GALE, FX-HARBOR (fx); CO-IRIS, CO-JUNO (commodity).

`transactions` (current state, about 60,000 rows, about 1,000 per day)
| column | type | notes |
|---|---|---|
| txn_id | TEXT PK | `T0000001` |
| uti | TEXT | unique per trade, except where a defect or an amendment repeats it |
| action_type | TEXT | `NEW` or `AMEND`; about 3% of trades also have an `AMEND` row with the same UTI |
| reporting_lei | TEXT | 20 chars, invented |
| counterparty_lei | TEXT | 20 chars, invented |
| source_system | TEXT FK | |
| asset_class | TEXT | |
| venue | TEXT | invented 4-letter codes, or `XOFF` for off-venue |
| notional | REAL | |
| currency | TEXT | 3-letter code |
| price | REAL | |
| trade_date | DATE | |
| maturity_date | DATE | |
| report_ts | TIMESTAMP | |
| version | INTEGER | 1, or 2+ if corrected |
| corrected_ts | TIMESTAMP NULL | set when a correction was applied |

`transaction_versions(txn_id, version, <all transaction columns>, valid_to_ts)`
Prior versions of corrected transactions, so an investigator can see what the row
looked like when the exception was raised.

`fx_rates(currency, usd_rate)` fixed synthetic rates used to express notional in USD.

`known_issues`
| column | notes |
|---|---|
| issue_id | `KI-001` .. `KI-007` |
| title, root_cause | text |
| scope_systems | JSON list of system ids |
| rejection_code | invented, e.g. `RX-110` |
| remediation | text |
| owner_team, approver | invented names |
| population_sql | path to `sql/issues/ki_00x.sql` |

`exceptions`
| column | notes |
|---|---|
| exception_id | `E000001` |
| txn_id | may reference a transaction that does not exist |
| source_system | as reported on the exception |
| rejection_code | specific code, or the generic `RX-000` |
| message | free text, wording varies |
| raised_ts | timestamp |
| batch | `history` or `new` |

`exception_issue_links(exception_id, issue_id, linked_by, linked_ts)`
Analyst links for history exceptions only. This is operational data a real team
would have; it is used to train and calibrate.

### 2.2 Pipeline output tables

`triage_results(exception_id PK, status, predicted_issue_id, confidence,
lookalike_issue_id, reasons JSON, evidence JSON, narrative, created_ts)`
Status is one of `auto_linked`, `needs_review`, `unknown`.

`remediation_requests(request_id, issue_id, impacted_count, impacted_notional_usd,
requires_approval, required_approver, status, decided_by, decided_ts, comment)`
Status is `not_required`, `pending`, `approved` or `rejected`.

`audit_log(audit_id, ts, exception_id NULL, issue_id NULL, stage, actor, detail JSON)`

### 2.3 Ground truth tables (only `evaluate.py` and tests of the generator may read)

`gt_transaction_defect(txn_id, family, corrected)` family is `KI-00x` or `UNK-1`..`UNK-4`.
`gt_exception_family(exception_id, family)`.

## 3. Planted defects

### 3.1 Seven known issues (present across all 60 days)

| id | system | code | defect | population query |
|---|---|---|---|---|
| KI-001 | CR-EMBER | RX-110 | counterparty LEI is 19 chars (truncated) | `length(counterparty_lei) <> 20` |
| KI-002 | EQ-ALPHA | RX-120 | the same trade booked twice with the same UTI | window: `ROW_NUMBER() OVER (PARTITION BY uti ORDER BY report_ts)` on `NEW` rows, keep `rn > 1` (amendments are not duplicates) |
| KI-003 | FX-GALE | RX-130 | late reporting: reported more than 1 business day after trade date | CTE joining `business_days` twice, `report_day_idx - trade_day_idx > 1` |
| KI-004 | IR-CEDAR | RX-140 | maturity date before trade date | `maturity_date < trade_date` |
| KI-005 | IR-CEDAR | RX-150 | notional zero or negative | `notional <= 0` |
| KI-006 | CO-IRIS | RX-160 | non-standard currency code (`eur`, `EURO`, `US$`) | not in `fx_rates` |
| KI-007 | EQ-BRAVO | RX-170 | execution venue blank | `venue IS NULL OR venue = ''` |

KI-004 and KI-005 share a source system. Each population query is filtered to the
issue's scope systems.

### 3.2 Four unknown families (days 46-60 only, not in `known_issues`)

| id | system | code used | defect | why it is hard |
|---|---|---|---|---|
| UNK-1 | CR-FJORD | RX-110, KI-001 wording | truncated counterparty LEI | same code and text as KI-001, different system |
| UNK-2 | IR-CEDAR | new code RX-180 | price reported as zero | sits in a system with two known issues |
| UNK-3 | CO-JUNO | new code RX-190 | trade date after report date | new system, new code |
| UNK-4 | FX-HARBOR | new code RX-195 | UTI prefix does not match reporting LEI | new system, new code |

### 3.3 Messiness

- About 60% of defective transactions raise an exception; the rest are silent.
- About 25% of exceptions carry the generic code `RX-000` instead of the specific one;
  40% of those also carry a vague message that names no field.
- Each family has 4 to 6 message templates with varied wording and embedded values.
- About 8% of excepted defective transactions are corrected after the exception was
  raised (current row fixed, old row in `transaction_versions`).
- About 2% of exceptions reference a `txn_id` that is not in `transactions`.
- Defect rates are chosen so the new batch has roughly 300-500 exceptions, with each
  unknown family contributing at least 15.

## 4. Pipeline stages

### 4.1 Input
Pydantic model `ExceptionIn` (txn_id, source_system, rejection_code, message,
raised_ts). Invalid payloads are rejected at the API boundary with 422.

### 4.2 Classification
For each exception and each known issue, build features:
- `in_population`: txn is in the issue's current SQL population
- `in_prior_population`: a prior version of the txn would have matched (corrected rows)
- `scope_match`: exception source system is in the issue's scope
- `code_match`: exception code equals the issue code
- `code_generic`: exception code is `RX-000`
- `text_sim`: TF-IDF cosine similarity between the message and that issue's
  historical exception messages (max and centroid)
- `txn_missing`: the referenced transaction does not exist

A logistic regression (scikit-learn) on (exception, issue) pairs gives a probability
that the pair is a true link. The exception's confidence is its best pair; if that
issue is out of scope, validation (4.6) blocks the link.

Splits: history days 1-30 train, days 31-45 validation. Validation text similarity is
computed against training messages only, so there is no leakage. History contains no
unknowns, so the known/unknown threshold is chosen by simulation: on the validation
split, hide one issue at a time from the candidate list, which turns its exceptions
into "unknowns", and pick the threshold that maximises balanced accuracy (mean of
known recall and unknown recall) averaged over the seven simulations. Calibration is checked on validation (expected
calibration error reported). The test batch is never used to fit or choose anything.

### 4.3 Data retrieval
Fetch the transaction row, its prior versions, other exceptions on the same txn, and
the population membership for the candidate issue.

### 4.4 Investigation
For linked issues: impact SQL (section 4.7). For unknowns: queue grouping (4.8).

### 4.5 Reasoning
Decision per exception:
- confidence >= threshold and no guard tripped: `auto_linked`
- confidence >= threshold but a guard tripped (missing txn): `needs_review`
- below threshold: `unknown`, sent to the investigation queue

### 4.6 Validation (plain Python, independent of the model)
- Never auto-link an exception whose source system is outside the predicted issue's
  scope.
- Lookalike check: if an exception's code matches an out-of-scope issue's code, or its
  text similarity to that issue is above a configured level, set
  `lookalike_issue_id`, add the reason "looks like KI-00x in a new system (SYS)", set
  status `needs_review`, and route it to a person.
- Never auto-link an exception whose transaction is missing.

### 4.7 Impact assessment (SQL in `.sql` files, CTEs and window functions)
For an issue: wrap its population query in a CTE and return impacted count, notional
in USD, split by source system and by trade day, and the count of impacted
transactions with no exception at all ("not yet flagged").

### 4.8 Unknowns
In Python, give each queued exception an `inferred_code`: its own code if specific,
otherwise the code of the most text-similar specific-code queued exception in the same
system, otherwise `RX-000`. Then a SQL file groups the queue by
(source_system, inferred_code, lookalike_issue_id) into candidate new issues with
count, distinct txns, first-seen date and last-seen date.

### 4.9 Action
- Remediation text comes from the known issue.
- If impacted count or notional USD exceeds configured limits (defaults: 250 txns or
  USD 1bn), a `remediation_requests` row is created as `pending` with the issue's
  named approver. Only that approver may approve or reject it.
- Every stage writes an `audit_log` row.

### 4.10 Narrative
- Default: a template summary built only from the evidence dict. No API key needed.
- Optional: if `ANTHROPIC_API_KEY` is set and `--llm` (or config) is on, ask Claude for
  a summary. A guard extracts every number and every `KI-`, `UNK-`, `RX-` token from the
  output; if any is not present in the evidence, the output is rejected and the
  template is used. The rejection is logged in the audit table.

## 5. Interfaces

FastAPI:
- `POST /exceptions` submit an exception, triage it, return the result
- `GET /exceptions/{id}` result with evidence and narrative
- `GET /issues/{id}/impact` impact summary
- `POST /approvals` record a decision on a remediation request
- `GET /investigation-queue` candidate new issues

CLI (`ret`):
- `ret build-data [--seed 7]`
- `ret triage` triage the new batch
- `ret evaluate` write `results/evaluation.json`
- `ret impact KI-002`

## 6. Evaluation

Run against the new batch only, written to `results/evaluation.json` (rounded to 4
decimals, no timestamps):
- known-vs-unknown accuracy
- share of truly known exceptions whose predicted issue is correct
- auto-link precision
- number of unknown exceptions wrongly auto-linked
- impacted-transaction precision and recall per known issue (population vs ground
  truth defects that are not corrected)
- number of the four unknown families surfaced by the queue (a family counts as
  surfaced if some candidate group with at least 5 exceptions has that family as its
  majority)
- chosen threshold and validation calibration error
- how many "looks like KI-00x" flags there were, and how many were right

## 7. Acceptance criteria

Data
1. `ret build-data --seed 7` produces a database with between 57,000 and 63,000
   transactions over exactly 60 business days, from 10 source systems and 5 asset
   classes.
2. Running it twice with the same seed produces identical table contents.
3. `known_issues` has 7 rows; two of them share a source system.
4. Each known issue's population SQL returns a non-empty set, and every returned txn
   is in the issue's scope.
5. KI-002's SQL uses a window function and does not count `AMEND` rows as duplicates.
6. Ground truth defects for UNK-1..UNK-4 exist only on days 46-60.
7. UNK-1 uses KI-001's code but a system outside KI-001's scope; UNK-2 sits in a
   system that has a known issue.
8. Between 50% and 70% of defective transactions have at least one exception.
9. Between 20% and 30% of exceptions use the generic code.
10. At least one exception references a missing transaction, and at least one
    excepted transaction was corrected after the exception was raised.
11. History exceptions are all linked in `exception_issue_links`; new-batch exceptions
    have no links.

Separation
12. No module outside `evaluate.py` and the generator reads a `gt_` table (enforced by
    a test that scans the source).
13. The threshold is chosen using only history data; the test batch is not read when
    fitting or choosing it.

Pipeline
14. An exception whose source system is outside the predicted issue's scope is never
    `auto_linked`, whatever its confidence.
15. An exception with KI-001's code from CR-FJORD gets `lookalike_issue_id = KI-001`,
    status `needs_review`, and a reason naming the new system.
16. An exception with a missing transaction is never `auto_linked`.
17. Confidence is between 0 and 1 and is monotonic in the evidence: adding
    `in_population` with all else equal does not lower it.
18. Impact output reports count, USD notional, by-system split, by-day split and a
    not-yet-flagged count, and the counts reconcile (by-system and by-day sum to total).
19. Impact SQL lives in `.sql` files and uses at least one CTE.
20. The investigation queue groups unknowns with count and first-seen date.
21. An impact above the configured limit creates a `pending` remediation request with
    the named approver; an approval from anyone else is refused (HTTP 403).
22. Each triaged exception has audit rows for classification, validation and action.
23. The template narrative only contains numbers and ids present in the evidence.
24. The LLM guard rejects an output containing a number or issue id not in the
    evidence and falls back to the template (tested with a fake client, no network).

Interfaces
25. All five API endpoints work under FastAPI's TestClient; bad input returns 422,
    unknown ids return 404.
26. All four CLI commands run end to end on a freshly built database.

Evaluation and engineering
27. `ret evaluate` writes every metric in section 6, and two runs give identical JSON.
28. CI runs ruff, pytest, rebuilds the data, re-runs the evaluation and fails if the
    JSON differs from the committed `results/evaluation.json`.
29. At least 25 tests, none using the network.
30. README reports the real numbers from the committed JSON, including failures and
    their causes.

Targets (reported, not gating): known-vs-unknown accuracy above 0.85, auto-link
precision above 0.95, at least 3 of 4 unknown families surfaced. If the system misses
these, the README says so and explains why.

## 8. Engineering

- Python 3.12, `src/` layout, package `exception_triage`, entry point `ret`.
- Dependencies: fastapi, uvicorn, pydantic, scikit-learn. Optional extra: anthropic.
  Dev: pytest, httpx2, ruff.
- GitHub Actions on push and pull request.
- MIT licence, Fredrick Ilesanmi.
- README in the first person, plain, no em dashes.

## 9. Out of scope

Real regulatory rule sets, a UI, authentication on the API, multi-user concurrency,
streaming ingestion.

## 10. Changes made during the build

1. KI-002 returns only the later duplicate rows (`rn > 1`), not the original too. The
   original report is legitimate; only the duplicate needs cancelling.
2. The threshold maximises balanced accuracy rather than plain accuracy. History has
   one hidden issue in seven, the test batch has far more unknowns, and plain accuracy
   would reward a threshold that calls almost everything known.
3. Confidence is the best pair over all issues, not only in-scope ones, so the scope
   rule in 4.6 is a real guard rather than something the model already enforces.
4. Approval limits are 250 transactions or USD 1bn. With 100 or USD 50m every issue
   needed approval, which tests nothing.
5. 40% of generic-code exceptions carry a vague message. Without this every metric was
   1.0 on the first run, because each generic exception still used its family's wording.
6. Added lookalike-flag precision to the evaluation after seeing false flags.
7. The test client uses `httpx2`, which Starlette now expects.
