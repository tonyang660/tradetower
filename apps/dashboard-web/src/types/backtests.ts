export type V2Sleeve = "all" | "none" | "trend_long" | "trend_short" | "range_long" | "range_short" | "breakout_long" | "breakout_short";

export type V21EntrySleeve = Exclude<V2Sleeve, "all" | "none">;
export type V21ManagementProfile = "fixed" | "tp1_half_risk" | "fast_stop_fallback" | "atr_floor_1_5" | "tp_runner_30_30_40";

export type BacktestRunConfig = {
  strategy_name: string;
  strategy_version?: string;
  v2_sleeve?: V2Sleeve;
  v2_btc_alignment?: boolean;
  v2_model_sha256?: string;
  v2_compression_enabled?: boolean;
  v21_entry_timeframe?: "1h" | "5m";
  v21_range_mode?: "legacy" | "sweep_reclaim" | "sweep_retest_short" | "sweep_or_edge_short";
  v21_trend_long_mode?: "ema_reclaim" | "channel_break_24h" | "channel_break_24h_expansion";
  v21_trend_management?: "fixed" | "tp1_half_risk"; // legacy
  v21_sleeve_management?: Partial<Record<V21EntrySleeve, V21ManagementProfile>>;
  symbols: string[];
  timeframes: string[];
  cycle_timeframe: string;
  decision_timeframe?: string;
  execution_timeframe?: string;
  execution_data_timeframe?: string;
  start_time: string;
  end_time: string;
  starting_capital: number;
  max_cycles: number;
  risk_per_trade_pct: number;
  maker_fee_bps: number;
  taker_fee_bps: number;
  limit_order_fill_ratio: number;
  slippage_bps: number;
  spread_bps?: number;
  sl2_enabled?: boolean;
  execution_mode?: string;
  macro_bias_mode?: string;
  regime_model_version?: string;
  guardian_max_position_leverage: number;
  guardian_account_max_notional_multiplier: number;
  guardian_max_account_exposure_pct: number;
  data_mode: string;
  dataset_id: number;
  warmup_required_bars: number;
  preflight_strict: boolean;
  strategy_validation_strict_timeframes: boolean;
  research_experiment_enabled?: boolean;
  research_allowed_sides?: Array<"long" | "short">;
  research_excluded_regime_reasons?: string[];
  research_min_strategy_score?: number | null;
};

export type StrategyListResponse = {
  ok: boolean;
  strategies?: Array<string | (Omit<StrategyOption, "version"> & { version?: string | { version?: string }; runtime_version?: string })>;
  items?: StrategyOption[];
  error?: string;
};

export type StrategyOption = {
  name: string;
  version?: string;
  family?: string;
  description?: string;
  tags?: string[];
};

export type StrategyDetailResponse = {
  ok: boolean;
  strategy?: any;
  error?: string;
};

export type BacktestRunResponse = {
  ok: boolean;
  run_id?: number;
  summary?: BacktestSummary;
  diagnostics?: any;
  preflight?: any;
  config?: BacktestRunConfig;
  error?: string;
};

export type BacktestSummary = {
  run_id: number;
  final_equity?: number;
  return_pct?: number;
  gross_pnl?: number;
  net_pnl?: number;
  max_drawdown_pct?: number;
  total_trades?: number;
  win_rate?: number | null;
  profit_factor?: number | null;
};

export type BacktestRunListResponse = {
  ok: boolean;
  runs?: any[];
  error?: string;
};

export type BacktestRunDetailResponse = {
  ok: boolean;
  run?: any;
  error?: string;
};


export type BacktestValidationResponse = {
  ok?: boolean;
  valid?: boolean;
  validation?: {
    valid?: boolean;
    errors?: string[];
    warnings?: string[];
    requested_timeframes?: string[];
    required_timeframes?: string[];
    active_phase_timeframes?: string[];
    strict_timeframes?: boolean;
    strategy?: any;
  };
  config?: BacktestRunConfig;
  error?: string;
  errors?: string[];
  warnings?: string[];
};


