"""Exact lifetime funnel using verified clean chunks plus bounded dirty raw reads."""
import os
from analytics_read_budget import prepare_analytics_read
from db import get_conn

CHUNK_SIZE = 4096
MAX_DIRTY_CHUNKS = 8
ENABLED = os.getenv("DP2_DECISION_ROLLUP_ENABLED","true").lower() == "true"
COUNTER_KEYS = ("decision_rows","candidate_filter_seen","no_trade","risk_approved",
                "guardian_allowed","paper_submitted","filled")
# Exactly the legacy funnel convention (all rows, candidate_score not null,
# final_decision no_trade/observe and booleans). Prefix aliases for join query.
COUNTERS = """
COUNT(*) AS decision_rows,
COUNT(*) FILTER (WHERE d.candidate_score IS NOT NULL) AS candidate_filter_seen,
COUNT(*) FILTER (WHERE d.final_decision IN ('no_trade','observe')) AS no_trade,
COUNT(*) FILTER (WHERE d.risk_approved IS TRUE) AS risk_approved,
COUNT(*) FILTER (WHERE d.guardian_allowed IS TRUE) AS guardian_allowed,
COUNT(*) FILTER (WHERE d.paper_submitted IS TRUE) AS paper_submitted,
COUNT(*) FILTER (WHERE d.filled IS TRUE) AS filled
"""

def raw_funnel(cur, account_id):
    prepare_analytics_read(cur)
    cur.execute(f"SELECT {COUNTERS} FROM evaluator_decision_history d WHERE d.account_id=%s",(account_id,))
    return dict(zip(COUNTER_KEYS,map(int,cur.fetchone())))

def try_rollup(cur, account_id):
    if not ENABLED:
        return None
    prepare_analytics_read(cur)
    cur.execute("""
      SELECT to_regclass('public.dp2_rollup_seed') IS NOT NULL
          AND to_regclass('public.dp2_decision_funnel_chunks') IS NOT NULL
          AND to_regclass('public.dp2_rollup_dirty') IS NOT NULL
          AND EXISTS (
             SELECT 1 FROM pg_trigger t
             WHERE t.tgrelid='public.evaluator_decision_history'::regclass
               AND t.tgname='dp2_decision_dirty' AND t.tgenabled IN ('O','A')
          )
    """)
    if not cur.fetchone()[0]:
        return None
    prepare_analytics_read(cur)
    cur.execute("SELECT complete AND verified AND NOT invalidated FROM dp2_rollup_seed WHERE kind='decision'")
    row = cur.fetchone()
    if not row or not row[0]:
        return None
    prepare_analytics_read(cur)
    cur.execute("""SELECT bucket_id FROM dp2_rollup_dirty
                    WHERE kind='decision' AND account_id=%s LIMIT %s""",
                (account_id,MAX_DIRTY_CHUNKS+1))
    dirty = [int(row[0]) for row in cur.fetchall()]
    if len(dirty)>MAX_DIRTY_CHUNKS:
        return None
    # One repeatable-read snapshot covers the state, dirty markers, raw
    # dirty ranges and clean materialized counts. Never double count a chunk.
    sums = ", ".join(f"COALESCE(SUM({key}),0)" for key in COUNTER_KEYS)
    prepare_analytics_read(cur)
    cur.execute(f"""
       SELECT {sums} FROM dp2_decision_funnel_chunks
       WHERE account_id=%s AND NOT (bucket_id=ANY(%s::bigint[]))
    """,(account_id,dirty))
    clean = list(map(int,cur.fetchone()))
    for bucket in dirty:
        prepare_analytics_read(cur)
        cur.execute(f"""SELECT {COUNTERS} FROM evaluator_decision_history d
            WHERE d.account_id=%s AND d.id >= %s AND d.id < %s""",
            (account_id,bucket*CHUNK_SIZE,(bucket+1)*CHUNK_SIZE))
        clean = [a+int(b) for a,b in zip(clean,cur.fetchone())]
    return dict(zip(COUNTER_KEYS,clean)),len(dirty)

def get_funnel(account_id):
    with get_conn() as conn, conn.transaction(), conn.cursor() as cur:
        cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        result = try_rollup(cur,account_id)
        if result is None:
            return raw_funnel(cur,account_id), {"source":"raw","dirty_chunks":None}
        funnel,dirty = result
        return funnel,{"source":"dp2_clean_chunks_plus_dirty_raw","dirty_chunks":dirty}
