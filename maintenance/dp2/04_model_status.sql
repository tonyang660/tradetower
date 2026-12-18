\set ON_ERROR_STOP on
BEGIN READ ONLY;
SET LOCAL statement_timeout='8s';
SELECT name,last_id,updated_at FROM dp2_worker_progress ORDER BY name;
SELECT account_id,count(*) AS stored_position_facts,max(refreshed_at) AS last_fact_update
FROM dp2_position_outcomes GROUP BY account_id ORDER BY account_id;
SELECT kind,ceiling_id,cursor_id,complete,verified,invalidated,updated_at
FROM dp2_rollup_seed ORDER BY kind;
SELECT kind,account_id,count(*) AS dirty_buckets,min(queued_at) AS oldest_dirty
FROM dp2_rollup_dirty GROUP BY kind,account_id ORDER BY kind,account_id;
SELECT account_id,count(*) AS stored_decision_chunks,sum(decision_rows) AS stored_rows_before_dirty_overlay
FROM dp2_decision_funnel_chunks GROUP BY account_id ORDER BY account_id;
SELECT account_id,count(*) AS stored_equity_days,min(day) AS first_day,max(day) AS last_day
FROM dp2_equity_day_rollups WHERE raw_count>0 GROUP BY account_id ORDER BY account_id;
COMMIT;