export type BacktestJobProgress = {
  ok: boolean;
  job_id?: string;
  job?: {
    job_id: string;
    status: string;
    run_id?: number | null;
    queue_position?: number | null;
    created_at?: string | null;
    started_at?: string | null;
    completed_at?: string | null;
    payload?: Partial<BacktestRunConfig>;
    elapsed_seconds?: number;
    estimated_remaining_seconds?: number | null;
    progress_pct?: number;
    candles_processed?: number;
    cycles_processed?: number;
    trades_generated?: number;
    current_simulated_date?: string | null;
    current_status?: string;
    logs?: Array<{ timestamp?: string; level?: string; event_type?: string; message?: string; details?: any }>;
    result?: BacktestRunResponse | null;
    error?: string | null;
    cancel_requested?: boolean;
  };
  error?: string;
};


export type BacktestJobSummary = {
  job_id: string;
  status: string;
  run_id?: number | null;
  queue_position?: number | null;
  created_at?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  strategy_name?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  v2_sleeve?: string | null;
  v21_trend_long_mode?: string | null;
  v21_sleeve_management?: Partial<Record<V21EntrySleeve, V21ManagementProfile>> | null;
  v21_trend_management?: "fixed" | "tp1_half_risk" | null;
  progress_pct?: number;
  current_status?: string;
  cancel_requested?: boolean;
  error?: string | null;
};

export type BacktestJobsResponse = {
  ok: boolean;
  active_job_id?: string | null;
  queued_count: number;
  jobs: BacktestJobSummary[];
  error?: string;
};

export type BacktestAnalyticsMetric = {
  name: string;
  value: any;
  available: boolean;
  unit?: string | null;
  description?: string | null;
};

export type BacktestAnalyticsBreakdownRow = {
  key: string;
  trades: number;
  gross_pnl: number;
  net_pnl: number;
  fees: number;
  win_rate: number;
};

export type BacktestExecutionMetrics = {
  version: string;
  liquidity: {
    maker_fill_count: number;
    maker_fee_total: number;
    taker_fill_count: number;
    taker_fee_total: number;
    unknown_fill_count: number;
    unknown_fee_total: number;
  };
  entry_orders: {
    submitted: number;
    filled: number;
    expired: number;
    market_fallbacks: number;
    average_wait_attempts: number | null;
    wait_attempt_samples: number;
  };
  stop_loss: {
    limit_reprice_attempts: number;
    limit_maker_fills: number;
    market_fallbacks: number;
  };
  sl2: {
    created: number;
    filled: number;
    by_trigger: Array<{ trigger: string; created: number; filled: number }>;
  };
  outcomes: {
    exit_leg_count: number;
    exit_leg_wins: number;
    exit_leg_win_rate: number | null;
    position_count: number;
    position_wins: number;
    position_win_rate: number | null;
  };
  availability: Record<string, boolean>;
};

export type BacktestRiskAdjustedReturns = {
  daily_return_samples: number;
  annualization_days: number;
  minimum_recommended_samples: number;
  reliable: boolean;
  note: string;
};


export type BacktestAnalyticsResponse = {
  ok: boolean;
  run_id: number;
  run?: any;
  metrics?: BacktestAnalyticsMetric[];
  summary?: any;
  execution?: BacktestExecutionMetrics;
  risk_adjusted_returns?: BacktestRiskAdjustedReturns;
  breakdowns?: {
    symbols?: BacktestAnalyticsBreakdownRow[];
    regimes?: BacktestAnalyticsBreakdownRow[];
    exit_reasons?: BacktestAnalyticsBreakdownRow[];
    score_buckets?: BacktestAnalyticsBreakdownRow[];
  };
  availability?: Record<string, boolean>;
  error?: string;
};

export type BacktestResearchBreakdownRow = {
  key?: string;
  dimensions?: Record<string, string>;
  positions: number;
  gross_pnl: number;
  net_pnl: number;
  fees: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  profit_factor: number | null;
  expectancy: number | null;
  average_r: number | null;
  median_pnl: number | null;
  p25_pnl: number | null;
  p75_pnl: number | null;
  average_hold_seconds: number | null;
};

