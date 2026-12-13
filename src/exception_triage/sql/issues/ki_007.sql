-- KI-007: execution venue blank in EQ-BRAVO.
SELECT txn_id
FROM transactions
WHERE source_system IN ('EQ-BRAVO')
  AND (venue IS NULL OR trim(venue) = '')
