-- Group the investigation queue into candidate new issues.
WITH items AS (
    SELECT
        exception_id,
        txn_id,
        source_system,
        inferred_code,
        coalesce(lookalike_issue_id, '') AS lookalike_issue_id,
        raised_ts
    FROM investigation_items
),
grouped AS (
    SELECT
        source_system,
        inferred_code,
        lookalike_issue_id,
        count(*)               AS exception_count,
        count(DISTINCT txn_id) AS distinct_txns,
        min(raised_ts)         AS first_seen,
        max(raised_ts)         AS last_seen
    FROM items
    GROUP BY source_system, inferred_code, lookalike_issue_id
)
SELECT
    printf('CAND-%02d', ROW_NUMBER() OVER (
        ORDER BY exception_count DESC, first_seen, source_system, inferred_code
    )) AS candidate_id,
    source_system,
    inferred_code,
    nullif(lookalike_issue_id, '') AS lookalike_issue_id,
    exception_count,
    distinct_txns,
    first_seen,
    last_seen
FROM grouped
ORDER BY exception_count DESC, first_seen, source_system, inferred_code
