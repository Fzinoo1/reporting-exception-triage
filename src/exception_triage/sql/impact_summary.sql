{base}
SELECT
    count(*)                         AS impacted_count,
    coalesce(sum(notional_usd), 0.0) AS impacted_notional_usd,
    coalesce(sum(not_flagged), 0)    AS not_flagged_count,
    min(trade_date)                  AS first_trade_date,
    max(trade_date)                  AS last_trade_date
FROM impacted_flags
