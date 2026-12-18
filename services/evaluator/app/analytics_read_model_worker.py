"""Opt-in, bounded DP2 background builder. Writes derived tables only."""
import argparse
import json
import time
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, timedelta, datetime, timezone
import psycopg

from config import POSTGRES_HOST, POSTGRES_PORT, POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD
from decision_rollup import COUNTERS, CHUNK_SIZE
from performance_v2 import fetch_positions, build_raw_position_items
from position_outcome_model import FACT_VERSION, model_available, read_revisions, validated_fact

LOCK_ID = 721819022  # only DP2 builder instances share this transaction lock
SEED_BATCH = 4096

@contextmanager
def transaction():
    with psycopg.connect(host=POSTGRES_HOST,port=POSTGRES_PORT,dbname=POSTGRES_DB,
                         user=POSTGRES_USER,password=POSTGRES_PASSWORD,autocommit=True,
                         connect_timeout=3,application_name="dp2_read_model_worker") as conn:
        with conn.transaction(), conn.cursor() as cur:
            cur.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            cur.execute("SET LOCAL statement_timeout='8s'")
            cur.execute("SET LOCAL lock_timeout='1s'")
            cur.execute("SELECT pg_try_advisory_xact_lock(%s)",(LOCK_ID,))
            yield cur if cur.fetchone()[0] else None

def position_step(batch_size):
    with transaction() as cur:
        if cur is None or not model_available(cur):
            return None
        cur.execute("SELECT last_id FROM dp2_worker_progress WHERE name='positions'")
        row = cur.fetchone()
        if not row:
            return None
        after = int(row[0])
        cur.execute("""
          SELECT position_id,account_id FROM positions
          WHERE status='closed' AND closed_at IS NOT NULL AND position_id>%s
          ORDER BY position_id LIMIT %s
        """,(after,batch_size))
        rows = cur.fetchall()
        if not rows:
            cur.execute("UPDATE dp2_worker_progress SET last_id=0,updated_at=now() WHERE name='positions'")
            return {"scanned":0,"refreshed":0,"sweep_complete":True}
        grouped = defaultdict(list)
        for pid,account in rows:
            grouped[int(account)].append(int(pid))
        refreshed=0
        for account,ids in grouped.items():
            records=read_revisions(cur,account,ids)
            stale=[pid for pid in ids if not validated_fact(account,pid,records.get(pid))]
            if not stale:
                continue
            positions=fetch_positions(account,cursor=cur,position_ids=stale)
            items=build_raw_position_items(account,positions,cur)
            for item in items:
                pid=item["position_id"]
                if item["status"]!="closed" or not item["closed_at"] or pid not in records:
                    raise RuntimeError("invalid_source_position_for_fact")
                cur.execute("""
                    INSERT INTO dp2_position_outcomes(position_id,account_id,closed_at,model_version,source_revision,outcome_json)
                    VALUES (%s,%s,%s::timestamptz,%s,%s,%s::jsonb)
                    ON CONFLICT (position_id) DO UPDATE SET account_id=EXCLUDED.account_id,
                      closed_at=EXCLUDED.closed_at,model_version=EXCLUDED.model_version,
                      source_revision=EXCLUDED.source_revision,outcome_json=EXCLUDED.outcome_json,
                      refreshed_at=now()
                """,(pid,account,item["closed_at"],FACT_VERSION,records[pid][0],
                     json.dumps(item,allow_nan=False,separators=(",",":"))))
                refreshed+=1
        cur.execute("UPDATE dp2_worker_progress SET last_id=%s,updated_at=now() WHERE name='positions'",(int(rows[-1][0]),))
        return {"scanned":len(rows),"refreshed":refreshed,"sweep_complete":False}

def rollup_available(cur,kind):
    cur.execute("""SELECT to_regclass('public.dp2_rollup_seed') IS NOT NULL
                        AND to_regclass('public.dp2_rollup_dirty') IS NOT NULL""")
    if not cur.fetchone()[0]:
        return False
    source = "evaluator_decision_history" if kind=="decision" else "evaluator_equity_history"
    trigger = "dp2_decision_dirty" if kind=="decision" else "dp2_equity_dirty"
    cur.execute("""SELECT EXISTS(SELECT 1 FROM pg_trigger
                   WHERE tgrelid=to_regclass(%s) AND tgname=%s AND tgenabled IN ('O','A'))""",
                ("public."+source,trigger))
    if not cur.fetchone()[0]:
        return False
    cur.execute("SELECT NOT invalidated FROM dp2_rollup_seed WHERE kind=%s",(kind,))
    row=cur.fetchone()
    return bool(row and row[0])

