-- KI-004: maturity date before trade date in IR-CEDAR.
SELECT txn_id
FROM transactions
WHERE source_system IN ('IR-CEDAR')
  AND maturity_date < trade_date
