import { useEffect, useMemo, useState } from "react";
import { Dices, RefreshCcw } from "lucide-react";
import { fetchBacktestRobustness } from "../../lib/backtestApi";
import type { BacktestMonteCarloPathSummary, BacktestRobustnessResponse } from "../../types/backtests";

function money(value: unknown) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `$${value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function number(value: unknown, digits = 2) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return value.toFixed(digits);
}

function percent(value: unknown) {
  if (typeof value !== "number" || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(2)}%`;
}

function tone(value: unknown) {
  if (typeof value !== "number") return "text-white";
  if (value > 0) return "text-emerald-200";
  if (value < 0) return "text-rose-200";
  return "text-white";
}

function Metric({ label, value, valueTone }: { label: string; value: string; valueTone?: string }) {
  return (
    <div className="rounded-xl border border-white/10 bg-black/18 p-3">
      <div className="text-xs uppercase tracking-[0.14em] text-white/35">{label}</div>
      <div className={`mt-2 text-lg font-semibold ${valueTone ?? "text-white"}`}>{value}</div>
    </div>
  );
}

function Field({
  label,
  value,
  onChange,
  step = "1",
  min,
  max,
}: {
  label: string;
  value: string | number;
  onChange: (value: string) => void;
  step?: string;
  min?: number;
  max?: number;
}) {
  return (
    <label className="text-xs text-white/45">
      <span className="mb-1 block">{label}</span>
      <input
        type="number"
        value={value}
        step={step}
        min={min}
        max={max}
        onChange={(event) => onChange(event.target.value)}
        className="w-full rounded-xl border border-white/10 bg-slate-950 px-3 py-2 text-sm text-white/75"
      />
    </label>
  );
}

function MonteCarloCard({ title, data }: { title: string; data?: BacktestMonteCarloPathSummary }) {
  if (!data?.available) {
    return (
      <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
        <div className="font-semibold text-white">{title}</div>
        <div className="mt-3 text-sm text-white/35">Unavailable: {data?.reason ?? "no samples"}</div>
      </div>
    );
  }
  return (
    <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
      <div className="font-semibold text-white">{title}</div>
      <div className="mt-1 text-xs text-white/35">{data.sample_count} observations · {data.simulations} simulations</div>
      <div className="mt-4 grid grid-cols-2 gap-3 xl:grid-cols-3">
        <Metric label="P5 return" value={percent(data.final_return?.p05)} valueTone={tone(data.final_return?.p05)} />
        <Metric label="Median return" value={percent(data.final_return?.median)} valueTone={tone(data.final_return?.median)} />
        <Metric label="P95 return" value={percent(data.final_return?.p95)} valueTone={tone(data.final_return?.p95)} />
        <Metric label="Loss probability" value={percent(data.probability_of_loss)} />
        <Metric label="Ruin probability" value={percent(data.probability_of_ruin)} />
        <Metric label="P95 max DD" value={percent(data.max_drawdown?.p95)} />
      </div>
    </div>
  );
}

type Parameters = {
  simulations: number;
  seed: number;
  blockDays: number;
  feeMultiplier: number;
  extraSlippageBps: number;
  skipProbabilityPct: number;
  volatilityMultiplier: number;
  riskPerTradePct: number;
  ruinEquityPct: number;
};

const DEFAULTS: Parameters = {
  simulations: 2000,
  seed: 19002,
  blockDays: 7,
  feeMultiplier: 1,
  extraSlippageBps: 0,
  skipProbabilityPct: 0,
  volatilityMultiplier: 1,
  riskPerTradePct: 1,
  ruinEquityPct: 50,
};

