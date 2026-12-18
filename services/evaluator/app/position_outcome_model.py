"""Revision-validated closed-position facts. Raw evidence remains authoritative."""
import os
from analytics_read_budget import prepare_analytics_read

FACT_VERSION = "dp2_position_outcome_v1_dp1c_accounting"
ENABLED = os.getenv("DP2_POSITION_FACTS_ENABLED", "true").lower() == "true"

# One narrow read over the exact source dependencies of the DP1C ledger path.
# System row revisions change on UPDATE; IDs detect insertion/deletion.
# Facts never depend on a guessed timestamp, and aren't trusted after a
# restore/schema/formula change without clearing/rebuilding the derived model.
REVISION_SQL = """
WITH targets AS MATERIALIZED (
    SELECT position_id, xmin::text AS position_rev
    FROM positions WHERE account_id = %(account_id)s
      AND position_id = ANY(%(ids)s) AND status = 'closed'
), ledger AS MATERIALIZED (
    SELECT pe.position_id, pe.position_event_id, pe.xmin::text AS event_rev, pe.execution_id
    FROM position_events pe JOIN targets t USING (position_id)
    WHERE pe.account_id = %(account_id)s
), event_versions AS (
    SELECT position_id, md5(string_agg(position_event_id::text || ':' || event_rev,
                                     ',' ORDER BY position_event_id)) AS rev
    FROM ledger GROUP BY position_id
), executions AS (
    SELECT DISTINCT l.position_id, er.execution_id, er.xmin::text AS execution_rev
    FROM ledger l JOIN execution_reports er ON er.execution_id = l.execution_id
    WHERE er.account_id = %(account_id)s
), execution_versions AS (
    SELECT position_id, md5(string_agg(execution_id::text || ':' || execution_rev,
                                      ',' ORDER BY execution_id)) AS rev
    FROM executions GROUP BY position_id
)
SELECT t.position_id,
       md5(t.position_rev || '|' || coalesce(e.rev,'') || '|' || coalesce(x.rev,'')) AS source_revision,
       f.source_revision, f.model_version, f.outcome_json
FROM targets t
LEFT JOIN event_versions e USING (position_id)
LEFT JOIN execution_versions x USING (position_id)
LEFT JOIN dp2_position_outcomes f ON f.position_id = t.position_id
                                AND f.account_id = %(account_id)s
"""

def model_available(cur):
    if not ENABLED:
        return False
    prepare_analytics_read(cur)
    cur.execute("""
        SELECT to_regclass('public.dp2_position_outcomes') IS NOT NULL
          AND NOT EXISTS (SELECT 1 FROM information_schema.columns
                          WHERE table_schema='public' AND table_name='execution_reports'
                            AND column_name='details_json')
    """)
    # On a different execution-cost schema, fall back to DP1C reconstruction.
    return bool(cur.fetchone()[0])

def read_revisions(cur, account_id, ids):
    if not ids:
        return {}
    prepare_analytics_read(cur)
    cur.execute(REVISION_SQL, {"account_id": account_id, "ids": ids})
    return {int(r[0]): (r[1], r[2], r[3], r[4]) for r in cur.fetchall()}

def validated_fact(account_id, position_id, record):
    if not record:
        return None
    current, stored, version, outcome = record
    if (current != stored or version != FACT_VERSION or not isinstance(outcome, dict)
        or outcome.get("account_id") != account_id or outcome.get("position_id") != position_id
        or outcome.get("status") != "closed"):
        return None
    return outcome

def read_position_facts(cur, account_id, positions):
    ids = [p["position_id"] for p in positions if p["status"] == "closed"]
    if not ids or not model_available(cur):
        return {}
    revisions = read_revisions(cur, account_id, ids)
    result = {}
    for pid, record in revisions.items():
        item = validated_fact(account_id, pid, record)
        if item is not None:
            result[pid] = item
    return result