export type BacktestResearchAnalyticsResponse = {
  ok: boolean;
  version?: string;
  run_id: number;
  strategy_name?: string | null;
  strategy_version?: string | null;
  diagnostic_model?: "portfolio_v2" | "legacy";
  position_summary?: BacktestResearchBreakdownRow;
  breakdowns?: {
    side?: BacktestResearchBreakdownRow[];
    regime_side?: BacktestResearchBreakdownRow[];
    strategy_side?: BacktestResearchBreakdownRow[];
    regime_strategy?: BacktestResearchBreakdownRow[];
    symbol_side?: BacktestResearchBreakdownRow[];
    score_regime_side?: BacktestResearchBreakdownRow[];
    v2_sleeve_subregime?: BacktestResearchBreakdownRow[];
  };
  entry_diagnostics?: {
    regime_reason?: BacktestResearchBreakdownRow[];
    bos_status?: BacktestResearchBreakdownRow[];
    htf_context?: BacktestResearchBreakdownRow[];
    v2_subregime?: BacktestResearchBreakdownRow[];
    v2_entry_reason?: BacktestResearchBreakdownRow[];
    v2_htf_alignment?: BacktestResearchBreakdownRow[];
    v2_btc_context?: BacktestResearchBreakdownRow[];
    v2_btc_relation?: BacktestResearchBreakdownRow[];
    v2_btc_correlation_band?: BacktestResearchBreakdownRow[];
    v2_planned_stop_atr_band?: BacktestResearchBreakdownRow[];
    v21_active_state?: BacktestResearchBreakdownRow[];
    v21_state_probability_band?: BacktestResearchBreakdownRow[];
    score_components?: Array<{
      component: string;
      positions: number;
      average_points: number;
      min_points: number;
      max_points: number;
      net_pnl: number;
      win_rate: number;
    }>;
    score_comparison?: {
      positions: number;
      coverage: number;
      average_candidate_score: number | null;
      average_strategy_score: number | null;
      average_delta: number | null;
      note: string;
    };
    decision_funnel?: {
      entry_orders_submitted: number;
      entry_orders_filled: number;
      closed_positions: number;
      production_risk_rejections: number;
      guardian_rejections: number;
      candidate_rejections_available: boolean;
      note: string;
    };
  };
  outcome_paths?: BacktestResearchBreakdownRow[];
  cost_reconciliation?: {
    filled_order_fees: number;
    position_fees: number;
    exit_leg_allocated_fees: number;
    run_gross_minus_net: number | null;
    tolerance: number;
    reconciled: boolean;
    differences: Record<string, number | null>;
    by_role: Array<{ role: string; fills: number; fees: number }>;
    notes: string[];
  };
  secondary_stop_audit?: {
    created: number;
    filled: number;
    classifications: Array<{ key: string; orders: number }>;
    by_trigger: Array<{ trigger: string; created: number; filled: number }>;
    sample_orders: any[];
    price_touch_classification_available: boolean;
    note: string;
  };
  path_metrics?: {
    available_positions: number;
    total_positions: number;
    coverage: number;
    average_mfe_r: number | null;
    average_mae_r: number | null;
    median_mfe_r: number | null;
    median_mae_r: number | null;
    average_mfe_captured_ratio: number | null;
    resolution: string;
    entry_candle_excluded: boolean;
    intrabar_ordering_known: boolean;
    note: string;
  };
  availability?: Record<string, number | boolean>;
  semantics?: Record<string, string>;
  error?: string;
};

export type BacktestMonteCarloPathSummary = {
  available: boolean;
  reason?: string;
  model?: string;
  sample_count?: number;
  simulations?: number;
  block_days?: number;
  risk_per_trade_pct?: number;
  final_return?: { p05: number | null; median: number | null; p95: number | null };
  max_drawdown?: { p50: number | null; p90: number | null; p95: number | null };
  probability_of_loss?: number | null;
  probability_of_ruin?: number | null;
  capital_survival_probability?: number | null;
};

