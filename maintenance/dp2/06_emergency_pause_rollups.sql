-- OPTIONAL emergency rollback of trigger-based acceleration only.
-- NOT a normal deployment step. The worker can continue building position facts.
-- Invalidated models must be explicitly rebuilt and re-verified before reuse.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='30s';
ALTER TABLE public.evaluator_decision_history DISABLE TRIGGER dp2_decision_dirty;
ALTER TABLE public.evaluator_equity_history DISABLE TRIGGER dp2_equity_dirty;
UPDATE public.dp2_rollup_seed SET verified=false,invalidated=true,complete=false,updated_at=now();
COMMIT;
