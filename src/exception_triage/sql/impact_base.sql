-- Shared CTEs for impact queries. {population} is replaced by an issue's
-- population query. Notional is expressed in USD with absolute values, so a
-- negative-notional defect still counts at its size. Currencies missing from
-- fx_rates are valued at a rate of 1.
WITH population AS (
    {population}
),
impacted AS (
    SELECT
        t.txn_id,
        t.source_system,
        t.trade_date,
        abs(t.notional) * coalesce(f.usd_rate, 1.0) AS notional_usd
    FROM transactions AS t
    JOIN population AS p ON p.txn_id = t.txn_id
    LEFT JOIN fx_rates AS f ON f.currency = t.currency
),
flagged AS (
    SELECT DISTINCT txn_id FROM exceptions
),
impacted_flags AS (
    SELECT
        i.*,
        CASE WHEN fl.txn_id IS NULL THEN 1 ELSE 0 END AS not_flagged
    FROM impacted AS i
    LEFT JOIN flagged AS fl ON fl.txn_id = i.txn_id
)
