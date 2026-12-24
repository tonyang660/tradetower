import { useEffect, useMemo, useState } from "react";
import { FlaskConical, RefreshCcw } from "lucide-react";
import { fetchBacktestResearchAnalytics } from "../../lib/backtestApi";
import type {
  BacktestResearchAnalyticsResponse,
  BacktestResearchBreakdownRow,
} from "../../types/backtests";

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

function PositionTable({ rows }: { rows: BacktestResearchBreakdownRow[] }) {
  return (
    <div className="overflow-x-auto rounded-2xl border border-white/10">
      <table className="min-w-full divide-y divide-white/10 text-sm">
        <thead className="bg-black/20 text-left text-xs uppercase tracking-[0.14em] text-white/35">
          <tr>
            <th className="px-3 py-3">Group</th>
            <th className="px-3 py-3">Positions</th>
            <th className="px-3 py-3">Net PnL</th>
            <th className="px-3 py-3">Gross PnL</th>
            <th className="px-3 py-3">Fees</th>
            <th className="px-3 py-3">Win rate</th>
            <th className="px-3 py-3">PF</th>
            <th className="px-3 py-3">Expectancy</th>
            <th className="px-3 py-3">Avg R</th>
            <th className="px-3 py-3">Median</th>
            <th className="px-3 py-3">P25–P75</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-white/8 text-white/65">
          {rows.length ? rows.map((row, index) => (
            <tr key={`${row.key ?? "row"}-${index}`}>
              <td className="whitespace-nowrap px-3 py-3 text-white">{row.key ?? "unknown"}</td>
              <td className="px-3 py-3">{row.positions}</td>
              <td className={`px-3 py-3 ${tone(row.net_pnl)}`}>{money(row.net_pnl)}</td>
              <td className={`px-3 py-3 ${tone(row.gross_pnl)}`}>{money(row.gross_pnl)}</td>
              <td className="px-3 py-3">{money(row.fees)}</td>
              <td className="px-3 py-3">{percent(row.win_rate)}</td>
              <td className="px-3 py-3">{number(row.profit_factor)}</td>
              <td className={`px-3 py-3 ${tone(row.expectancy)}`}>{money(row.expectancy)}</td>
              <td className={`px-3 py-3 ${tone(row.average_r)}`}>{number(row.average_r)}</td>
              <td className={`px-3 py-3 ${tone(row.median_pnl)}`}>{money(row.median_pnl)}</td>
              <td className="whitespace-nowrap px-3 py-3">{money(row.p25_pnl)} – {money(row.p75_pnl)}</td>
            </tr>
          )) : (
            <tr><td className="px-4 py-6 text-center text-white/35" colSpan={11}>No position-level rows available.</td></tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

const BREAKDOWN_LABELS = {
  side: "Long vs short",
  regime_side: "Entry regime × side",
  strategy_side: "Strategy × side",
  regime_strategy: "Entry regime × strategy",
  symbol_side: "Symbol × side",
  score_regime_side: "Score bucket × regime × side",
  v2_sleeve_subregime: "Strategy × sub-regime",
} as const;

type BreakdownKey = keyof typeof BREAKDOWN_LABELS;
const LEGACY_DIAGNOSTICS = {
  regime_reason: "Regime reason",
  bos_status: "BOS state",
  htf_context: "4h context",
} as const;
const V2_DIAGNOSTICS = {
  v2_subregime: "Sub-regime",
  v2_entry_reason: "Entry reason",
  v2_htf_alignment: "Local 4h direction vs entry",
  v2_btc_context: "BTC direction",
  v2_btc_relation: "BTC direction vs entry",
  v2_btc_correlation_band: "BTC return correlation (72h)",
  v2_planned_stop_atr_band: "Planned stop distance / 1h ATR",
} as const;
const V21_DIAGNOSTICS = {
  ...V2_DIAGNOSTICS,
  v21_active_state: "Allocated regime state",
  v21_state_probability_band: "Entry-state model probability",
} as const;
type DiagnosticKey = keyof typeof LEGACY_DIAGNOSTICS | keyof typeof V21_DIAGNOSTICS;

export default function BacktestResearchAnalyticsPanel({ runId }: { runId: number | null | undefined }) {
  const [data, setData] = useState<BacktestResearchAnalyticsResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [breakdown, setBreakdown] = useState<BreakdownKey>("side");
  const [diagnostic, setDiagnostic] = useState<DiagnosticKey>("regime_reason");

  async function load() {
    if (!runId) return;
    try {
      setLoading(true);
      setError(null);
      setData(await fetchBacktestResearchAnalytics(runId));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load Phase 19A analytics");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    setData(null);
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runId]);

  // Derived active keys prevent stale V1/V2 dropdowns when switching history runs.
  const isV2 = data?.diagnostic_model === "portfolio_v2";
  const breakdownKeys = (Object.keys(BREAKDOWN_LABELS) as BreakdownKey[]).filter(
    (key) => isV2 ? key !== "score_regime_side" : key !== "v2_sleeve_subregime",
  );
  const selectedBreakdown = breakdownKeys.includes(breakdown) ? breakdown : "regime_side";
  const diagnosticLabels = data?.strategy_name === "tradetower_portfolio_v21" ? V21_DIAGNOSTICS : isV2 ? V2_DIAGNOSTICS : LEGACY_DIAGNOSTICS;
  const diagnosticKeys = Object.keys(diagnosticLabels) as DiagnosticKey[];
  const selectedDiagnostic: DiagnosticKey = diagnosticKeys.includes(diagnostic) ? diagnostic : isV2 ? "v2_subregime" : "regime_reason";
  const breakdownRows = useMemo(
    () => data?.breakdowns?.[selectedBreakdown] ?? [],
    [data, selectedBreakdown],
  );
  const diagnosticRows = useMemo(
    () => data?.entry_diagnostics?.[selectedDiagnostic] ?? [],
    [data, selectedDiagnostic],
  );
  const summary = data?.position_summary;
  const costs = data?.cost_reconciliation;
  const path = data?.path_metrics;
  const sl2 = data?.secondary_stop_audit;

  if (!runId) return null;

  return (
    <section className="rounded-[28px] border border-fuchsia-300/15 bg-fuchsia-500/5 p-5 shadow-glass backdrop-blur-xl">
      <div className="mb-4 flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-lg font-semibold tracking-tight text-white">
            <FlaskConical size={18} className="text-fuchsia-200" />
            {isV2 ? "Portfolio V2 Research Analytics" : "Phase 19A Research Analytics"}
          </div>
          <div className="mt-1 text-sm text-white/45">
            Closed-position performance, entry attribution, lifecycle costs, and diagnostic path metrics.
          </div>
        </div>
        <button
          type="button"
          onClick={load}
          disabled={loading}
          className="inline-flex items-center gap-2 rounded-2xl border border-white/10 bg-white/8 px-3 py-2 text-sm text-white/70 transition hover:bg-white/12 disabled:opacity-50"
        >
          <RefreshCcw size={15} className={loading ? "animate-spin" : ""} />
          Refresh
        </button>
      </div>

      {error ? <div className="mb-4 rounded-2xl border border-rose-300/20 bg-rose-500/10 p-4 text-sm text-rose-100">{error}</div> : null}

      <div className="space-y-5">
        <div className="grid gap-3 md:grid-cols-4 xl:grid-cols-8">
          <Metric label="Closed positions" value={summary ? String(summary.positions) : "—"} />
          <Metric label="Gross PnL" value={money(summary?.gross_pnl)} valueTone={tone(summary?.gross_pnl)} />
          <Metric label="Net PnL" value={money(summary?.net_pnl)} valueTone={tone(summary?.net_pnl)} />
          <Metric label="Position fees" value={money(summary?.fees)} />
          <Metric label="Win rate" value={percent(summary?.win_rate)} />
          <Metric label="Profit factor" value={number(summary?.profit_factor)} />
          <Metric label="Expectancy" value={money(summary?.expectancy)} valueTone={tone(summary?.expectancy)} />
          <Metric label="Average R" value={number(summary?.average_r)} valueTone={tone(summary?.average_r)} />
        </div>

        <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div>
              <div className="font-semibold text-white">Position performance</div>
              <div className="text-xs text-white/35">Each row counts complete positions, not TP/SL exit legs.</div>
            </div>
            <select
              value={selectedBreakdown}
              onChange={(event) => setBreakdown(event.target.value as BreakdownKey)}
              className="rounded-xl border border-white/10 bg-slate-950 px-3 py-2 text-sm text-white/70"
            >
              {breakdownKeys.map((key) => (
                <option key={key} value={key}>{BREAKDOWN_LABELS[key]}</option>
              ))}
            </select>
          </div>
          <PositionTable rows={breakdownRows} />
        </div>

        <div className="grid gap-4 xl:grid-cols-2">
          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="font-semibold text-white">Entry diagnostics</div>
                <div className="text-xs text-white/35">Persisted decision context at position entry.</div>
              </div>
              <select
                value={selectedDiagnostic}
                onChange={(event) => setDiagnostic(event.target.value as DiagnosticKey)}
                className="rounded-xl border border-white/10 bg-slate-950 px-3 py-2 text-sm text-white/70"
              >
                {diagnosticKeys.map((key) => (
                  <option key={key} value={key}>{(diagnosticLabels as Partial<Record<DiagnosticKey, string>>)[key]}</option>
                ))}
              </select>
            </div>
            {isV2 ? <p className="mb-3 text-xs leading-5 text-white/45">
              V2 metadata: {String(data?.availability?.v2_metadata_positions ?? 0)}/{summary?.positions ?? 0} positions. Direction is descriptive, not a gate outcome; stop band uses the planned entry.
            </p> : null}
            <PositionTable rows={diagnosticRows} />
          </div>

          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="mb-3">
              <div className="font-semibold text-white">Position outcome paths</div>
              <div className="text-xs text-white/35">Lifecycle sequence from entry through partial exits and final close.</div>
            </div>
            <PositionTable rows={data?.outcome_paths ?? []} />
          </div>
        </div>

        <div className="grid gap-4 xl:grid-cols-3">
          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">Fee reconciliation</div>
            <div className={`mt-1 text-sm ${costs?.reconciled ? "text-emerald-200" : "text-amber-200"}`}>
              {costs ? (costs.reconciled ? "Reconciled" : "Difference detected") : "Not available"}
            </div>
            <div className="mt-3 space-y-1 text-sm text-white/60">
              <div>Filled orders: {money(costs?.filled_order_fees)}</div>
              <div>Positions: {money(costs?.position_fees)}</div>
              <div>Allocated exit legs: {money(costs?.exit_leg_allocated_fees)}</div>
              <div>Run gross − net: {money(costs?.run_gross_minus_net)}</div>
            </div>
            <div className="mt-3 divide-y divide-white/8 text-xs text-white/50">
              {(costs?.by_role ?? []).map((row) => (
                <div key={row.role} className="flex justify-between gap-3 py-2">
                  <span>{row.role} · {row.fills} fills</span><span>{money(row.fees)}</span>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">Secondary-stop audit</div>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <Metric label="Created" value={sl2 ? String(sl2.created) : "—"} />
              <Metric label="Filled" value={sl2 ? String(sl2.filled) : "—"} />
            </div>
            <div className="mt-3 divide-y divide-white/8 text-xs text-white/50">
              {(sl2?.classifications ?? []).map((row) => (
                <div key={row.key} className="flex justify-between gap-3 py-2">
                  <span>{row.key}</span><span>{row.orders}</span>
                </div>
              ))}
            </div>
            <div className="mt-3 text-xs leading-5 text-white/35">{sl2?.note}</div>
          </div>

          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">MAE / MFE</div>
            <div className="mt-3 grid grid-cols-2 gap-3">
              <Metric label="Coverage" value={percent(path?.coverage)} />
              <Metric label="Positions" value={path ? `${path.available_positions}/${path.total_positions}` : "—"} />
              <Metric label="Average MFE" value={path?.average_mfe_r === null ? "—" : `${number(path?.average_mfe_r)}R`} valueTone={tone(path?.average_mfe_r)} />
              <Metric label="Average MAE" value={path?.average_mae_r === null ? "—" : `${number(path?.average_mae_r)}R`} valueTone={tone(path?.average_mae_r)} />
            </div>
            <div className="mt-3 text-xs leading-5 text-white/35">{path?.note}</div>
          </div>
        </div>

        {!isV2 ? <div className="overflow-hidden rounded-2xl border border-white/10 bg-black/12">
          <div className="border-b border-white/10 px-4 py-3">
            <div className="font-semibold text-white">Score component attribution</div>
            <div className="text-xs text-white/35">Average persisted entry-score contribution and subsequent position outcome.</div>
          </div>
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-white/10 text-sm">
              <thead className="bg-black/20 text-left text-xs uppercase tracking-[0.14em] text-white/35">
                <tr>
                  <th className="px-4 py-3">Component</th>
                  <th className="px-4 py-3">Positions</th>
                  <th className="px-4 py-3">Average points</th>
                  <th className="px-4 py-3">Range</th>
                  <th className="px-4 py-3">Net PnL</th>
                  <th className="px-4 py-3">Win rate</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-white/8 text-white/60">
                {(data?.entry_diagnostics?.score_components ?? []).length ? data?.entry_diagnostics?.score_components?.map((row) => (
                  <tr key={row.component}>
                    <td className="px-4 py-3 text-white">{row.component}</td>
                    <td className="px-4 py-3">{row.positions}</td>
                    <td className="px-4 py-3">{number(row.average_points)}</td>
                    <td className="px-4 py-3">{number(row.min_points)} – {number(row.max_points)}</td>
                    <td className={`px-4 py-3 ${tone(row.net_pnl)}`}>{money(row.net_pnl)}</td>
                    <td className="px-4 py-3">{percent(row.win_rate)}</td>
                  </tr>
                )) : (
                  <tr><td className="px-4 py-6 text-center text-white/35" colSpan={6}>No persisted score breakdown available.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div> : null}

        <div className="grid gap-4 xl:grid-cols-2">
          {!isV2 ? <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">Candidate versus strategy score</div>
            <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
              <Metric label="Coverage" value={percent(data?.entry_diagnostics?.score_comparison?.coverage)} />
              <Metric label="Candidate avg" value={number(data?.entry_diagnostics?.score_comparison?.average_candidate_score)} />
              <Metric label="Strategy avg" value={number(data?.entry_diagnostics?.score_comparison?.average_strategy_score)} />
              <Metric label="Average delta" value={number(data?.entry_diagnostics?.score_comparison?.average_delta)} />
            </div>
            <div className="mt-3 text-xs text-white/35">{data?.entry_diagnostics?.score_comparison?.note}</div>
          </div> : <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">V2 entry model</div>
            <p className="mt-2 text-sm leading-6 text-white/55">V2.0 uses deterministic structure and entry triggers. Its fixed eligibility score is not a confidence estimate. V1 score attribution and BOS are not applicable.</p>
          </div>}

          <div className="rounded-2xl border border-white/10 bg-black/12 p-4">
            <div className="font-semibold text-white">Entry decision funnel</div>
            <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-5">
              <Metric label="Submitted" value={String(data?.entry_diagnostics?.decision_funnel?.entry_orders_submitted ?? "—")} />
              <Metric label="Filled" value={String(data?.entry_diagnostics?.decision_funnel?.entry_orders_filled ?? "—")} />
              <Metric label="Closed" value={String(data?.entry_diagnostics?.decision_funnel?.closed_positions ?? "—")} />
              <Metric label="Risk rejected" value={String(data?.entry_diagnostics?.decision_funnel?.production_risk_rejections ?? "—")} />
              <Metric label="Guardian rejected" value={String(data?.entry_diagnostics?.decision_funnel?.guardian_rejections ?? "—")} />
            </div>
            <div className="mt-3 text-xs text-white/35">{data?.entry_diagnostics?.decision_funnel?.note}</div>
          </div>
        </div>

        <div className="rounded-2xl border border-amber-300/15 bg-amber-500/8 p-4 text-sm text-amber-100/70">
          Existing runs support position, decision, lifecycle, and cost analytics when their persisted metadata is present.
          MAE/MFE begins with new Phase 19A runs and never changes strategy decisions or execution outcomes.
        </div>
      </div>
    </section>
  );
}
