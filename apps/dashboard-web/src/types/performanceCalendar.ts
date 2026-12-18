export type CalendarDay = {
  date: string;
  pnl: number;
  trades: number;
  win_rate: number;
};

export type CalendarWeek = {
  week_start: string;
  pnl: number;
  trades: number;
};

export type PerformanceCalendarResponse = {
  ok: boolean;
  calendar_version: "dp2_monthly_closed_position_calendar";
  account_id: number;
  month: string;
  current_month: string;
  timezone: "UTC";
  as_of: string;
  scope: "all_closed_positions_in_selected_month";
  days: CalendarDay[];
  weeks: CalendarWeek[];
  summary: {
    pnl: number;
    closed_trades: number;
    winning_days: number;
    losing_days: number;
    no_closed_trade_days: number;
    zero_net_with_closures_days: number;
    best_day: number | null;
    worst_day: number | null;
    elapsed_days: number;
  };
  read_model: { cached: number; raw: number };
};
