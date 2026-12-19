-- Execute ONLY after /backtests/runtime confirms no active job, no DB error,
-- and no new runs will be launched until this transaction completes.
-- Run 95 is excluded intentionally; its worker owns its terminal status.
BEGIN;
SET LOCAL lock_timeout = '3s';
SET LOCAL statement_timeout = '10s';
UPDATE backtest_runs
SET status = 'failed',
    completed_at = NOW(),
    error = COALESCE(NULLIF(error, ''), CASE
       WHEN run_id IN (93, 94) THEN 'Interrupted by confirmed engine crash (exit 139); reconciled during Phase 19C HF2.'
       ELSE 'Orphaned historical run; reconciled during Phase 19C HF2.'
    END)
WHERE run_id IN (44, 54, 57, 78, 93, 94)
  AND status = 'running'
  AND completed_at IS NULL
RETURNING run_id, status, started_at, completed_at, error;
COMMIT;
