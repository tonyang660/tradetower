-- Explicit opt-in: only Evaluator history tables receive small transactional
-- dirty-bucket markers. No triggers on Guardian/position/balance/order tables.
-- Execute in a quiet staging interval after review and 02_position_facts.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='30s';

CREATE SEQUENCE IF NOT EXISTS public.dp2_rollup_revision_seq AS bigint;
CREATE TABLE IF NOT EXISTS public.dp2_rollup_dirty (
    kind text NOT NULL CHECK (kind IN ('decision','equity')),
    account_id integer NOT NULL,
    bucket_id bigint NOT NULL,
    revision bigint NOT NULL DEFAULT nextval('public.dp2_rollup_revision_seq'),
    queued_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(kind,account_id,bucket_id)
);
CREATE INDEX IF NOT EXISTS idx_dp2_dirty_age ON public.dp2_rollup_dirty(queued_at,kind,account_id,bucket_id);
CREATE TABLE IF NOT EXISTS public.dp2_rollup_seed (
    kind text PRIMARY KEY CHECK (kind IN ('decision','equity')),
    ceiling_id bigint NOT NULL, cursor_id bigint NOT NULL DEFAULT 0,
    complete boolean NOT NULL DEFAULT false, verified boolean NOT NULL DEFAULT false,
    invalidated boolean NOT NULL DEFAULT false, updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.dp2_rollup_seed ADD COLUMN IF NOT EXISTS verified boolean NOT NULL DEFAULT false;
ALTER TABLE public.dp2_rollup_seed ADD COLUMN IF NOT EXISTS invalidated boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS public.dp2_decision_funnel_chunks (
    account_id integer NOT NULL, bucket_id bigint NOT NULL,
    decision_rows bigint NOT NULL, candidate_filter_seen bigint NOT NULL,
    no_trade bigint NOT NULL, risk_approved bigint NOT NULL, guardian_allowed bigint NOT NULL,
    paper_submitted bigint NOT NULL, filled bigint NOT NULL,
    refreshed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(account_id,bucket_id)
);
CREATE TABLE IF NOT EXISTS public.dp2_equity_day_rollups (
    account_id integer NOT NULL, bucket_id bigint NOT NULL,
    day date NOT NULL, raw_count bigint NOT NULL,
    first_snapshot_id bigint, last_snapshot_id bigint,
    first_recorded_at timestamptz, last_recorded_at timestamptz,
    open_equity numeric, close_equity numeric, min_equity numeric, max_equity numeric,
    max_intraday_drawdown_value numeric, max_intraday_drawdown_pct numeric,
    refreshed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(account_id,bucket_id)
);

CREATE OR REPLACE FUNCTION public.dp2_mark_rollup_dirty(k text,a integer,b bigint)
RETURNS void LANGUAGE sql SET search_path=pg_catalog,public AS $$
 INSERT INTO public.dp2_rollup_dirty(kind,account_id,bucket_id)
 VALUES(k,a,b)
 ON CONFLICT (kind,account_id,bucket_id) DO UPDATE SET revision=EXCLUDED.revision
$$;

CREATE OR REPLACE FUNCTION public.dp2_history_dirty_trigger()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
DECLARE
 k text := TG_ARGV[0];
 old_account integer; new_account integer; old_bucket bigint; new_bucket bigint;
BEGIN
 IF TG_OP <> 'INSERT' THEN
   old_account := OLD.account_id;
   IF k='decision' THEN old_bucket := OLD.id / 4096;
   ELSE old_bucket := ((OLD.recorded_at AT TIME ZONE 'UTC')::date - DATE '1970-01-01')::bigint;
   END IF;
 END IF;
 IF TG_OP <> 'DELETE' THEN
   new_account := NEW.account_id;
   IF k='decision' THEN new_bucket := NEW.id / 4096;
   ELSE new_bucket := ((NEW.recorded_at AT TIME ZONE 'UTC')::date - DATE '1970-01-01')::bigint;
   END IF;
 END IF;
 IF TG_OP <> 'INSERT' AND (TG_OP='DELETE' OR
        old_account IS DISTINCT FROM new_account OR old_bucket IS DISTINCT FROM new_bucket) THEN
   PERFORM public.dp2_mark_rollup_dirty(k,old_account,old_bucket);
 END IF;
 IF TG_OP <> 'DELETE' THEN
   PERFORM public.dp2_mark_rollup_dirty(k,new_account,new_bucket);
 END IF;
 RETURN NULL;
END $$;

-- TRUNCATE is not part of DP2 maintenance. If an external operator does it,
-- fail closed until an explicitly reviewed re-seed, rather than reading stale
-- chunks. Direct source bulk changes with disabled triggers also require re-seed.
CREATE OR REPLACE FUNCTION public.dp2_invalidate_rollup_trigger()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
BEGIN
  UPDATE public.dp2_rollup_seed SET invalidated=true,verified=false,complete=false,updated_at=now()
  WHERE kind=TG_ARGV[0];
  RETURN NULL;
END $$;

-- Attaching triggers and recording the existing source high-water marks happens
-- atomically. All later INSERT/UPDATE/DELETE changes mark the bucket in the
-- same transaction. No historical full-table write/backfill is run here.
DROP TRIGGER IF EXISTS dp2_decision_dirty ON public.evaluator_decision_history;
CREATE TRIGGER dp2_decision_dirty AFTER INSERT OR UPDATE OR DELETE ON public.evaluator_decision_history
FOR EACH ROW EXECUTE FUNCTION public.dp2_history_dirty_trigger('decision');
DROP TRIGGER IF EXISTS dp2_equity_dirty ON public.evaluator_equity_history;
CREATE TRIGGER dp2_equity_dirty AFTER INSERT OR UPDATE OR DELETE ON public.evaluator_equity_history
FOR EACH ROW EXECUTE FUNCTION public.dp2_history_dirty_trigger('equity');

DROP TRIGGER IF EXISTS dp2_decision_truncate ON public.evaluator_decision_history;
CREATE TRIGGER dp2_decision_truncate AFTER TRUNCATE ON public.evaluator_decision_history
FOR EACH STATEMENT EXECUTE FUNCTION public.dp2_invalidate_rollup_trigger('decision');
DROP TRIGGER IF EXISTS dp2_equity_truncate ON public.evaluator_equity_history;
CREATE TRIGGER dp2_equity_truncate AFTER TRUNCATE ON public.evaluator_equity_history
FOR EACH STATEMENT EXECUTE FUNCTION public.dp2_invalidate_rollup_trigger('equity');

INSERT INTO public.dp2_rollup_seed(kind,ceiling_id)
SELECT 'decision',COALESCE(max(id),0) FROM public.evaluator_decision_history
ON CONFLICT (kind) DO NOTHING;
INSERT INTO public.dp2_rollup_seed(kind,ceiling_id)
SELECT 'equity',COALESCE(max(id),0) FROM public.evaluator_equity_history
ON CONFLICT (kind) DO NOTHING;
UPDATE public.dp2_rollup_seed SET verified=false;
COMMIT;
