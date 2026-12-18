import { useSelectedAccount } from "../lib/accountContext";
import { useCallback, useEffect, useRef, useState } from "react";
import { RefreshCcw } from "lucide-react";
import GlassCard from "../components/ui/GlassCard";
import SectionTitle from "../components/ui/SectionTitle";
import PerformanceSummaryStrip from "../components/performance/PerformanceSummaryStrip";
import EquityCurvePanel from "../components/performance/EquityCurvePanel";
import DrawdownPanel from "../components/performance/DrawdownPanel";
import TradeQualityPanel from "../components/performance/TradeQualityPanel";
import DirectionalBreakdownPanel from "../components/performance/DirectionalBreakdownPanel";
import MetricBarChartPanel from "../components/performance/MetricBarChartPanel";
import TradingCalendarPanel from "../components/performance/TradingCalendarPanel";
import { fetchPerformancePageV2 } from "../lib/dashboardV2";
import type { PerformancePageV2Response, PerformanceRangeDays } from "../types/performanceV2";

const BUTTON = "rounded-2xl border border-white/10 bg-white/8 px-4 py-2 text-sm text-white/80 transition hover:bg-white/12 hover:text-white disabled:opacity-50";
const VERSION = "dp1c_compact_performance_page";
const PERIODS = [7, 30, 90, 180, 365] as const;
const fmtDate = (date: string | null) => date ? new Date(date).toLocaleString() : "—";

function Unavailable({ children }: { children: string }) {
  return <div className="rounded-2xl border border-amber-400/20 bg-amber-500/10 p-4 text-sm text-amber-100">{children}</div>;
}

export default function PerformancePage() {
  const { selectedAccountId, selectedAccount } = useSelectedAccount();
  const [rangeDays, setRangeDays] = useState<PerformanceRangeDays>(30);
  const [autoRefresh, setAutoRefresh] = useState(true);
  // Remount on account OR range switch: stale results cannot appear in a new scope.
  return <div className="space-y-6">
    <PerformanceAccountPage key={`${selectedAccountId}:${rangeDays}`} accountId={selectedAccountId}
      accountName={selectedAccount?.account_name} rangeDays={rangeDays} setRangeDays={setRangeDays}
      autoRefresh={autoRefresh} setAutoRefresh={setAutoRefresh} />
    <TradingCalendarPanel key={selectedAccountId} accountId={selectedAccountId} autoRefresh={autoRefresh} />
  </div>;
}

