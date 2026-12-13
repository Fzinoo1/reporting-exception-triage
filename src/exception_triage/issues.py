"""Known-issue catalogue. Codes, systems, teams and people are invented."""

from __future__ import annotations

GENERIC_CODE = "RX-000"

KNOWN_ISSUES: list[dict] = [
    {
        "issue_id": "KI-001",
        "title": "Truncated counterparty LEI",
        "root_cause": "A field-length mapping in the credit booking feed drops the last "
        "character of the counterparty LEI.",
        "scope_systems": ["CR-EMBER"],
        "rejection_code": "RX-110",
        "remediation": "Fix the field-length mapping in the CR-EMBER feed, then resubmit "
        "impacted reports with the full LEI from the static data store.",
        "owner_team": "Credit Reporting Tech",
        "approver": "A. Okafor",
        "population_sql": "issues/ki_001.sql",
    },
    {
        "issue_id": "KI-002",
        "title": "Duplicate UTI on new trade reports",
        "root_cause": "A retry in the EQ-ALPHA gateway re-sends a NEW report after a "
        "timeout, so the same trade is reported twice under one UTI.",
        "scope_systems": ["EQ-ALPHA"],
        "rejection_code": "RX-120",
        "remediation": "Make the gateway retry idempotent on UTI and cancel the later "
        "duplicate report for each impacted UTI.",
        "owner_team": "Equities Reporting Tech",
        "approver": "M. Lindqvist",
        "population_sql": "issues/ki_002.sql",
    },
    {
        "issue_id": "KI-003",
        "title": "Late reporting from FX-GALE",
        "root_cause": "A batch job in FX-GALE holds reports when an upstream cut-off is "
        "missed and releases them days later.",
        "scope_systems": ["FX-GALE"],
        "rejection_code": "RX-130",
        "remediation": "Move the FX-GALE release job to an intraday schedule and file a "
        "late-reporting record for each impacted trade.",
        "owner_team": "FX Reporting Ops",
        "approver": "R. Chen",
        "population_sql": "issues/ki_003.sql",
    },
    {
        "issue_id": "KI-004",
        "title": "Maturity date before trade date",
        "root_cause": "IR-CEDAR swaps day and month when parsing maturity dates from a "
        "legacy template.",
        "scope_systems": ["IR-CEDAR"],
        "rejection_code": "RX-140",
        "remediation": "Correct the date parser in IR-CEDAR and resubmit impacted reports "
        "with the maturity date from the trade confirmation.",
        "owner_team": "Rates Reporting Tech",
        "approver": "S. Haddad",
        "population_sql": "issues/ki_004.sql",
    },
    {
        "issue_id": "KI-005",
        "title": "Zero or negative notional",
        "root_cause": "IR-CEDAR carries the sign of the pay leg into the notional field "
        "and defaults missing notionals to zero.",
        "scope_systems": ["IR-CEDAR"],
        "rejection_code": "RX-150",
        "remediation": "Report the absolute notional with direction in its own field, and "
        "resubmit impacted reports with notional from the booking system.",
        "owner_team": "Rates Reporting Tech",
        "approver": "S. Haddad",
        "population_sql": "issues/ki_005.sql",
    },
    {
        "issue_id": "KI-006",
        "title": "Non-standard currency code",
        "root_cause": "CO-IRIS passes free-text currency labels from a trader blotter "
        "instead of mapping them to standard codes.",
        "scope_systems": ["CO-IRIS"],
        "rejection_code": "RX-160",
        "remediation": "Add a currency mapping table to CO-IRIS and resubmit impacted "
        "reports with mapped currency codes.",
        "owner_team": "Commodities Reporting Tech",
        "approver": "P. Novak",
        "population_sql": "issues/ki_006.sql",
    },
    {
        "issue_id": "KI-007",
        "title": "Blank execution venue",
        "root_cause": "EQ-BRAVO leaves the venue field empty for orders routed through a "
        "new broker connection.",
        "scope_systems": ["EQ-BRAVO"],
        "rejection_code": "RX-170",
        "remediation": "Populate venue from the broker execution report in EQ-BRAVO and "
        "resubmit impacted reports.",
        "owner_team": "Equities Reporting Tech",
        "approver": "L. Moreau",
        "population_sql": "issues/ki_007.sql",
    },
]

ISSUES_BY_ID = {i["issue_id"]: i for i in KNOWN_ISSUES}
ISSUE_IDS = [i["issue_id"] for i in KNOWN_ISSUES]