export default function BacktestRobustnessPanel({ runId }: { runId: number | null | undefined }) {
  const [data, setData] = useState<BacktestRobustnessResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [compareRunId, setCompareRunId] = useState("");
  const [parameters, setParameters] = useState<Parameters>(DEFAULTS);
  const [component, setComponent] = useState("");

  function setParameter(key: keyof Parameters, value: string) {
    const parsed = Number(value);
    setParameters((current) => ({ ...current, [key]: Number.isFinite(parsed) ? parsed : 0 }));
  }

  async function load() {
    if (!runId) return;
    try {
      setLoading(true);
      setError(null);
      const result = await fetchBacktestRobustness(runId, {
        compareRunId: Number(compareRunId) || undefined,
        simulations: parameters.simulations,
        seed: parameters.seed,
        blockDays: parameters.blockDays,
        feeMultiplier: parameters.feeMultiplier,
        extraSlippageBps: parameters.extraSlippageBps,
        skipProbability: parameters.skipProbabilityPct / 100,
        volatilityMultiplier: parameters.volatilityMultiplier,
        riskPerTradePct: parameters.riskPerTradePct,
        ruinEquityPct: parameters.ruinEquityPct,
      });
      setData(result);
      if (!component && result.component_buckets?.components?.length) {
        setComponent(result.component_buckets.components[0]);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Phase 19B robustness analytics");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setData(null);
    setComponent("");
    if (runId) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  const componentRows = useMemo(
    () => (data?.component_buckets?.rows ?? []).filter((row) => row.component === component),
    [data, component],
  );
  const observed = data?.observed;

  if (!runId) return null;

  return (
    <section className="rounded-[28px] border border-cyan-300/15 bg-cyan-500/5 p-5 shadow-glass backdrop-blur-xl">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-lg font-semibold tracking-tight text-white">
            <Dices size={18} className="text-cyan-200" />
            Phase 19B Robustness & Monte Carlo
          </div>
          <div className="mt-1 text-sm text-white/45">
            Temporal stability, controlled run comparison, score-value buckets, and reproducible path stress.
          </div>
        </div>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-2xl border border-white/10 bg-white/8 px-3 py-2 text-sm text-white/70 transition hover:bg-white/12 disabled:opacity-50"
        >
          <RefreshCcw size={15} className={loading ? "animate-spin" : ""} />
          Run analysis
        </button>
      </div>

      {error ? <div className="mb-4 rounded-2xl border border-rose-300/20 bg-rose-500/10 p-4 text-sm text-rose-100">{error}</div> : null}

      <div className="space-y-5">
        {data?.research_experiment?.enabled ? (
          <div className="rounded-2xl border border-amber-300/20 bg-amber-500/10 p-4 text-sm text-amber-100/75">
            This is a backtest-only research run, not the production-parity baseline. Active gates: sides {data.research_experiment.allowed_sides.join(", ") || "all"}; minimum score {data.research_experiment.minimum_strategy_score ?? "unchanged"}; excluded regime reasons {data.research_experiment.excluded_regime_reasons.join(", ") || "none"}.
          </div>
        ) : null}

        <div className="grid gap-3 md:grid-cols-4 xl:grid-cols-8">
          <Metric label="Observed return" value={percent(observed?.return)} valueTone={tone(observed?.return)} />
          <Metric label="Annualized" value={percent(observed?.annualized_return)} valueTone={tone(observed?.annualized_return)} />
          <Metric label="Calmar" value={number(observed?.calmar_ratio)} valueTone={tone(observed?.calmar_ratio)} />
          <Metric label="Daily max DD" value={percent(observed?.drawdown?.max_drawdown)} />
          <Metric label="Avg drawdown" value={percent(observed?.drawdown?.average_drawdown)} />
          <Metric label="Max DD duration" value={observed ? `${observed.drawdown.max_duration_days}d` : "—"} />
          <Metric label="Max loss streak" value={observed ? String(observed.loss_streak.max_consecutive_losses) : "—"} />
          <Metric label="Position avg R" value={number(observed?.average_position_r)} valueTone={tone(observed?.average_position_r)} />
        </div>

        <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
          <div className="mb-3">
            <div className="font-semibold text-white">Stress configuration</div>
            <div className="text-xs text-white/35">Fixed seed makes identical settings reproducible. Compare one changed configuration at a time.</div>
          </div>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
            <Field label="Compare run ID" value={compareRunId} onChange={setCompareRunId} min={1} />
            <Field label="Simulations" value={parameters.simulations} onChange={(value) => setParameter("simulations", value)} min={100} max={10000} />
            <Field label="Seed" value={parameters.seed} onChange={(value) => setParameter("seed", value)} />
            <Field label="Block days" value={parameters.blockDays} onChange={(value) => setParameter("blockDays", value)} min={1} max={90} />
            <Field label="Risk / trade %" value={parameters.riskPerTradePct} onChange={(value) => setParameter("riskPerTradePct", value)} step="0.05" min={0.05} max={5} />
            <Field label="Fee multiplier" value={parameters.feeMultiplier} onChange={(value) => setParameter("feeMultiplier", value)} step="0.1" min={0} max={5} />
            <Field label="Extra slippage bps" value={parameters.extraSlippageBps} onChange={(value) => setParameter("extraSlippageBps", value)} step="0.5" min={0} max={100} />
            <Field label="Skipped trades %" value={parameters.skipProbabilityPct} onChange={(value) => setParameter("skipProbabilityPct", value)} step="1" min={0} max={95} />
            <Field label="Volatility multiplier" value={parameters.volatilityMultiplier} onChange={(value) => setParameter("volatilityMultiplier", value)} step="0.1" min={0.25} max={5} />
            <Field label="Ruin equity %" value={parameters.ruinEquityPct} onChange={(value) => setParameter("ruinEquityPct", value)} step="1" min={1} max={99} />
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-2">
          <MonteCarloCard title="Daily block bootstrap" data={data?.monte_carlo?.daily_block} />
          <MonteCarloCard title="Position-R bootstrap" data={data?.monte_carlo?.position_r} />
        </div>

        <div className="rounded-2xl border border-cyan-300/15 bg-cyan-500/8 p-4 text-sm leading-6 text-cyan-50/70">
          Monte Carlo repeatedly rearranges or resamples observed results to estimate path uncertainty. The daily model preserves short return blocks and portfolio overlap; the position model compounds complete R outcomes at the selected risk. It does not improve the backtest, predict unseen regimes, or create trading edge—it shows how much luck, ordering, costs, and risk sizing can change drawdown and survival.
        </div>

        <div className="overflow-hidden rounded-2xl border border-white/10 bg-black/12">
          <div className="border-b border-white/10 px-4 py-3">
            <div className="font-semibold text-white">Rolling temporal stability</div>
            <div className="text-xs text-white/35">Overlapping windows show whether performance persists or depends on a few favorable months.</div>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-white/10 text-sm">
              <thead className="bg-black/20 text-left text-xs uppercase tracking-[0.14em] text-white/35">
                <tr><th className="px-4 py-3">Window</th><th className="px-4 py-3">Samples</th><th className="px-4 py-3">Latest</th><th className="px-4 py-3">Average</th><th className="px-4 py-3">Worst</th><th className="px-4 py-3">Best</th><th className="px-4 py-3">Positive</th></tr>
              </thead>
              <tbody className="divide-y divide-white/8 text-white/60">
                {(data?.temporal?.rolling_windows ?? []).map((row) => (
                  <tr key={row.window_days}>
                    <td className="px-4 py-3 text-white">{row.window_days} days</td><td className="px-4 py-3">{row.samples}</td>
                    <td className={`px-4 py-3 ${tone(row.latest_return)}`}>{percent(row.latest_return)}</td>
                    <td className={`px-4 py-3 ${tone(row.average_return)}`}>{percent(row.average_return)}</td>
                    <td className={`px-4 py-3 ${tone(row.worst_return)}`}>{percent(row.worst_return)}</td>
                    <td className={`px-4 py-3 ${tone(row.best_return)}`}>{percent(row.best_return)}</td>
                    <td className="px-4 py-3">{percent(row.positive_window_rate)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="overflow-hidden rounded-2xl border border-white/10 bg-black/12">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-white/10 px-4 py-3">
            <div>
              <div className="font-semibold text-white">Score component value buckets</div>
              <div className="text-xs text-white/35">Tests association across point levels; this is not causal feature importance.</div>
            </div>
            <select value={component} onChange={(event) => setComponent(event.target.value)} className="rounded-xl border border-white/10 bg-slate-950 px-3 py-2 text-sm text-white/70">
              {(data?.component_buckets?.components ?? []).map((name) => <option key={name} value={name}>{name}</option>)}
            </select>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-white/10 text-sm">
              <thead className="bg-black/20 text-left text-xs uppercase tracking-[0.14em] text-white/35">
                <tr><th className="px-4 py-3">Bucket</th><th className="px-4 py-3">Positions</th><th className="px-4 py-3">Points</th><th className="px-4 py-3">Net PnL</th><th className="px-4 py-3">Win rate</th><th className="px-4 py-3">Avg PnL</th><th className="px-4 py-3">Avg R</th></tr>
              </thead>
              <tbody className="divide-y divide-white/8 text-white/60">
                {componentRows.length ? componentRows.map((row) => (
                  <tr key={`${row.component}-${row.bucket}`}>
                    <td className="px-4 py-3 text-white">{row.bucket}</td><td className="px-4 py-3">{row.positions}</td>
                    <td className="px-4 py-3">{number(row.min_points)}–{number(row.max_points)}</td>
                    <td className={`px-4 py-3 ${tone(row.net_pnl)}`}>{money(row.net_pnl)}</td><td className="px-4 py-3">{percent(row.win_rate)}</td>
                    <td className={`px-4 py-3 ${tone(row.average_pnl)}`}>{money(row.average_pnl)}</td><td className={`px-4 py-3 ${tone(row.average_r)}`}>{number(row.average_r)}</td>
                  </tr>
                )) : <tr><td className="px-4 py-6 text-center text-white/35" colSpan={7}>No component buckets available.</td></tr>}
              </tbody>
            </table>
          </div>
        </div>

        {data?.comparison ? (
          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">Run comparison · #{runId} versus #{data.comparison.run_id}</div>
            <div className="mt-1 text-xs text-white/35">Primary fingerprint {data.config_fingerprint?.short} · comparison {data.comparison.config_fingerprint.short}</div>
            <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <Metric label="Return delta" value={percent(data.comparison.delta.return)} valueTone={tone(data.comparison.delta.return)} />
              <Metric label="Net PnL delta" value={money(data.comparison.delta.net_pnl)} valueTone={tone(data.comparison.delta.net_pnl)} />
              <Metric label="Fee delta" value={money(data.comparison.delta.fees)} />
              <Metric label="Avg R delta" value={number(data.comparison.delta.average_position_r)} valueTone={tone(data.comparison.delta.average_position_r)} />
            </div>
            <div className="mt-4 text-xs text-white/45">Changed configuration fields: {data.comparison.config_differences.map((row) => row.key).join(", ") || "none"}</div>
          </div>
        ) : null}

        <div className="rounded-2xl border border-amber-300/15 bg-amber-500/8 p-4 text-sm text-amber-100/70">
          Use 2024 as discovery data. Change one variable per experiment, keep the baseline immutable, and validate candidates unchanged on untouched 2023 and 2025 periods before strategy conclusions.
        </div>
      </div>
    </section>
  );
}
