"""Seeded synthetic data generator.

Everything produced here is invented: firms, LEIs, UTIs, venues, systems,
rejection codes and messages. Nothing implements real regulatory validation.

The unknown defect families and the message templates live only in this
module. The pipeline never imports them.
"""

from __future__ import annotations

import json
import random
import string
from datetime import date, datetime, timedelta
from pathlib import Path

from .db import apply_schema, connect
from .issues import GENERIC_CODE, KNOWN_ISSUES

START = date(2026, 1, 5)  # a Monday
N_DAYS = 60
HISTORY_DAYS = 45
TXNS_PER_DAY = 1000
EXCEPTION_RATE = 0.60
GENERIC_RATE = 0.25
CORRECTION_RATE = 0.08
ORPHAN_RATE = 0.02
AMEND_RATE = 0.03

SYSTEMS = [
    ("EQ-ALPHA", "equity"),
    ("EQ-BRAVO", "equity"),
    ("IR-CEDAR", "rates"),
    ("IR-DELTA", "rates"),
    ("CR-EMBER", "credit"),
    ("CR-FJORD", "credit"),
    ("FX-GALE", "fx"),
    ("FX-HARBOR", "fx"),
    ("CO-IRIS", "commodity"),
    ("CO-JUNO", "commodity"),
]

ASSET = {
    "equity": dict(
        venues=["XQAA", "XQBB", "XQCC", "XOFF"],
        ccys=["USD", "EUR", "GBP"],
        notional=(5e4, 2e6),
        price=(5.0, 500.0),
        mat=(2, 2),
    ),
    "rates": dict(
        venues=["XRDD", "XREE", "XOFF"],
        ccys=["USD", "EUR", "GBP", "JPY"],
        notional=(5e6, 1e8),
        price=(90.0, 110.0),
        mat=(365, 3650),
    ),
    "credit": dict(
        venues=["XCFF", "XCGG", "XOFF"],
        ccys=["USD", "EUR"],
        notional=(1e6, 2.5e7),
        price=(60.0, 120.0),
        mat=(365, 1825),
    ),
    "fx": dict(
        venues=["XFHH", "XFII", "XOFF"],
        ccys=["USD", "EUR", "GBP", "JPY", "CHF"],
        notional=(1e6, 2e7),
        price=(0.5, 1.6),
        mat=(2, 365),
    ),
    "commodity": dict(
        venues=["XMJJ", "XMKK", "XOFF"],
        ccys=["USD", "EUR"],
        notional=(1e5, 5e6),
        price=(20.0, 2000.0),
        mat=(30, 720),
    ),
}

FX_RATES = {"USD": 1.0, "EUR": 1.08, "GBP": 1.27, "JPY": 0.0067, "CHF": 1.12}
BAD_CCY = {"USD": ["US$", "usd", "DOLLAR"], "EUR": ["EURO", "eur", "Eur"]}

# family -> (system, code, rate, first trade day, last trade day, correctable)
FAMILIES: dict[str, dict] = {
    "KI-001": dict(system="CR-EMBER", code="RX-110", rate=0.04, days=(1, 60), fix=True),
    "KI-002": dict(system="EQ-ALPHA", code="RX-120", rate=0.03, days=(1, 60), fix=False),
    "KI-003": dict(system="FX-GALE", code="RX-130", rate=0.04, days=(1, 56), fix=False),
    "KI-004": dict(system="IR-CEDAR", code="RX-140", rate=0.04, days=(1, 60), fix=True),
    "KI-005": dict(system="IR-CEDAR", code="RX-150", rate=0.04, days=(1, 60), fix=True),
    "KI-006": dict(system="CO-IRIS", code="RX-160", rate=0.04, days=(1, 60), fix=True),
    "KI-007": dict(system="EQ-BRAVO", code="RX-170", rate=0.04, days=(1, 60), fix=True),
    # Unknown families: new batch only, not in the known-issue list.
    "UNK-1": dict(system="CR-FJORD", code="RX-110", rate=0.05, days=(46, 60), fix=True),
    "UNK-2": dict(system="IR-CEDAR", code="RX-180", rate=0.05, days=(46, 60), fix=True),
    "UNK-3": dict(system="CO-JUNO", code="RX-190", rate=0.05, days=(47, 60), fix=False),
    "UNK-4": dict(system="FX-HARBOR", code="RX-195", rate=0.05, days=(46, 60), fix=True),
}

