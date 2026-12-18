-- Run explicitly in psql autocommit, AFTER reviewing 00_preflight.
-- Never enclose this file in a transaction. No existing index is dropped.
\set ON_ERROR_STOP on
SET lock_timeout='3s';
SET statement_timeout='15min';
DO $$
DECLARE bad text;
BEGIN
  IF current_setting('server_version_num')::int < 160000 THEN
    RAISE EXCEPTION 'DP2 requires the verified PostgreSQL 16+ deployment';
  END IF;
  SELECT string_agg(c.relname,', ') INTO bad
  FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
  JOIN pg_namespace n ON n.oid=c.relnamespace
  WHERE n.nspname='public' AND c.relname LIKE 'idx\_dp2\_%' ESCAPE '\'
    AND (NOT i.indisvalid OR NOT i.indisready);
  IF bad IS NOT NULL THEN
    RAISE EXCEPTION 'Existing invalid DP2 indexes: %. Review before retrying; never silently skip.',bad;
  END IF;
END $$;

-- DP0 confirmed these account/order access paths absent. Check for equivalent
-- manually added indexes in preflight before running this versioned script.
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_decision_account_id_desc
  ON public.evaluator_decision_history(account_id,id DESC);
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_cycle_account_completed
  ON public.evaluator_cycle_history(account_id, completed_at DESC NULLS LAST, started_at DESC, cycle_id DESC);
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_cycle_account_started
  ON public.evaluator_cycle_history(account_id, started_at DESC, cycle_id DESC);

-- Exact DP1B eligibility predicate. No unsafe immutable cast of text to
-- timestamptz. DP1B continues validating ISO timestamps before attribution.
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_decision_eligible_symbol
  ON public.evaluator_decision_history(account_id, upper(symbol))
  INCLUDE (id,cycle_id,best_strategy_score,strategy_decision_confidence,strategy_setup_confidence)
  WHERE (paper_submitted IS TRUE OR filled IS TRUE
         OR lower(trim(final_decision)) IN ('trade','paper_submitted','submitted','approved'))
    AND COALESCE(best_strategy_score,strategy_decision_confidence,strategy_setup_confidence) IS NOT NULL;

-- Explicit normalized position link; legacy fallback uses the same expression
-- as DP1B and still rejects conflicting IDs in its WHERE clause.
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_management_position
  ON public.evaluator_events(account_id, position_id, event_time DESC NULLS LAST, id DESC)
  WHERE event_family='position_management';
CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_management_legacy_position
  ON public.evaluator_events(account_id,
     (COALESCE(NULLIF(payload_json->'raw_result'->>'position_id',''),
               NULLIF(payload_json->'decision'->>'position_id',''))),
     event_time DESC NULLS LAST, id DESC)
  WHERE event_family='position_management' AND NULLIF(position_id,'') IS NULL;

CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_dp2_positions_closed_month
  ON public.positions(account_id, closed_at DESC, position_id DESC)
  WHERE status='closed';

-- Refresh planner stats only after index creation; no table rewrite.
ANALYZE public.evaluator_decision_history;
ANALYZE public.evaluator_cycle_history;
ANALYZE public.evaluator_events;
ANALYZE public.positions;
SELECT c.relname,i.indisready,i.indisvalid,pg_get_indexdef(c.oid)
FROM pg_index i JOIN pg_class c ON c.oid=i.indexrelid
WHERE c.relname LIKE 'idx\_dp2\_%' ESCAPE '\' ORDER BY c.relname;
