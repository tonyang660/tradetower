import type { PerformanceBootstrapResponse, PerformanceSummary, EquityPoint, DrawdownPoint } from "./performance";

export type PerformancePageV2Error = {
  source: string;
  path?: string;
  status_code?: number | null;
  error: unknown;
};

export type PerformancePageSummary = {
  [K in keyof PerformanceSummary]: PerformanceSummary[K] | null;
} & { net_pnl_source?: string | null };

export type PerformanceRangeDays = 7 | 30 | 90 | 180 | 365;
export type PerformanceChartPoint = EquityPoint & DrawdownPoint & { snapshot_id: number };

export type PerformancePageV2Response = Omit<PerformanceBootstrapResponse,
  "summary" | "equity_curve" | "drawdown_curve" | "errors"> & {
  partial: boolean;
  performance_page_v2_version: string;
  summary: PerformancePageSummary | null;
  sections: {
    account_balance: boolean;
    equity_window: boolean;
    position_outcomes: boolean;
  };
  account_balance_pnl: {
    account_id: number;
    gross_realized_pnl: number;
    net_realized_pnl: number;
    fees_paid_total: number;
    equity: number;
    updated_at: string | null;
  } | null;
  equity_window: {
    range_days: PerformanceRangeDays;
    anchor: "latest_recorded_snapshot";
    first_recorded_at: string | null;
    last_recorded_at: string | null;
    raw_count: number;
    returned_count: number;
    point_limit: number;
    downsampled: boolean;
    drawdown_scope: "selected_window_peak";
  } | null;
  chart_points: PerformanceChartPoint[];
  position_sample: {
    limit: number;
    count: number;
    closed_count: number;
    truncated: boolean;
    first_position_at: string | null;
    last_position_at: string | null;
    scope: "recent_positions";
  } | null;
  services: Record<string, { ok: boolean; error: PerformancePageV2Error | null }>;
  errors: PerformancePageV2Error[];
};
