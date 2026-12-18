import ChartCard from "./ChartCard";
import type { PerformancePageSummary } from "../../types/performanceV2";
import { money, metricNumber } from "../../lib/performance";

function sampleMoney(value: number | null | undefined) {
  return value == null ? "—" : money(value);
}

export default function TradeQualityPanel({
  summary,
}: {
  summary: PerformancePageSummary | null;
}) {
  return (
    <ChartCard title="Trade Quality" subtitle="Recent closed position sample">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="rounded-2xl border border-white/8 bg-white/5 p-3">
          <div className="text-sm text-white/40">Average Win</div>
          <div className="mt-1 text-lg font-semibold text-emerald-300">{sampleMoney(summary?.average_win)}</div>
        </div>
        <div className="rounded-2xl border border-white/8 bg-white/5 p-3">
          <div className="text-sm text-white/40">Average Loss</div>
          <div className="mt-1 text-lg font-semibold text-rose-300">{sampleMoney(summary?.average_loss)}</div>
        </div>
        <div className="rounded-2xl border border-white/8 bg-white/5 p-3">
          <div className="text-sm text-white/40">Profit Factor</div>
          <div className="mt-1 text-lg font-semibold text-white">{metricNumber(summary?.profit_factor, 2)}</div>
        </div>
        <div className="rounded-2xl border border-white/8 bg-white/5 p-3">
          <div className="text-sm text-white/40">Average R:R</div>
          <div className="mt-1 text-lg font-semibold text-white">{metricNumber(summary?.average_rr, 2)}</div>
        </div>
        <div className="rounded-2xl border border-white/8 bg-white/5 p-3">
          <div className="text-sm text-white/40">Best Trade</div>
          <div className="mt-1 text-lg font-semibold text-emerald-300">{sampleMoney(summary?.best_trade)}</div>
        </div>
        <div className="rounded-2xl border border-white/8 bg-white/5 p-3">
          <div className="text-sm text-white/40">Worst Trade</div>
          <div className="mt-1 text-lg font-semibold text-rose-300">{sampleMoney(summary?.worst_trade)}</div>
        </div>
      </div>
    </ChartCard>
  );
}
