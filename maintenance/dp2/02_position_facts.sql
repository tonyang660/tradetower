-- Additive derived data only. No write triggers on positions/orders/execution.
\set ON_ERROR_STOP on
BEGIN;
SET LOCAL lock_timeout='3s';
SET LOCAL statement_timeout='30s';
CREATE TABLE IF NOT EXISTS public.dp2_position_outcomes (
    position_id integer PRIMARY KEY,
    account_id integer NOT NULL,
    closed_at timestamptz NOT NULL,
    model_version text NOT NULL,
    source_revision text NOT NULL,
    outcome_json jsonb NOT NULL,
    refreshed_at timestamptz NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(outcome_json)='object')
);
CREATE INDEX IF NOT EXISTS idx_dp2_outcomes_account_closed
 ON public.dp2_position_outcomes(account_id,closed_at DESC);
CREATE TABLE IF NOT EXISTS public.dp2_worker_progress (
    name text PRIMARY KEY, last_id bigint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO public.dp2_worker_progress(name) VALUES ('positions') ON CONFLICT DO NOTHING;
COMMIT;