export type BacktestRobustnessResponse = {
  ok: boolean;
  version?: string;
  run_id: number;
  config_fingerprint?: { sha256: string; short: string; keys: number };
  research_experiment?: {
    enabled: boolean;
    allowed_sides: string[];
    excluded_regime_reasons: string[];
    minimum_strategy_score: number | null;
    production_parity_baseline: boolean;
  };
  observed?: {
    starting_capital: number;
    final_equity: number;
    return: number | null;
    annualized_return: number | null;
    calmar_ratio: number | null;
    gross_pnl: number | null;
    net_pnl: number | null;
    fees: number;
    positions: number;
    daily_samples: number;
    average_position_r: number | null;
    drawdown: {
      max_drawdown: number | null;
      average_drawdown: number | null;
      max_duration_days: number;
      current_duration_days: number;
      recoveries: number;
    };
    loss_streak: {
      max_consecutive_losses: number;
      ending_consecutive_losses: number;
      loss_streaks: number;
      average_loss_streak: number;
    };
  };
  temporal?: {
    rolling_windows: Array<{
      window_days: number;
      samples: number;
      latest_return: number | null;
      average_return: number | null;
      best_return: number | null;
      worst_return: number | null;
      positive_window_rate: number | null;
    }>;
    monthly_returns: Array<{ month: string; return: number | null; ending_equity: number }>;
  };
  component_buckets?: {
    components: string[];
    rows: Array<{
      component: string;
      bucket: string;
      positions: number;
      min_points: number;
      max_points: number;
      average_points: number;
      net_pnl: number;
      gross_pnl: number;
      fees: number;
      win_rate: number;
      average_pnl: number;
      average_r: number | null;
    }>;
    note: string;
  };
  monte_carlo?: {
    parameters: Record<string, number>;
    daily_block: BacktestMonteCarloPathSummary;
    position_r: BacktestMonteCarloPathSummary;
    semantics: Record<string, string>;
  };
  comparison?: {
    run_id: number;
    config_fingerprint: { sha256: string; short: string; keys: number };
    observed: BacktestRobustnessResponse["observed"];
    delta: Record<string, number | null>;
    config_differences: Array<{ key: string; primary: unknown; comparison: unknown }>;
  } | null;
  semantics?: Record<string, string>;
  error?: string;
};

export type BacktestChartDataResponse = {
  ok: boolean;
  run_id: number;
  downsampling?: {
    enabled: boolean;
    method: string;
    raw_points: number;
    returned_points: number;
    max_points: number;
  };
  equity_metadata?: {
    starting_equity: number | null;
    latest_equity_curve_value: number | null;
    raw_last_equity_curve_value: number | null;
    final_equity: number | null;
    final_equity_delta: number | null;
    raw_curve_min: number | null;
    raw_curve_max: number | null;
    equity_curve_min: number | null;
    equity_curve_max: number | null;
    raw_points: number;
    display_points: number;
    final_point_appended: boolean;
    summary_matches_curve: boolean;
    reconciliation_status: string;
  };
  charts?: {
    equity_curve?: any[];
    drawdown_curve?: any[];
    monthly_returns?: any[];
    pnl_by_symbol?: any[];
    pnl_by_regime?: any[];
    score_bucket_performance?: any[];
    holding_time_performance?: any[];
    fee_pressure?: any[];
    trade_distribution?: any[];
  };
  availability?: Record<string, boolean>;
  error?: string;
};


export type BacktestPagedRowsResponse = {
  ok: boolean;
  run_id?: number;
  exit_legs?: any[];
  trades?: any[];
  positions?: any[];
  position_events?: any[];
  logs?: any[];
  rows?: any[];
  total?: number;
  count?: number;
  limit?: number;
  offset?: number;
  has_more?: boolean;
  available?: boolean;
  reason?: string | null;
  ledger_version?: string;
  error?: string;
};

export type BacktestResultBundleResponse = {
  ok: boolean;
  run_id?: number;
  run?: any;
  metrics?: any;
  positions?: any;
  exit_legs?: any;
  position_events?: any;
  trades?: any;
  equity_curve?: any;
  logs?: any;
  error?: string;
};
