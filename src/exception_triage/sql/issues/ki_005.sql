-- KI-005: notional zero or negative in IR-CEDAR.
SELECT txn_id
FROM transactions
WHERE source_system IN ('IR-CEDAR')
  AND notional <= 0