LEI_TEMPLATES = [
    "Counterparty LEI '{lei}' has invalid length",
    "LEI of the other counterparty failed format check: {lei}",
    "Rejected: counterparty identifier {lei} is not 20 characters",
    "Invalid counterparty LEI format on UTI {uti}",
    "Other counterparty LEI looks truncated, value {lei}",
]

TEMPLATES: dict[str, list[str]] = {
    "KI-001": LEI_TEMPLATES,
    "UNK-1": LEI_TEMPLATES,  # same wording as KI-001, different system
    "KI-002": [
        "Duplicate UTI {uti} already reported",
        "UTI {uti} not unique: a NEW report for this trade exists",
        "Rejected as duplicate submission for UTI {uti}",
        "Trade with UTI {uti} reported more than once",
        "Duplicate report detected, uti={uti}",
    ],
    "KI-003": [
        "Report submitted {days} business days after trade date {td}",
        "Late report: reporting deadline for trade on {td} missed",
        "Submission outside reporting window ({days} days late)",
        "Report for UTI {uti} received after T+1 deadline",
        "Reporting timeliness breach, trade date {td}",
    ],
    "KI-004": [
        "Maturity date {mat} is earlier than trade date {td}",
        "Invalid maturity: {mat} precedes execution date",
        "Maturity date before trade date for UTI {uti}",
        "Date consistency check failed: maturity {mat} < trade {td}",
        "Rejected, expiry date earlier than trade date",
    ],
    "KI-005": [
        "Notional amount {notional} must be positive",
        "Invalid notional {notional}: zero or negative not allowed",
        "Notional check failed for UTI {uti}",
        "Rejected: non-positive notional reported",
        "Notional value {notional} below minimum",
    ],
    "KI-006": [
        "Currency '{ccy}' is not a recognised currency code",
        "Invalid notional currency {ccy}",
        "Currency code {ccy} failed format validation",
        "Unrecognised currency on UTI {uti}: {ccy}",
        "Rejected: notional currency not in code list",
    ],
    "KI-007": [
        "Venue of execution is missing",
        "Execution venue field blank for UTI {uti}",
        "Rejected: venue not populated",
        "Mandatory field venue empty",
        "No execution venue provided on report",
    ],
    "UNK-2": [
        "Price reported as {price} for UTI {uti}",
        "Price must be non-zero",
        "Invalid price: zero value on swap report",
        "Rejected: price field is zero",
        "Price check failed, value {price}",
    ],
    "UNK-3": [
        "Trade date {td} is after the reporting timestamp",
        "Execution date in the future relative to submission",
        "Trade date later than report date for UTI {uti}",
        "Rejected: trade date {td} after submission",
        "Report time precedes trade date {td}",
    ],
    "UNK-4": [
        "UTI {uti} prefix does not match reporting entity",
        "UTI generator prefix inconsistent with reporting LEI",
        "Rejected: UTI {uti} structure invalid for this entity",
        "UTI prefix mismatch on submission",
        "Reporting LEI and UTI prefix disagree for {uti}",
    ],
}

GENERIC_PREFIXES = ["", "", "Validation failed: ", "Error: ", "Record rejected. "]
VAGUE_RATE = 0.40  # share of generic-code exceptions whose text says nothing specific
VAGUE_TEMPLATES = [
    "Record failed validation",
    "Submission rejected by validation engine",
    "Validation error, see report details",
    "Report rejected for UTI {uti}",
    "Field validation failure on submission",
    "Rejected: one or more fields invalid",
]

TXN_COLS = [
    "txn_id",
    "uti",
    "action_type",
    "reporting_lei",
    "counterparty_lei",
    "source_system",
    "asset_class",
    "venue",
    "notional",
    "currency",
    "price",
    "trade_date",
    "maturity_date",
    "report_ts",
    "version",
    "corrected_ts",
]

