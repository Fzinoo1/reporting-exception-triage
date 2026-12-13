-- KI-006: non-standard currency code in CO-IRIS.
SELECT txn_id
FROM transactions
WHERE source_system IN ('CO-IRIS')
  AND currency NOT IN (SELECT currency FROM fx_rates)