def seed_step(kind):
    # Fixed enumerated identifiers only. Keyset scan up to the persisted
    # migration-time ceiling; concurrent writes already have dirty markers.
    table,bucket = (("evaluator_decision_history","id / 4096") if kind=="decision" else
                    ("evaluator_equity_history","((recorded_at AT TIME ZONE 'UTC')::date - DATE '1970-01-01')::bigint"))
    with transaction() as cur:
        if cur is None or not rollup_available(cur,kind):
            return None
        cur.execute("SELECT ceiling_id,cursor_id,complete FROM dp2_rollup_seed WHERE kind=%s",(kind,))
        state=cur.fetchone()
        if not state or state[2]:
            return None
        ceiling,after=int(state[0]),int(state[1])
        cur.execute(f"""SELECT id,account_id,{bucket} AS bucket_id FROM {table}
                       WHERE id>%s AND id<=%s ORDER BY id LIMIT %s""",(after,ceiling,SEED_BATCH))
        rows=cur.fetchall()
        keys=sorted({(int(r[1]),int(r[2])) for r in rows})
        for account,b in keys:
            cur.execute("""INSERT INTO dp2_rollup_dirty(kind,account_id,bucket_id)
                        VALUES (%s,%s,%s) ON CONFLICT DO NOTHING""",(kind,account,b))
        last=int(rows[-1][0]) if rows else ceiling
        complete=len(rows)<SEED_BATCH or last>=ceiling
        cur.execute("""UPDATE dp2_rollup_seed SET cursor_id=%s,complete=%s,updated_at=now()
                       WHERE kind=%s""",(last,complete,kind))
        return {"seeded":len(rows),"cursor":last,"ceiling":ceiling,"complete":complete}

EQUITY_DAY_QUERY = """
WITH raw AS MATERIALIZED (
  SELECT id,recorded_at,equity FROM evaluator_equity_history
  WHERE account_id=%s AND recorded_at>=%s AND recorded_at<%s
), measured AS (
  SELECT *,max(equity) OVER(ORDER BY recorded_at,id ROWS UNBOUNDED PRECEDING) AS peak,
        row_number() OVER(ORDER BY recorded_at,id) AS first_r,
        row_number() OVER(ORDER BY recorded_at DESC,id DESC) AS last_r
  FROM raw
)
SELECT count(*),
  max(id) FILTER(WHERE first_r=1),max(id) FILTER(WHERE last_r=1),
  max(recorded_at) FILTER(WHERE first_r=1),max(recorded_at) FILTER(WHERE last_r=1),
  max(equity) FILTER(WHERE first_r=1),max(equity) FILTER(WHERE last_r=1),
  min(equity),max(equity),max(greatest(peak-equity,0)),
  max(CASE WHEN peak>0 THEN greatest(peak-equity,0)/peak*100 ELSE 0 END)
FROM measured
"""

