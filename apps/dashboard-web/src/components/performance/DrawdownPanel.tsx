import {
  AreaChart,
  Area,
  CartesianGrid,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import type { DrawdownPoint } from "../../types/performance";
import ChartCard from "./ChartCard";
import { money, hasMeaningfulSeries } from "../../lib/performance";
import type { Formatter, NameType, ValueType } from "recharts/types/component/DefaultTooltipContent";

const drawdownTooltipFormatter: Formatter<ValueType, NameType> = (value, name) => {
  const numericValue = Number(value) || 0;

  const displayValue = name === "drawdown_pct"
    ? `${numericValue.toFixed(2)}%`
    : money(numericValue);

  return [displayValue, name];
};

export default function DrawdownPanel({
  items,
}: {
  items: DrawdownPoint[];
}) {
  const hasData = items.length > 0 && hasMeaningfulSeries(items, "drawdown_value");

  const series = items.map(item => ({ ...item, epoch: Date.parse(item.recorded_at) }));

  return (
    <ChartCard
      title="Drawdown Curve"
      subtitle="Underwater path from the peak within this window"
      right={hasData ? `Points ${items.length}` : items.length ? "Flat / no drawdown yet" : "No snapshots"}
    >
      {!hasData ? (
        <div className="flex h-[280px] items-center justify-center rounded-2xl border border-white/8 bg-white/5">
          <div className="text-center">
            <div className="text-sm font-medium text-white/70">No drawdown recorded</div>
            <div className="mt-2 text-sm text-white/45">
              {items.length ? "Equity has not fallen below a prior peak in this window." : "No recorded equity snapshots in this window."}
            </div>
          </div>
        </div>
      ) : (
        <div className="h-[280px]">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart data={series}>
              <CartesianGrid stroke="rgba(255,255,255,0.07)" vertical={false} />
              <XAxis
                dataKey="epoch"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(v) => new Date(v).toLocaleDateString()}
                tick={{ fill: "rgba(255,255,255,0.45)", fontSize: 12 }}
              />
              <YAxis tick={{ fill: "rgba(255,255,255,0.45)", fontSize: 12 }} />
              <Tooltip
                formatter={drawdownTooltipFormatter}
                labelFormatter={(label) => new Date(label).toLocaleString()}
                contentStyle={{
                  background: "rgba(14, 17, 30, 0.9)",
                  border: "1px solid rgba(255,255,255,0.08)",
                  borderRadius: "16px",
                }}
              />
              <Area
                type="linear"
                isAnimationActive={false}
                dataKey="drawdown_value"
                stroke="rgba(244,114,182,0.95)"
                fill="rgba(244,114,182,0.18)"
                strokeWidth={2}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      )}
    </ChartCard>
  );
}
