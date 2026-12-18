import type { StrategyAnalyticsBootstrapResponse } from "./strategyAnalytics";

export type StrategyAnalyticsPageV2Error = {
  source: string;
  path?: string;
  status_code?: number | null;
  error: unknown;
  details?: string;
};

export type StrategyDecisionSummary = {
  rows: number;
  trade_candidates: number;
  risk_approved: number;
  guardian_allowed: number;
  paper_submitted: number;
  filled: number;
  trade_candidate_rate: number;
  fill_rate: number;
};

export type StrategyAnalyticsPageV2Response = Omit<StrategyAnalyticsBootstrapResponse, "errors"> & {
  partial: boolean;
  strategy_analytics_page_v2_version: string;
  sections: {
    position_outcomes: boolean;
    score_attribution: boolean;
    account_balance: boolean;
    decision_analytics: boolean;
    cycle_analytics: boolean;
  };
  sample: {
    position_limit: number;
    decision_limit: number;
    decision_rows: number | null;
    cycle_limit: number;
    cycle_rows: number | null;
    pnl_scope: string;
  } | null;
  score_attribution: {
    method: string;
    positions_requested: number;
    positions_matched: number | null;
    positions_unknown: number | null;
    matched_rows_returned: number | null;
    position_limit: number;
    error: string | null;
    note: string;
  } | null;
  account_balance_pnl: {
    gross_pnl: number;
    net_pnl: number;
    total_fees: number;
    equity: number;
  } | null;
  v2: {
    decision_summary: StrategyDecisionSummary | null;
    regimes: Array<Record<string, unknown>>;
    setups: Array<Record<string, unknown>>;
    score_components: Record<string, unknown> | null;
    risk_rejections: Record<string, unknown> | null;
    positions: { count: number; closed_count: number } | null;
  };
  services: Record<string, {
    ok: boolean;
    error: StrategyAnalyticsPageV2Error | null;
  }>;
  errors: StrategyAnalyticsPageV2Error[];
};
