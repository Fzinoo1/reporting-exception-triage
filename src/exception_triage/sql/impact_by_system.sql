{base}
, by_system AS (
    SELECT
        source_system,
        count(*)          AS impacted_count,
        sum(notional_usd) AS impacted_notional_usd,
        sum(not_flagged)  AS not_flagged_count
    FROM impacted_flags
    GROUP BY source_system
)
SELECT
    source_system,
    impacted_count,
    impacted_notional_usd,
    not_flagged_count,
    round(1.0 * impacted_count / sum(impacted_count) OVER (), 4) AS share_of_impacted
FROM by_system
ORDER BY impacted_count DESC, source_system
