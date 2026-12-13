-- KI-003: late reporting in FX-GALE. A report is late when it is submitted
-- more than one business day after the trade date.
WITH reported AS (
    SELECT
        t.txn_id,
        td.day_idx AS trade_day_idx,
        rd.day_idx AS report_day_idx
    FROM transactions AS t
    JOIN business_days AS td ON td.d = t.trade_date
    JOIN business_days AS rd ON rd.d = date(t.report_ts)
    WHERE t.source_system IN ('FX-GALE')
)
SELECT txn_id
FROM reported
WHERE report_day_idx - trade_day_idx > 1
