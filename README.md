# reporting-exception-triage

I built this to show how I would triage transaction-reporting exceptions: decide
whether a new rejection belongs to a known issue, find every transaction that issue
touches, collect the evidence, recommend a fix, and send anything unresolved to a
person.

**All of the data is synthetic.** A seeded generator creates it. The firms, LEIs,
UTIs, venues, source systems, people and rejection codes (`RX-110` and so on) are
invented. Nothing here implements real EMIR or MiFID II validation rules.

I wrote the spec first ([SPEC.md](SPEC.md)) and built against its 30 numbered
acceptance criteria. Section 10 of the spec lists what changed during the build.

## What it does

The pipeline runs in this order: input, classification, data retrieval,
investigation, reasoning, validation, action.

1. **Input.** An exception arrives with a transaction id, source system, rejection
   code, free-text message and timestamp. Pydantic validates it at the boundary.
2. **Classification.** For each of the seven known issues I build features:
   - whether the transaction is in the issue's SQL population, now or before a
     correction
   - whether the source system is in the issue's scope
   - whether the code matches, or is the generic `RX-000`
   - TF-IDF similarity to that issue's past exceptions
   - whether the transaction is missing

   A logistic regression turns these into a probability per issue.
3. **Data retrieval.** It loads the transaction, its earlier versions and any other
   exceptions on it.
4. **Investigation.** For a linked issue, SQL reports the impact: count, USD
   notional, split by system and day, and how many impacted transactions have never
   raised an exception.
5. **Reasoning.** It proposes a link if the best probability clears the threshold.
6. **Validation.** Plain Python rules can only downgrade a proposal:
   - Never auto-link outside the issue's scope. Instead, flag it as "looks like
     KI-00x in a new system" and send it to a person.
   - Never auto-link an exception whose transaction is missing.
7. **Action.**
   - **Remediation.** The recommended fix comes from the known issue. Above 250
     transactions or USD 1bn, the remediation needs approval from the issue's named
     approver; anyone else gets HTTP 403.
   - **Investigation queue.** Exceptions that are unknown or flagged go to a queue.
     SQL groups them into candidate new issues.
   - **Audit.** Every step writes a row to `audit_log`.
   - **Narrative.** Each result gets a template summary.

## The synthetic data

- **Transactions.** 61,946 transactions over 60 business days, from ten systems
  (two each in equity, rates, credit, FX and commodity). About 3% of trades also
  have an `AMEND` report with the same UTI.
- **Seven known defects.** Each has a root cause, scope, code, remediation and an
  SQL file that returns its population.
  - KI-004 and KI-005 are both in IR-CEDAR.
  - KI-002 (duplicate UTI) uses `ROW_NUMBER() OVER (PARTITION BY uti ...)`.
  - KI-003 (late reporting) counts business days through a calendar table.
- **Four unknown defects**, only in the last 15 days:
  - UNK-1 copies KI-001's code and wording from a different system.
  - UNK-2 sits in IR-CEDAR, next to two known issues.
  - UNK-3 and UNK-4 are new codes in systems that have no known issue.
- **Mess:**
  - Only about 60% of defective transactions raise an exception.
  - 25% of exceptions use the generic code, and 40% of those also have a vague
    message.
  - 64 transactions were corrected after their exception was raised.
  - 26 exceptions point at transactions that are not in the table.
- **History and new batch.** The first 45 days (639 exceptions) are history, already
  linked to issues. The last 15 days (414 exceptions) are the batch to triage.
- **Ground truth** is kept in `gt_` tables. A test checks that only the generator
  and the evaluation read them.

## Design decisions and why

- **Deterministic evidence first, text second.** Whether a transaction is in an
  issue's SQL population is the strongest signal I have. A message can be vague or
  wrong; the row cannot. The fitted model agrees: the in-population
  coefficient (4.96) is the largest of the eight.
- **Logistic regression for calibration.** I wanted a probability I could set a
  threshold on and check. It is small, explainable from its coefficients, and its
  calibration error on the validation split is 0.023.
- **Threshold chosen without seeing unknowns.** History has no unknown exceptions,
  so I simulate them:
  - Train on days 1 to 30.
  - On days 31 to 45, hide one known issue at a time and treat its exceptions as
    unknown.
  - Pick the threshold with the best balanced accuracy across the seven runs.

  The test batch is never read while fitting. A test proves this by scrambling the
  new batch and checking the threshold does not move.
- **Validation is separate from the model.** The scope rule is a hard rule. It does
  not depend on whether the model happened to learn it. A model can be confidently
  wrong; a rule that says "never auto-link outside scope" cannot be talked out of it.
- **SQL in `.sql` files.** Impact and queue grouping use CTEs and window functions
  (running totals, shares of total, ranking), so an analyst can read and run them
  directly.
- **A `TEMP VIEW` to check corrected rows.** To see whether a pre-correction version
  of a transaction would have matched an issue, I shadow `transactions` with a
  temporary view over `transaction_versions` and rerun the same issue query. That
  way there is one query per issue, not two.
- **Narrative.** By default the summary is a template filled only from the evidence,
  so no API key is needed. If you set `ANTHROPIC_API_KEY` and `RET_LLM=1`, it asks
  Claude instead. A guard then rejects any summary containing a number, date or id
  that is not in the evidence, and falls back to the template. The tests cover this
  with a fake client and no network.

## How to run it

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -c requirements-lock.txt -e ".[dev]"

