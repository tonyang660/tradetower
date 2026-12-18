\set ON_ERROR_STOP on
\echo 'DP2 live catalog, candidate plan inspection (no writes; EXPLAIN without ANALYZE)'
BEGIN READ ONLY;
SET LOCAL statement_timeout = '5s';
SELECT current_database(), current_setting('server_version');
SELECT table_name,column_name,data_type
FROM information_schema.columns
WHERE table_schema='public' AND table_name IN
('positions','position_events','execution_reports','evaluator_decision_history','evaluator_cycle_history','evaluator_events','evaluator_equity_history')
ORDER BY table_name,ordinal_position;
SELECT t.relname AS table_name, i.relname AS index_name, ix.indisvalid, ix.indisready,
       pg_size_pretty(pg_relation_size(i.oid)) AS index_size, pg_get_indexdef(i.oid) AS definition
FROM pg_index ix JOIN pg_class t ON t.oid=ix.indrelid JOIN pg_class i ON i.oid=ix.indexrelid
JOIN pg_namespace n ON t.relnamespace=n.oid
WHERE n.nspname='public' AND t.relname IN
('positions','position_events','execution_reports','evaluator_decision_history','evaluator_cycle_history','evaluator_events','evaluator_equity_history')
ORDER BY t.relname,i.relname;
SELECT relname, n_live_tup, pg_size_pretty(pg_total_relation_size(relid)) AS total_size
FROM pg_stat_user_tables WHERE relname IN
('positions','position_events','execution_reports','evaluator_decision_history','evaluator_cycle_history','evaluator_events','evaluator_equity_history')
ORDER BY n_live_tup DESC;
EXPLAIN (COSTS, VERBOSE)
SELECT id, symbol, best_strategy_score FROM evaluator_decision_history
WHERE account_id=1 ORDER BY id DESC LIMIT 500;
EXPLAIN (COSTS, VERBOSE)
SELECT cycle_id, summary_json->'strategy_engine'->'results'
FROM evaluator_cycle_history WHERE account_id=1
ORDER BY completed_at DESC NULLS LAST, started_at DESC, cycle_id DESC LIMIT 100;
EXPLAIN (COSTS, VERBOSE)
SELECT cycle_id, started_at FROM evaluator_cycle_history WHERE account_id=1
ORDER BY started_at DESC, cycle_id DESC LIMIT 1;
EXPLAIN (COSTS, VERBOSE)
SELECT id, cycle_id, best_strategy_score FROM evaluator_decision_history d
WHERE account_id=1 AND upper(symbol)='BTCUSDT'
AND (paper_submitted IS TRUE OR filled IS TRUE OR lower(trim(final_decision)) IN ('trade','paper_submitted','submitted','approved'))
AND COALESCE(best_strategy_score, strategy_decision_confidence,strategy_setup_confidence) IS NOT NULL;
EXPLAIN (COSTS, VERBOSE)
SELECT id, event_time FROM evaluator_events
WHERE account_id=2 AND event_family='position_management' AND position_id='257'
ORDER BY event_time DESC NULLS LAST, id DESC LIMIT 50;
EXPLAIN (COSTS, VERBOSE)
SELECT position_id, closed_at FROM positions WHERE account_id=2 AND status='closed'
AND closed_at >= '2026-09-01T00:00:00Z' AND closed_at < '2026-10-01T00:00:00Z'
ORDER BY closed_at DESC, position_id DESC;
COMMIT;