LINKERS = ["J. Patel", "K. Mensah", "T. Ivanova"]


def business_days() -> list[date]:
    days: list[date] = []
    d = START
    while len(days) < N_DAYS:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _lei(rng: random.Random) -> str:
    alphabet = string.ascii_uppercase + string.digits
    return "".join(rng.choice(alphabet) for _ in range(18)) + f"{rng.randint(0, 99):02d}"


def _uti(rng: random.Random, reporting_lei: str) -> str:
    return f"{reporting_lei[:8]}-{rng.getrandbits(64):016X}"


def _ts(day: date, minutes: int) -> str:
    minutes = max(0, min(minutes, 23 * 60 + 59))
    return (
        datetime.combine(day, datetime.min.time())
        .replace(hour=minutes // 60, minute=minutes % 60)
        .strftime("%Y-%m-%d %H:%M:%S")
    )


def _minutes(ts: str) -> int:
    t = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S")
    return t.hour * 60 + t.minute


def _log_uniform(rng: random.Random, lo: float, hi: float) -> float:
    import math

    return math.exp(rng.uniform(math.log(lo), math.log(hi)))


def build(path: str | Path, seed: int = 7, txns_per_day: int = TXNS_PER_DAY) -> dict:
    """Build the database at ``path``. Returns a small summary."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    rng = random.Random(seed)
    days = business_days()
    day_idx = {d.isoformat(): i + 1 for i, d in enumerate(days)}

    firms = [_lei(rng) for _ in range(12)]
    counterparties = [_lei(rng) for _ in range(500)]
    system_firms = {s: rng.sample(firms, 2) for s, _ in SYSTEMS}

    rows: list[dict] = []
    has_amend: set[str] = set()
    seq = 0
    per_system = txns_per_day // len(SYSTEMS)

    def next_id() -> str:
        nonlocal seq
        seq += 1
        return f"T{seq:07d}"

    for i, d in enumerate(days, start=1):
        for system, asset in SYSTEMS:
            a = ASSET[asset]
            for _ in range(per_system):
                rep = rng.choice(system_firms[system])
                report_day = d if (i == N_DAYS or rng.random() < 0.8) else days[i]
                lo, hi = a["mat"]
                row = {
                    "txn_id": next_id(),
                    "uti": _uti(rng, rep),
                    "action_type": "NEW",
                    "reporting_lei": rep,
                    "counterparty_lei": rng.choice(counterparties),
                    "source_system": system,
                    "asset_class": asset,
                    "venue": rng.choice(a["venues"]),
                    "notional": round(_log_uniform(rng, *a["notional"]), -3),
                    "currency": rng.choice(a["ccys"]),
                    "price": round(rng.uniform(*a["price"]), 4),
                    "trade_date": d.isoformat(),
                    "maturity_date": (d + timedelta(days=rng.randint(lo, hi))).isoformat(),
                    "report_ts": _ts(report_day, rng.randint(8 * 60, 20 * 60)),
                    "version": 1,
                    "corrected_ts": None,
                }
                rows.append(row)
                if rng.random() < AMEND_RATE:
                    amend = dict(row)
                    amend["txn_id"] = next_id()
                    amend["action_type"] = "AMEND"
                    amend["price"] = round(row["price"] * rng.uniform(0.98, 1.02), 4)
                    amend["report_ts"] = _ts(
                        report_day, _minutes(row["report_ts"]) + rng.randint(30, 240)
                    )
                    rows.append(amend)
                    has_amend.add(row["txn_id"])

    by_id = {r["txn_id"]: r for r in rows}
    defective: set[str] = set()
    gt_defect: list[tuple[str, str]] = []  # (txn_id, family) in creation order
    originals: dict[str, dict] = {}
    extra_rows: list[dict] = []

    for family, spec in FAMILIES.items():
        first, last = spec["days"]
        candidates = [
            r
            for r in rows
            if r["source_system"] == spec["system"]
            and r["action_type"] == "NEW"
            and r["txn_id"] not in has_amend
            and r["txn_id"] not in defective
            and first <= day_idx[r["trade_date"]] <= last
        ]
        chosen = rng.sample(candidates, round(spec["rate"] * len(candidates)))
        chosen.sort(key=lambda r: r["txn_id"])
        for r in chosen:
            defective.add(r["txn_id"])
            originals[r["txn_id"]] = dict(r)
            target = _apply_defect(rng, family, r, days, day_idx, next_id)
            if target is not r:
                extra_rows.append(target)
                defective.add(target["txn_id"])
            gt_defect.append((target["txn_id"], family))

    rows.extend(extra_rows)
    for r in extra_rows:
        by_id[r["txn_id"]] = r

    # Exceptions for about 60% of defective transactions.
    exceptions: list[dict] = []
    for txn_id, family in gt_defect:
        if rng.random() >= EXCEPTION_RATE:
            continue
        r = by_id[txn_id]
        report_day = date.fromisoformat(r["report_ts"][:10])
        raised = _ts(report_day, _minutes(r["report_ts"]) + rng.randint(3, 90))
        generic = rng.random() < GENERIC_RATE
        code = GENERIC_CODE if generic else FAMILIES[family]["code"]
        message = _message(rng, family, r, day_idx, generic)
        exceptions.append(
            {
                "txn_id": txn_id,
                "source_system": r["source_system"],
                "rejection_code": code,
                "message": message,
                "raised_ts": raised,
                "family": family,
                "batch": "new" if day_idx[raised[:10]] > HISTORY_DAYS else "history",
            }
        )

    exceptions.sort(key=lambda e: (e["raised_ts"], e["txn_id"]))
    for n, e in enumerate(exceptions, start=1):
        e["exception_id"] = f"E{n:06d}"

    # Corrections after the exception was raised.
    versions: list[dict] = []
    corrected: set[str] = set()
    for e in exceptions:
        spec = FAMILIES[e["family"]]
        if not spec["fix"] or e["txn_id"] in corrected or rng.random() >= CORRECTION_RATE:
            continue
        r = by_id[e["txn_id"]]
        raised = datetime.strptime(e["raised_ts"], "%Y-%m-%d %H:%M:%S")
        corrected_ts = (raised + timedelta(hours=rng.randint(2, 48))).strftime("%Y-%m-%d %H:%M:%S")
        prior = dict(r)
        prior["valid_to_ts"] = corrected_ts
        versions.append(prior)
        fixed = originals[r["txn_id"]]
        for k in (
            "uti",
            "counterparty_lei",
            "venue",
            "notional",
            "currency",
            "price",
            "maturity_date",
        ):
            r[k] = fixed[k]
        r["version"] = 2
        r["corrected_ts"] = corrected_ts
        corrected.add(r["txn_id"])

    # A few exceptions point at transactions that are missing from the table.
    orphan_seq = 0
    for e in exceptions:
        if rng.random() < ORPHAN_RATE:
            orphan_seq += 1
            e["txn_id"] = f"T9{orphan_seq:06d}"

    conn = connect(path)
    apply_schema(conn)
    with conn:
        conn.executemany(
            "INSERT INTO business_days VALUES (?, ?)",
            [(i + 1, d.isoformat()) for i, d in enumerate(days)],
        )
        conn.executemany("INSERT INTO source_systems VALUES (?, ?)", SYSTEMS)
        conn.executemany("INSERT INTO fx_rates VALUES (?, ?)", sorted(FX_RATES.items()))
        conn.executemany(
            f"INSERT INTO transactions ({', '.join(TXN_COLS)}) "
            f"VALUES ({', '.join('?' * len(TXN_COLS))})",
            [tuple(r[c] for c in TXN_COLS) for r in rows],
        )
        vcols = TXN_COLS + ["valid_to_ts"]
        conn.executemany(
            f"INSERT INTO transaction_versions ({', '.join(vcols)}) "
            f"VALUES ({', '.join('?' * len(vcols))})",
            [tuple(v[c] for c in vcols) for v in versions],
        )
        conn.executemany(
            "INSERT INTO known_issues VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    k["issue_id"],
                    k["title"],
                    k["root_cause"],
                    json.dumps(k["scope_systems"]),
                    k["rejection_code"],
                    k["remediation"],
                    k["owner_team"],
                    k["approver"],
                    k["population_sql"],
                )
                for k in KNOWN_ISSUES
            ],
        )
        conn.executemany(
            "INSERT INTO exceptions VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    e["exception_id"],
                    e["txn_id"],
                    e["source_system"],
                    e["rejection_code"],
                    e["message"],
                    e["raised_ts"],
                    e["batch"],
                )
                for e in exceptions
            ],
        )
        conn.executemany(
            "INSERT INTO exception_issue_links VALUES (?, ?, ?, ?)",
            [
                (e["exception_id"], e["family"], LINKERS[n % len(LINKERS)], e["raised_ts"])
                for n, e in enumerate(exceptions)
                if e["batch"] == "history"
            ],
        )
        conn.executemany(
            "INSERT INTO gt_transaction_defect VALUES (?, ?, ?)",
            [(t, f, int(t in corrected)) for t, f in gt_defect],
        )
        conn.executemany(
            "INSERT INTO gt_exception_family VALUES (?, ?)",
            [(e["exception_id"], e["family"]) for e in exceptions],
        )
    conn.close()
    return {
        "transactions": len(rows),
        "defective": len(gt_defect),
        "exceptions": len(exceptions),
        "new_batch": sum(e["batch"] == "new" for e in exceptions),
        "corrected": len(corrected),
        "orphans": orphan_seq,
    }


def _apply_defect(rng, family, r, days, day_idx, next_id) -> dict:
    """Mutate ``r`` (or return a new duplicate row) to plant ``family``'s defect."""
    if family in ("KI-001", "UNK-1"):
        r["counterparty_lei"] = r["counterparty_lei"][:19]
    elif family == "KI-002":
        dup = dict(r)
        dup["txn_id"] = next_id()
        report_day = date.fromisoformat(r["report_ts"][:10])
        dup["report_ts"] = _ts(report_day, _minutes(r["report_ts"]) + rng.randint(5, 120))
        if dup["report_ts"] <= r["report_ts"]:
            r["report_ts"] = _ts(report_day, _minutes(r["report_ts"]) - 10)
        return dup
    elif family == "KI-003":
        idx = day_idx[r["trade_date"]] + rng.randint(2, 4)
        r["report_ts"] = _ts(days[idx - 1], rng.randint(8 * 60, 20 * 60))
    elif family == "KI-004":
        trade = date.fromisoformat(r["trade_date"])
        r["maturity_date"] = (trade - timedelta(days=rng.randint(1, 400))).isoformat()
    elif family == "KI-005":
        r["notional"] = 0.0 if rng.random() < 0.5 else -r["notional"]
    elif family == "KI-006":
        base = r["currency"] if r["currency"] in BAD_CCY else "USD"
        r["currency"] = rng.choice(BAD_CCY[base])
    elif family == "KI-007":
        r["venue"] = "" if rng.random() < 0.5 else None
    elif family == "UNK-2":
        r["price"] = 0.0
    elif family == "UNK-3":
        idx = day_idx[r["trade_date"]] - 1
        r["report_ts"] = _ts(days[idx - 1], rng.randint(8 * 60, 20 * 60))
    elif family == "UNK-4":
        r["uti"] = f"{_lei(rng)[:8]}-{r['uti'][9:]}"
    return r


def _message(rng, family, r, day_idx, generic) -> str:
    days_late = day_idx[r["report_ts"][:10]] - day_idx[r["trade_date"]]
    values = {
        "lei": r["counterparty_lei"],
        "uti": r["uti"],
        "td": r["trade_date"],
        "mat": r["maturity_date"],
        "notional": f"{r['notional']:.0f}",
        "ccy": r["currency"],
        "price": f"{r['price']:g}",
        "days": days_late,
    }
    if generic and rng.random() < VAGUE_RATE:
        text = rng.choice(VAGUE_TEMPLATES).format(**values)
    else:
        text = rng.choice(TEMPLATES[family]).format(**values)
        if generic:
            text = rng.choice(GENERIC_PREFIXES) + text
    if rng.random() < 0.3:
        text = f"[{r['source_system']}] {text}"
    return text