ret build-data          # writes data/triage.db (about 2 seconds)
ret triage              # triages the new batch, prints requests and the queue
ret evaluate            # scores against ground truth, writes results/evaluation.json
ret impact KI-002       # one issue's impact

uvicorn exception_triage.api:app_from_env --factory   # API on :8000
pytest -q && ruff check .
```

API endpoints:

| Method | Path | Purpose |
|---|---|---|
| POST | `/exceptions` | Submit an exception and get its triage result |
| GET | `/exceptions/{id}` | Get a result with its evidence and narrative |
| GET | `/issues/{id}/impact` | Get an issue's impact |
| POST | `/approvals` | Record an approval or rejection |
| GET | `/investigation-queue` | List candidate new issues |

The optional Claude summary needs `pip install -e ".[llm]"`.

## Results

These numbers come from `results/evaluation.json`. CI rebuilds the data, reruns the
evaluation and fails if they change. The new batch has 414 exceptions: 252 from
known issues and 162 from the four unknown families.

| Metric | Result |
|---|---|
| Known vs unknown accuracy | 0.9976 (413 of 414) |
| Known exceptions linked to the right issue | 0.996 (251 of 252) |
| Auto-links | 245 |
| Auto-link precision | 1.0 |
| Unknown exceptions wrongly auto-linked | 0 |
| Unknown families surfaced by the queue | 4 of 4 |
| "Looks like" flags that were right | 36 of 63 (0.571) |
| UNK-1 exceptions flagged as KI-001 | 36 of 42 (0.857) |
| Threshold chosen on history | 0.33 |
| Validation calibration error (ECE) | 0.023 |

Impact SQL against the planted defects (corrected rows excluded):

| Issue | Impacted | Precision | Recall | USD notional | Never raised an exception |
|---|---|---|---|---|---|
| KI-001 | 222 | 1.0 | 1.0 | 1,606m | 106 |
| KI-002 | 174 | 1.0 | 1.0 | 94m | 73 |
| KI-003 | 217 | 1.0 | 1.0 | 1,131m | 90 |
| KI-004 | 221 | 1.0 | 1.0 | 6,008m | 103 |
| KI-005 | 213 | 1.0 | 1.0 | 2,723m | 92 |
| KI-006 | 224 | 1.0 | 1.0 | 271m | 106 |
| KI-007 | 222 | 1.0 | 1.0 | 122m | 107 |

The last column is the point of impact analysis. Close to half of the impacted
transactions never raised an exception. A team that only fixes what was flagged would
miss them.

### What it gets wrong, and why

- **One known exception missed.** E000814 belongs to KI-005, but three things went
  against it:
  - Its transaction was corrected after the exception, so it is no longer in the
    current population. It only matches on the earlier version.
  - It carries the generic code.
  - Its message is "Validation error, see report details".

  It scored 0.295, under the 0.33 threshold, and went to the queue. I think that is
  the right failure: there is almost no evidence left.
- **Six known exceptions sent to a person rather than linked.** Their transactions
  are missing from the table. The model picked the right issue for all six, and the
  validation rule held them back on purpose.
- **False "looks like" flags.** 27 of the 63 flags are wrong. Vague messages such as
  "Rejected: one or more fields invalid" appear in every issue's history, because
  every issue has some vague generic exceptions. So a vague message from an unknown
  family clears the 0.5 similarity bar against some out-of-scope issue, usually
  KI-007. These exceptions still go to a person, so nothing is wrongly linked, but
  the reason given is misleading. UNK-3 also gets flagged as KI-004 13 times, because
  "trade date after report" reads a lot like "maturity before trade date".
- **The queue splits one family.** UNK-3 shows up as two candidates: 31 exceptions
  without a lookalike and 13 flagged as KI-004. One KI-005 exception also sits in an
  IR-CEDAR group with four UNK-2 exceptions. A person would merge these quickly, but
  the grouping key is too literal.
- **The impact numbers are perfect because the data is generated from the same
  rules the SQL encodes.** In practice the hard part is writing a query that captures
  the defect. Here I wrote both sides, so those columns test the plumbing and the
  window logic, not my judgement about the defect.
- **The headline accuracy is an upper bound.** My first run scored 1.0 on everything,
  because every generic-code exception still used its family's wording. Adding vague
  messages brought out the failures above, but the data is still cleaner than real
  operations data. Real data has overlapping defects, wording that drifts over time,
  and issues that are only partly understood.

## Limits

- One seed, one synthetic world. I have not tested how the threshold behaves on other
  seeds or with a different mix of unknowns.
- The validation split has no real unknowns, so the threshold depends on the
  hide-one-issue simulation being a fair stand-in for a new defect.
- Scope is a list of systems. Real scope is often narrower, such as one product in a
  system or one booking entity.
- The API has no authentication. The approver check compares a name string, which is
  only a stand-in for real identity.
- SQLite, single process, one lock. Fine for a demo, not for concurrent use.

## What I would add next

- Run the evaluation across several seeds and report the spread, not one number.
- Raise the lookalike bar for vague messages, or require a code match, and measure
  the effect on a separate seed rather than this test batch.
- Merge queue candidates whose members are textually close, and record when a person
  merges them.
- Track how wording changes over time, and retrain on newly confirmed links with a
  holdout.
- Add an "issue closed" state, so corrected populations drop out of remediation.

## Licence

MIT, Fredrick Ilesanmi.
