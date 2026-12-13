-- KI-001: counterparty LEI truncated to 19 characters in CR-EMBER.
SELECT txn_id
FROM transactions
WHERE source_system IN ('CR-EMBER')
  AND length(counterparty_lei) <> 20
