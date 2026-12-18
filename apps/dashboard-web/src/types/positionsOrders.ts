export type OpenPosition = {
  position_id?: number;
  account_id?: number;
  symbol: string;
  side: "long" | "short" | string;

  entry_price?: number | null;
  current_price?: number | null;

  remaining_size?: number | null;
  original_size?: number | null;
  size?: number | null;

  leverage?: number | null;
  notional?: number | null;
  margin_used?: number | null;
  unrealized_pnl?: number | null;
  unrealized_pnl_pct?: number | null;
  realized_pnl_closed?: number | null;
  pnl_pct_on_margin?: number | null;
  fees_paid?: number | null;

  opened_at?: string | null;
  closed_at?: string | null;
  status?: string | null;

  stop_loss?: number | null;
  take_profit?: number | null;

  tp1_price?: number | null;
  tp2_price?: number | null;
  tp3_price?: number | null;

  tp1_hit?: boolean;
  tp2_hit?: boolean;
  tp3_hit?: boolean;
};

export type OpenPositionsResponse = {
  ok: boolean;
  account_id: number;
  positions?: OpenPosition[];
  items?: OpenPosition[];
  count?: number;
  account_status?: {
    account_id?: number;
    account_name?: string;
    is_active?: boolean;
    equity?: number;
    cash_balance?: number;
    realized_pnl?: number;
    unrealized_pnl?: number;
    fees_paid_total?: number;
    open_positions_count?: number;
    trading_enabled?: boolean;
    manual_halt?: boolean;
    daily_kill_switch?: boolean;
    weekly_kill_switch?: boolean;
    max_concurrent_positions?: number;
    daily_loss_limit_pct?: number;
    weekly_loss_limit_pct?: number;
    daily_basis_equity?: number;
    weekly_basis_equity?: number;
    daily_basis_date?: string;
    weekly_basis_start?: string;
    weekly_kill_switch_expires_at?: string | null;
  };
  pricing_errors?: Array<
    string | { symbol?: string; error?: string; [key: string]: unknown }
  >;
};

export type RecentClosedPosition = {
  trade_id: number;
  account_id?: number;
  position_id?: number | null;
  symbol: string;
  direction: "long" | "short" | string;
  entry_price?: number | null;
  exit_price?: number | null;
  size?: number | null;
  leverage?: number | null;
  notional: number;
  realized_pnl: number;
  fees_paid: number;
  pnl_pct: number;
  win_loss: "WIN" | "LOSS" | "BREAKEVEN";
  opened_at?: string | null;
  closed_at?: string | null;
};

export type RecentClosedPositionsResponse = {
  ok: boolean;
  account_id: number;
  count: number;
  items: RecentClosedPosition[];
};

export type ExecutedOrder = {
  execution_id: number;
  order_id?: number | null;
  account_id: number;
  symbol: string;
  execution_type: "ENTRY" | "TP1" | "TP2" | "TP3" | "STOP_LOSS" | string;
  position_side: "long" | "short" | string;
  order_type: string | null;
  fill_price: number;
  filled_size: number;
  fee_paid: number;
  slippage_bps: number;
  execution_timestamp: string;
  notes?: string | null;
  linked_position_id?: number | null;
  realized_pnl?: number | null;
};

export type ExecutedOrderItem = {
  executionId: number;
  orderId: number | null;
  accountId: number;
  symbol: string;
  executionType: string;
  positionSide: string;
  orderType: string;
  fillPrice: number;
  filledSize: number;
  feePaid: number;
  slippageBps: number;
  executionTimestamp: string;
  notes: string | null;
  linkedPositionId: number | null;
  realizedPnl?: number | null;
};

export type ExecutedOrdersResponse = {
  ok: boolean;
  account_id: number;
  count: number;
  items: ExecutedOrder[];
};

export type ExposureRibbonSegment = {
  symbol: string;
  side: "long" | "short";
  value: number;
  pnl: number;
};

export type PositionsAnalytics = {
  open_positions: number;
  total_notional: number;
  total_margin_used: number;
  total_open_pnl: number;
  total_open_pnl_pct_on_margin: number;
  long_exposure_notional: number;
  short_exposure_notional: number;
  long_exposure_pct: number;
  short_exposure_pct: number;
  biggest_winner_symbol: string | null;
  biggest_winner_pnl: number | null;
  biggest_loser_symbol: string | null;
  biggest_loser_pnl: number | null;
};

export type WorkingOrderRole =
  | "entry"
  | "stop_loss"
  | "tp1"
  | "tp2"
  | "tp3"
  | string;

export type WorkingOrderStatus =
  | "PENDING_ENTRY"
  | "RESTING"
  | "FILLED"
  | "CANCELLED"
  | "REJECTED"
  | string;

export type WorkingOrder = {
  order_id: string;
  account_id?: number;
  symbol: string;
  side: "long" | "short" | string;
  order_type: string;
  role?: WorkingOrderRole;

  entry_price?: number | null;
  requested_size?: number | null;
  filled_size?: number | null;
  remaining_size?: number | null;

  stop_loss?: number | null;
  tp1?: number | null;
  tp2?: number | null;
  tp3?: number | null;

  status: WorkingOrderStatus;
  linked_position_id?: number | null;

  submitted_at?: string | null;
  updated_at?: string | null;
};

export type OpenOrdersResponse = {
  ok: boolean;
  account_id: number;
  count: number;
  items: WorkingOrder[];
};

export type PositionsOrdersViewModel = {
  openPositions: (OpenPosition & { pnl_pct_on_margin: number })[];
  recentClosed: RecentClosedPosition[];
  executedOrders: ExecutedOrderItem[];
  workingOrders: WorkingOrder[];
  analytics: PositionsAnalytics;
  exposureSegments: ExposureRibbonSegment[];
};
