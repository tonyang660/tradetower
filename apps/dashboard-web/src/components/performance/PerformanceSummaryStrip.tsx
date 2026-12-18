import MetricCard from "../ui/MetricCard";
import type { PerformancePageSummary } from "../../types/performanceV2";
import { money, metricNumber } from "../../lib/performance";

function availableMoney(value: number | null | undefined) {
  return value == null ? "—" : money(value);
}
function percent(value: number | null | undefined) {
  return value == null ? "—" : `${metricNumber(value, 2)}%`;
}

export default function PerformanceSummaryStrip({ summary }: { summary: PerformancePageSummary | null }) {
  const s = summary;
  const noTrades = s?.total_trades === 0;
  return (
    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4 2xl:grid-cols-8">
      <MetricCard label="Gross PnL" value={availableMoney(s?.gross_pnl)} hint="Lifetime · before fees" />
      <MetricCard label="Net PnL" value={availableMoney(s?.net_pnl)} hint="Lifetime · after fees" />
      <MetricCard label="Fees Paid" value={availableMoney(s?.total_fees_paid)} hint="Lifetime execution costs" />
      <MetricCard label="Max Drawdown"
        value={s?.max_drawdown_value == null ? "—" : `${availableMoney(s.max_drawdown_value)} · ${percent(s.max_drawdown_pct)}`}
        hint="Selected chart window" />
      <MetricCard label="Closed Trades" value={s?.total_trades == null ? "—" : String(s.total_trades)} hint="Recent position sample" />
      <MetricCard label="Win Rate" value={percent(noTrades ? null : s?.win_rate)} hint="Recent closed sample" />
      <MetricCard label="Expectancy" value={availableMoney(noTrades ? null : s?.expectancy)} hint="Sample PnL per closed trade" />
      <MetricCard label="Sharpe Ratio" value={metricNumber(s?.sharpe_ratio, 2)} hint="Sample trade-level quality" />
    </div>
  );
}
