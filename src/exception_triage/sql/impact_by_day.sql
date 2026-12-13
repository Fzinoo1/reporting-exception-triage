{base}
, by_day AS (
    SELECT
        trade_date,
        count(*)          AS impacted_count,
        sum(notional_usd) AS impacted_notional_usd,
        sum(not_flagged)  AS not_flagged_count
    FROM impacted_flags
    GROUP BY trade_date
)
SELECT
    trade_date,
    impacted_count,
    impacted_notional_usd,
    not_flagged_count,
    sum(impacted_count) OVER (ORDER BY trade_date
                              ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        AS cumulative_count
FROM by_day
ORDER BY trade_date