function PerformanceAccountPage({ accountId, accountName, rangeDays, setRangeDays, autoRefresh, setAutoRefresh }: {
  accountId: number; accountName?: string; rangeDays: PerformanceRangeDays;
  setRangeDays: (value: PerformanceRangeDays) => void; autoRefresh: boolean;
  setAutoRefresh: (value: boolean) => void;
}) {
  const [data, setData] = useState<PerformancePageV2Response | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const retry = useRef<number | null>(null);
  const retryCount = useRef(0);

  const load = useCallback(async function run() {
    if (request.current || document.hidden) return;
    if (retry.current !== null) { window.clearTimeout(retry.current); retry.current = null; }
    const controller = new AbortController();
    request.current = controller;
    setRefreshing(true);
    const deadline = window.setTimeout(() => controller.abort(), 33000);
    try {
      const payload = await fetchPerformancePageV2(accountId, 500, 600, rangeDays, controller.signal);
      if (request.current !== controller || controller.signal.aborted) return;
      if (payload.account_id !== accountId || payload.performance_page_v2_version !== VERSION ||
          !payload.sections || !Object.values(payload.sections).some(Boolean) ||
          (payload.sections.equity_window && payload.equity_window?.range_days !== rangeDays) ||
          (payload.sections.account_balance && payload.account_balance_pnl?.account_id !== accountId)) {
        throw new Error("Account, chart range or response version could not be verified.");
      }
      setData(payload);
      setLastUpdated(new Date());
      setError(null);
      retryCount.current = 0;
    } catch (err) {
      if (request.current !== controller) return;
      const message = controller.signal.aborted ? "Performance request timed out." :
        (err instanceof Error ? err.message : "Performance unavailable.");
      const busy = message.includes("Request failed: 429");
      setError(busy ? "Evaluator analytics busy. Refresh or wait for the next attempt." : message);
      // A previous scope may still be finishing server-side after abort.
      // One short retry only; do not continually enqueue expensive reads.
      if (busy && retryCount.current === 0) {
        retryCount.current += 1;
        retry.current = window.setTimeout(() => { retry.current = null; void run(); }, 3000);
      }
    } finally {
      window.clearTimeout(deadline);
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [accountId, rangeDays]);

  useEffect(() => {
    const initial = window.setTimeout(() => { if (!document.hidden) void load(); }, 0);
    return () => {
      window.clearTimeout(initial);
      if (retry.current !== null) window.clearTimeout(retry.current);
      retry.current = null;
      request.current?.abort();
      request.current = null;
    };
  }, [load]);

  const needsInitial = data === null;
  useEffect(() => {
    const visible = () => {
      if (!document.hidden && (autoRefresh || needsInitial)) void load();
    };
    document.addEventListener("visibilitychange", visible);
    const timer = autoRefresh ? window.setInterval(() => {
      if (!document.hidden) { retryCount.current = 0; void load(); }
    }, 60000) : undefined;
    return () => {
      document.removeEventListener("visibilitychange", visible);
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [autoRefresh, needsInitial, load]);

  const chart = data?.equity_window;
  const sample = data?.position_sample;
  return <div className="space-y-6">
    <div className="flex flex-col gap-4 xl:flex-row xl:items-stretch">
      <GlassCard className="flex-1">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <div className="text-3xl font-semibold tracking-tight text-white">Performance</div>
            <div className="mt-2 text-sm text-white/60">Account #{accountId}{accountName ? ` · ${accountName}` : ""}</div>
          </div>
          <div className="rounded-2xl border border-white/10 bg-white/6 px-4 py-3 text-sm text-white/60">
            Last updated: {lastUpdated ? lastUpdated.toLocaleTimeString() : "Not yet"}
          </div>
        </div>
      </GlassCard>
      <GlassCard className="xl:w-[390px]">
        <SectionTitle title="Equity history" subtitle="Chart range from latest recorded snapshot" />
        <div className="flex flex-wrap gap-2 mb-3">
          {PERIODS.map(days => <button type="button" key={days} aria-pressed={rangeDays === days}
            className={`rounded-xl border px-3 py-1.5 text-sm ${rangeDays === days ? "border-violet-400/60 bg-violet-500/20 text-white" : "border-white/10 bg-white/5 text-white/65"}`}
            onClick={() => setRangeDays(days)}>{days}d</button>)}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className={BUTTON} disabled={refreshing} onClick={() => { retryCount.current = 0; void load(); }}>
            <span className="inline-flex items-center gap-2"><RefreshCcw size={16}/>{refreshing ? "Refreshing..." : "Refresh Now"}</span>
          </button>
          <button type="button" className={BUTTON} onClick={() => setAutoRefresh(!autoRefresh)}>
            Auto-refresh: {autoRefresh ? "On (60s)" : "Off"}
          </button>
        </div>
      </GlassCard>
    </div>

    {loading && <GlassCard><div className="text-white/70">Loading performance for Account #{accountId}...</div></GlassCard>}
    {error && <Unavailable>{data ? `Refresh failed; displaying the last verified snapshot for this account and range. ${error}` : error}</Unavailable>}
    {data && <>
      {data.partial && <Unavailable>{`Performance loaded with partial data. ${data.errors.map(e => `${e.source}: ${String(e.error)}`).join("; ") || "See unavailable sections."}`}</Unavailable>}
      <PerformanceSummaryStrip summary={data.summary} />
      {data.sections.account_balance && data.account_balance_pnl ? <div className="text-xs text-white/55">
        Account totals as of {fmtDate(data.account_balance_pnl.updated_at)}. PnL and fees are lifetime totals; drawdown and trade quality use the scopes below.
      </div> : <Unavailable>Account balance totals unavailable; gross PnL, net PnL and fees are not estimated from sampled trades.</Unavailable>}

      {data.sections.equity_window && chart ? <>
        <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-white/65">
          {chart.raw_count > 0 ?
            `${chart.range_days}-day window · ${fmtDate(chart.first_recorded_at)} to ${fmtDate(chart.last_recorded_at)} · ${chart.raw_count.toLocaleString()} recorded snapshots, ${chart.returned_count.toLocaleString()} plotted${chart.downsampled ? " (extrema preserved)" : ""}. Drawdown resets at the window start.` :
            "No equity snapshots recorded for this account."}
        </div>
        <div className="grid gap-6 xl:grid-cols-2">
          <EquityCurvePanel items={data.chart_points} />
          <DrawdownPanel items={data.chart_points} />
        </div>
      </> : <Unavailable>Equity and drawdown window unavailable. Refresh or select a shorter range.</Unavailable>}

      {data.sections.position_outcomes && sample ? <>
        <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-white/65">
          Trade quality and time-based diagnostics use {sample.count} recent positions ({sample.closed_count} closed).
          {sample.truncated ? ` Capped at ${sample.limit}; older positions are excluded.` : " All available positions included."}
          {sample.first_position_at && ` Sample activity: ${fmtDate(sample.first_position_at)} – ${fmtDate(sample.last_position_at)}.`}
          {" "}Independent of the equity chart range.
        </div>
        {sample.closed_count > 0 ? <>
          <div className="grid gap-6 xl:grid-cols-2">
            <TradeQualityPanel summary={data.summary} />
            <DirectionalBreakdownPanel breakdown={data.directional_breakdown} />
          </div>
          <div className="grid gap-6 xl:grid-cols-3">
            <MetricBarChartPanel title="Hourly Performance" subtitle="Sample net PnL by UTC hour" data={data.hourly_performance} xKey="hour" rightLabel="UTC hours" />
            <MetricBarChartPanel title="Weekday Performance" subtitle="Sample net PnL by weekday" data={data.weekday_performance} xKey="weekday" />
            <MetricBarChartPanel title="Session Performance" subtitle="Sample net PnL by trading session" data={data.session_performance} xKey="session" />
          </div>
        </> : <GlassCard><div className="text-white/60">No closed trades in the recent position sample.</div></GlassCard>}
      </> : <Unavailable>Position-outcome diagnostics unavailable; no sampled trade statistics have been estimated.</Unavailable>}
    </>}
  </div>;
}
