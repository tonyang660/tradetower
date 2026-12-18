-- Explicit verification gate. One snapshot, compare all accounts including
-- non-account-table legacy IDs and all seven counters. No trading writes.
-- Run after backfill, during quiet staging. If checks fail transaction aborts.
\set ON_ERROR_STOP on
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL statement_timeout='30s';
SET LOCAL lock_timeout='2s';
DO $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM dp2_rollup_seed WHERE kind='decision' AND complete AND NOT invalidated) THEN
   RAISE EXCEPTION 'Decision seed incomplete/invalidated; keep raw read path';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgrelid='public.evaluator_decision_history'::regclass
                 AND tgname='dp2_decision_dirty' AND tgenabled IN ('O','A')) THEN
   RAISE EXCEPTION 'Decision change tracker is inactive';
 END IF;
 IF EXISTS (SELECT 1 FROM dp2_rollup_dirty WHERE kind='decision' GROUP BY account_id HAVING count(*)>8) THEN
   RAISE EXCEPTION 'Wait for the bounded worker to catch up (more than 8 dirty chunks for an account)';
 END IF;
END $$;
CREATE TEMP TABLE dp2_activation_comparison ON COMMIT DROP AS
WITH raw AS (
  SELECT account_id,count(*) AS decision_rows,
         count(*) FILTER(WHERE candidate_score IS NOT NULL) AS candidate_filter_seen,
         count(*) FILTER(WHERE final_decision IN ('no_trade','observe')) AS no_trade,
         count(*) FILTER(WHERE risk_approved IS TRUE) AS risk_approved,
         count(*) FILTER(WHERE guardian_allowed IS TRUE) AS guardian_allowed,
         count(*) FILTER(WHERE paper_submitted IS TRUE) AS paper_submitted,
         count(*) FILTER(WHERE filled IS TRUE) AS filled
  FROM evaluator_decision_history GROUP BY account_id
), clean AS (
  SELECT c.account_id,c.decision_rows,c.candidate_filter_seen,c.no_trade,c.risk_approved,c.guardian_allowed,c.paper_submitted,c.filled
  FROM dp2_decision_funnel_chunks c WHERE NOT EXISTS (
    SELECT 1 FROM dp2_rollup_dirty d WHERE d.kind='decision' AND d.account_id=c.account_id AND d.bucket_id=c.bucket_id
  )
), dirty AS (
  SELECT d.account_id,count(*) AS decision_rows,
         count(*) FILTER(WHERE d.candidate_score IS NOT NULL) AS candidate_filter_seen,
         count(*) FILTER(WHERE d.final_decision IN ('no_trade','observe')) AS no_trade,
         count(*) FILTER(WHERE d.risk_approved IS TRUE) AS risk_approved,
         count(*) FILTER(WHERE d.guardian_allowed IS TRUE) AS guardian_allowed,
         count(*) FILTER(WHERE d.paper_submitted IS TRUE) AS paper_submitted,
         count(*) FILTER(WHERE d.filled IS TRUE) AS filled
  FROM dp2_rollup_dirty k JOIN evaluator_decision_history d
   ON d.account_id=k.account_id AND d.id>=k.bucket_id*4096 AND d.id<(k.bucket_id+1)*4096
  WHERE k.kind='decision' GROUP BY d.account_id
), combined AS (
  SELECT * FROM clean UNION ALL SELECT * FROM dirty
), modeled AS (
  SELECT account_id,sum(decision_rows) AS decision_rows,sum(candidate_filter_seen) AS candidate_filter_seen,
         sum(no_trade) AS no_trade,sum(risk_approved) AS risk_approved,sum(guardian_allowed) AS guardian_allowed,
         sum(paper_submitted) AS paper_submitted,sum(filled) AS filled
  FROM combined GROUP BY account_id
)
SELECT coalesce(r.account_id,m.account_id) AS account_id,
       coalesce(r.decision_rows,0) AS raw_rows,coalesce(m.decision_rows,0) AS modeled_rows,
       ARRAY[coalesce(r.decision_rows,0),coalesce(r.candidate_filter_seen,0),coalesce(r.no_trade,0),
             coalesce(r.risk_approved,0),coalesce(r.guardian_allowed,0),coalesce(r.paper_submitted,0),coalesce(r.filled,0)]::numeric[]
       = ARRAY[coalesce(m.decision_rows,0),coalesce(m.candidate_filter_seen,0),coalesce(m.no_trade,0),
             coalesce(m.risk_approved,0),coalesce(m.guardian_allowed,0),coalesce(m.paper_submitted,0),coalesce(m.filled,0)] AS exact_match
FROM raw r FULL OUTER JOIN modeled m ON m.account_id=r.account_id;
TABLE dp2_activation_comparison;
DO $$
BEGIN
 IF EXISTS(SELECT 1 FROM dp2_activation_comparison WHERE NOT exact_match) THEN
   RAISE EXCEPTION 'Raw/model funnel parity failed; do not activate';
 END IF;
END $$;
UPDATE dp2_rollup_seed SET verified=true,updated_at=now()
WHERE kind='decision' AND complete AND NOT invalidated;
COMMIT;
