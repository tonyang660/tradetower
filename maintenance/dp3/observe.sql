-- DP3 read-only before/after evidence. Estimated counts, not exact counts.
\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL statement_timeout='8s';
SELECT now() AS observed_at, current_database(), current_setting('server_version') AS server_version;
SELECT relname,n_live_tup AS estimated_rows,n_dead_tup AS estimated_dead_rows,
       pg_size_pretty(pg_total_relation_size(relid)) AS total_size,
       seq_scan,idx_scan
FROM pg_stat_user_tables
WHERE relname IN ('evaluator_decision_history','evaluator_cycle_history','evaluator_equity_history',
                  'evaluator_events','positions','orders','position_events','execution_reports','trades',
                  'dp2_position_outcomes','dp2_decision_funnel_chunks','dp2_equity_day_rollups',
                  'dp2_rollup_dirty','dp2_rollup_seed')
   OR relname LIKE 'backtest%'
ORDER BY relname;
SELECT a.account_id, e.id AS latest_equity_id,e.recorded_at AS latest_equity_at,
       c.cycle_id AS latest_cycle_id,c.started_at,c.completed_at
FROM accounts a
LEFT JOIN LATERAL (
 SELECT id,recorded_at FROM evaluator_equity_history WHERE account_id=a.account_id
 ORDER BY recorded_at DESC,id DESC LIMIT 1
) e ON true
LEFT JOIN LATERAL (
 SELECT cycle_id,started_at,completed_at FROM evaluator_cycle_history WHERE account_id=a.account_id
 ORDER BY started_at DESC,cycle_id DESC LIMIT 1
) c ON true
ORDER BY a.account_id;
SELECT datname,numbackends,xact_commit,xact_rollback,blks_read,blks_hit,temp_files,temp_bytes,deadlocks,stats_reset
FROM pg_stat_database WHERE datname=current_database();
SELECT c.relname AS index_name,i.indisready,i.indisvalid,pg_size_pretty(pg_relation_size(c.oid)) AS index_size
FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
WHERE c.relname LIKE 'idx\_dp2\_%' ESCAPE '\' ORDER BY c.relname;
SELECT to_regclass('public.dp2_position_outcomes') IS NOT NULL AS has_position_facts,
       to_regclass('public.dp2_rollup_seed') IS NOT NULL AND to_regclass('public.dp2_rollup_dirty') IS NOT NULL AS has_rollups
\gset
\if :has_position_facts
SELECT account_id,count(*) AS stored_facts,max(refreshed_at) AS last_fact_update
FROM dp2_position_outcomes GROUP BY account_id ORDER BY account_id;
\endif
\if :has_rollups
SELECT kind,ceiling_id,cursor_id,complete,verified,invalidated,updated_at FROM dp2_rollup_seed ORDER BY kind;
SELECT kind,account_id,count(*) AS dirty_buckets,min(queued_at) AS oldest_queued
FROM dp2_rollup_dirty GROUP BY kind,account_id ORDER BY kind,account_id;
SELECT tgname,tgenabled FROM pg_trigger
WHERE tgname IN ('dp2_decision_dirty','dp2_equity_dirty','dp2_decision_truncate','dp2_equity_truncate')
ORDER BY tgname;
\endif
COMMIT;