def dirty_step(kind):
    with transaction() as cur:
        if cur is None or not rollup_available(cur,kind):
            return None
        cur.execute("""SELECT account_id,bucket_id,revision FROM dp2_rollup_dirty
                       WHERE kind=%s ORDER BY queued_at,account_id,bucket_id LIMIT 1""",(kind,))
        dirty=cur.fetchone()
        if not dirty:
            return None
        account,bucket,revision=map(int,dirty)
        if kind=="decision":
            cur.execute(f"""SELECT {COUNTERS} FROM evaluator_decision_history d
                 WHERE d.account_id=%s AND d.id>=%s AND d.id<%s""",
                        (account,bucket*CHUNK_SIZE,(bucket+1)*CHUNK_SIZE))
            counters=cur.fetchone()
        else:
            day=date(1970,1,1)+timedelta(days=bucket)
            start=datetime(day.year,day.month,day.day,tzinfo=timezone.utc)
            cur.execute(EQUITY_DAY_QUERY,(account,start,start+timedelta(days=1)))
            counters=cur.fetchone()
        # Never acknowledge an old generation. Under repeatable-read a
        # concurrent marker update causes serialization failure (rollback).
        # If a new write starts after this DELETE, its trigger will create a
        # fresh marker atomically with that source change.
        cur.execute("""DELETE FROM dp2_rollup_dirty WHERE kind=%s AND account_id=%s
                       AND bucket_id=%s AND revision=%s RETURNING revision""",
                    (kind,account,bucket,revision))
        if not cur.fetchone():
            return None
        if kind=="decision":
            cur.execute("""
              INSERT INTO dp2_decision_funnel_chunks(account_id,bucket_id,decision_rows,candidate_filter_seen,
                 no_trade,risk_approved,guardian_allowed,paper_submitted,filled)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
              ON CONFLICT (account_id,bucket_id) DO UPDATE SET decision_rows=EXCLUDED.decision_rows,
                 candidate_filter_seen=EXCLUDED.candidate_filter_seen,no_trade=EXCLUDED.no_trade,
                 risk_approved=EXCLUDED.risk_approved,guardian_allowed=EXCLUDED.guardian_allowed,
                 paper_submitted=EXCLUDED.paper_submitted,filled=EXCLUDED.filled,refreshed_at=now()
            """,(account,bucket,*counters))
        else:
            cur.execute("""
              INSERT INTO dp2_equity_day_rollups(account_id,bucket_id,day,raw_count,
                 first_snapshot_id,last_snapshot_id,first_recorded_at,last_recorded_at,
                 open_equity,close_equity,min_equity,max_equity,max_intraday_drawdown_value,max_intraday_drawdown_pct)
              VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
              ON CONFLICT (account_id,bucket_id) DO UPDATE SET day=EXCLUDED.day,raw_count=EXCLUDED.raw_count,
                first_snapshot_id=EXCLUDED.first_snapshot_id,last_snapshot_id=EXCLUDED.last_snapshot_id,
                first_recorded_at=EXCLUDED.first_recorded_at,last_recorded_at=EXCLUDED.last_recorded_at,
                open_equity=EXCLUDED.open_equity,close_equity=EXCLUDED.close_equity,
                min_equity=EXCLUDED.min_equity,max_equity=EXCLUDED.max_equity,
                max_intraday_drawdown_value=EXCLUDED.max_intraday_drawdown_value,
                max_intraday_drawdown_pct=EXCLUDED.max_intraday_drawdown_pct,refreshed_at=now()
            """,(account,bucket,day,*counters))
        return {"account_id":account,"bucket":bucket,"rows":int(counters[0])}

def run_tick(batch, decision_batches, equity_batches):
    try:
        result=position_step(batch)
        if result and result["refreshed"]:
            print(json.dumps({"position_facts":result}),flush=True)
    except Exception as exc:
        print("dp2 position step deferred:",str(exc)[:300],flush=True)
    for kind,count in (("decision",decision_batches),("equity",equity_batches)):
        seeded,processed=0,0
        for _ in range(count):
            try:
                seed=seed_step(kind)
                if seed:
                    seeded+=seed["seeded"]
                if dirty_step(kind):
                    processed+=1
                elif not seed:
                    break
            except Exception as exc:
                print(f"dp2 {kind} step deferred:",str(exc)[:300],flush=True)
                break
        if seeded or processed:
            print(json.dumps({"rollup":kind,"seed_rows":seeded,"refreshed_buckets":processed}),flush=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--watch",action="store_true")
    parser.add_argument("--interval",type=int,default=15)
    parser.add_argument("--position-batch",type=int,default=100)
    parser.add_argument("--decision-batches",type=int,default=4)
    parser.add_argument("--equity-batches",type=int,default=2)
    args=parser.parse_args()
    if not 5<=args.interval<=300 or not 1<=args.position_batch<=200 or not 0<=args.decision_batches<=8 or not 0<=args.equity_batches<=8:
        parser.error("bounded worker arguments required")
    print("DP2 incremental analytics builder; derived tables only",flush=True)
    while True:
        run_tick(args.position_batch,args.decision_batches,args.equity_batches)
        if not args.watch:
            break
        time.sleep(args.interval)

if __name__=="__main__":
    main()
