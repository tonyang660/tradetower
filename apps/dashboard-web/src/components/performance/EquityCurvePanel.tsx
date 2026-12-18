import {
  LineChart,
  Line,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import type { EquityPoint } from "../../types/performance";
import ChartCard from "./ChartCard";
import { money } from "../../lib/performance";

// DP1C preserves the raw window's global equity extrema during sampling.
// Give those values breathing room while keeping the chart centered on the
// selected range. A flat or single-point history still gets a visible domain.
function equityDomain(values: number[]): [number, number] {
  if (!values.length) return [0, 1];
  let low = values[0];
  let high = values[0];
  for (const value of values) {
    low = Math.min(low, value);
    high = Math.max(high, value);
  }
  const span = high - low;
  const pad = span > 0 ? Math.max(span * 0.05, 0.01)
    : Math.max(Math.abs(low) * 0.001, 0.01);
  return [low - pad, high + pad];
}

export default function EquityCurvePanel({
  items,
}: {
  items: EquityPoint[];
}) {
  const series = items.map(item => ({ ...item, epoch: Date.parse(item.recorded_at) }))
    .filter(item => Number.isFinite(item.equity) && Number.isFinite(item.epoch));
  const hasData = series.length > 0;
  const domain = equityDomain(series.map(item => item.equity));

  return (
    <ChartCard
      title="Equity Curve"
      subtitle="Account equity over recorded updates"
      right={hasData ? `Points ${series.length}` : "No live history yet"}
    >
      {!hasData ? (
        <div className="rounded-2xl border border-white/8 bg-white/5 p-6 text-sm text-white/50">
          Equity history will appear here as live snapshots accumulate.
        </div>
      ) : (
        <div className="h-[280px]">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={series}>
              <CartesianGrid stroke="rgba(255,255,255,0.07)" vertical={false} />
              <XAxis
                dataKey="epoch"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(v) => new Date(v).toLocaleDateString()}
                tick={{ fill: "rgba(255,255,255,0.45)", fontSize: 12 }}
              />
              <YAxis
                type="number"
                domain={domain}
                allowDataOverflow
                tickCount={5}
                tick={{ fill: "rgba(255,255,255,0.45)", fontSize: 12 }}
              />
              <Tooltip
                formatter={(value: unknown) => {
                  const numericValue =
                    typeof value === "number"
                      ? value
                      : typeof value === "string"
                      ? Number(value)
                      : 0;

                  return money(numericValue);
                }}
                labelFormatter={(label) => new Date(label).toLocaleString()}
                contentStyle={{
                  background: "rgba(14, 17, 30, 0.9)",
                  border: "1px solid rgba(255,255,255,0.08)",
                  borderRadius: "16px",
                }}
              />
              <Line type="linear"
                isAnimationActive={false} dataKey="equity" stroke="rgba(168,85,247,0.95)" strokeWidth={2.5} dot={series.length === 1} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}
