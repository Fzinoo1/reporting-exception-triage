-- KI-002: the same trade booked twice with the same UTI in EQ-ALPHA.
-- Only NEW reports are compared, so an AMEND sharing a UTI is not a duplicate.
-- The first report of a UTI is the original; every later NEW report is impacted.
WITH new_reports AS (
    SELECT
        txn_id,
        ROW_NUMBER() OVER (PARTITION BY uti ORDER BY report_ts, txn_id) AS rn
    FROM transactions
    WHERE source_system IN ('EQ-ALPHA')
      AND action_type = 'NEW'
)
SELECT txn_id
FROM new_reports
WHERE rn > 1
