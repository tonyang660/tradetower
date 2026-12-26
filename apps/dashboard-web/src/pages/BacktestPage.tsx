
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import {
  AlertTriangle,
  BarChart3,
  CalendarDays,
  Database,
  History,
  Loader2,
  Play,
  RefreshCcw,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Zap,
} from "lucide-react";
import {
  cancelBacktest,
  fetchBacktestProgress,
  fetchBacktestJobs,
  fetchBacktestRuns,
  fetchBacktestStrategies,
  fetchBacktestStrategyDetail,
  startBacktestAsync,
  validateBacktestRunConfig,
} from "../lib/backtestApi";
import type { BacktestJobProgress, BacktestJobSummary, BacktestRunConfig, BacktestRunResponse, BacktestValidationResponse, StrategyOption, V2Sleeve, V21EntrySleeve, V21ManagementProfile } from "../types/backtests";
import BacktestStrategyDetailPanel from "../components/backtest/BacktestStrategyDetailPanel";
import BacktestValidationPanel from "../components/backtest/BacktestValidationPanel";
import BacktestExpandedMetricsPanel from "../components/backtest/BacktestExpandedMetricsPanel";
import BacktestResearchAnalyticsPanel from "../components/backtest/BacktestResearchAnalyticsPanel";
import BacktestRobustnessPanel from "../components/backtest/BacktestRobustnessPanel";
import BacktestChartsPanel from "../components/backtest/BacktestChartsPanel";
import BacktestRunInspector from "../components/backtest/BacktestRunInspector";

type PageTab = "run" | "results" | "history";
const V2_NAME = "tradetower_portfolio_v2";
const V21_NAME = "tradetower_portfolio_v21";
const isPortfolioV2 = (name: string) => name === V2_NAME || name === V21_NAME;
const V2_SLEEVES: { value: V2Sleeve; label: string }[] = [
  { value: "all", label: "All six strategies" },
  { value: "none", label: "No entries (smoke test)" },
  { value: "trend_long", label: "Trend Long" },
  { value: "trend_short", label: "Trend Short" },
  { value: "range_long", label: "Range Long" },
  { value: "range_short", label: "Range Short" },
  { value: "breakout_long", label: "Breakout Long" },
  { value: "breakout_short", label: "Breakout Short" },
];

const V21_ENTRY_SLEEVES = V2_SLEEVES.filter((item): item is { value: V21EntrySleeve; label: string } => item.value !== "all" && item.value !== "none");
const sleeveManagement = (config: BacktestRunConfig, sleeve: V21EntrySleeve): V21ManagementProfile =>
  config.v21_sleeve_management?.[sleeve] ?? (sleeve.startsWith("trend_") ? config.v21_trend_management ?? "fixed" : "fixed");

const managementSummary = (value: { v21_sleeve_management?: Partial<Record<V21EntrySleeve, V21ManagementProfile>> | null; v21_trend_management?: "fixed" | "tp1_half_risk" | null } | null | undefined) => {
  const profiles = Object.entries(value?.v21_sleeve_management ?? {}).filter(([, profile]) => profile !== "fixed");
  return profiles.length ? profiles.map(([sleeve, profile]) => `${sleeve}: ${profile}`).join(" · ") : value?.v21_trend_management === "tp1_half_risk" && !value?.v21_sleeve_management ? "legacy trend half-risk" : "fixed";
};

const DEFAULT_CONFIG: BacktestRunConfig = {
  strategy_name: "tradetower_baseline_v1",
  strategy_version: "1.0.0",
  symbols: ["BTCUSDT", "ETHUSDT"],
  timeframes: ["5m", "15m", "1h", "4h"],
  cycle_timeframe: "5m",
  decision_timeframe: "5m",
  execution_timeframe: "1m",
  execution_data_timeframe: "5m",
  start_time: "2024-01-01T00:00:00Z",
  end_time: "2024-03-01T00:00:00Z",
  starting_capital: 2000,
  max_cycles: 1000,
  risk_per_trade_pct: 1,
  maker_fee_bps: 2,
  taker_fee_bps: 6,
  limit_order_fill_ratio: 1.0,
  slippage_bps: 3,
  spread_bps: 0,
  sl2_enabled: true,
  execution_mode: "current_engine",
  macro_bias_mode: "strategy_default",
  regime_model_version: "feature_factory_v2",
  guardian_max_position_leverage: 15,
  guardian_account_max_notional_multiplier: 10,
  guardian_max_account_exposure_pct: 100,
  data_mode: "local_historical_dataset",
  dataset_id: 1,
  warmup_required_bars: 250,
  preflight_strict: true,
  strategy_validation_strict_timeframes: false,
  research_experiment_enabled: false,
  research_allowed_sides: [],
  research_excluded_regime_reasons: [],
  research_min_strategy_score: null,
};

const TIMEFRAME_OPTIONS = ["5m", "15m", "1h", "4h", "1d"];

const BACKTEST_TIMELINE_CONFIG = {
  cycle_timeframe: "5m",
  decision_timeframe: "5m",
  execution_timeframe: "1m",
  execution_data_timeframe: "5m",
} as const;

function normalizeBacktestTimelineConfig(config: BacktestRunConfig): BacktestRunConfig {
  const requiredTimeframes = ["5m", "15m", "1h", "4h"];
  const timeframes = Array.from(new Set([...requiredTimeframes, ...(config.timeframes ?? [])]));
  return {
    ...config,
    ...BACKTEST_TIMELINE_CONFIG,
    timeframes,
  };
}

function asArray(value: unknown): any[] {
  return Array.isArray(value) ? value : [];
}

function getStrategyObject(payload: any): any {
  if (!payload) return null;
  return payload.strategy ?? payload.detail ?? payload.item ?? payload;
}

function normalizeStrategies(payload: any): StrategyOption[] {
  if (payload?.ok !== true) throw new Error(payload?.error || "Strategy registry unavailable.");
  const rows = [...asArray(payload.strategies), ...asArray(payload.items), ...asArray(payload.data)];
  const options = new Map<string, StrategyOption>();
  for (const item of rows) {
    if (!item || typeof item !== "object") continue;
    const name = item.name ?? item.strategy_name;
    const version = item.runtime_version ?? (typeof item.version === "string" ? item.version : item.version?.version);
    if (typeof name !== "string" || !name || typeof version !== "string" || !version) continue;
    if (!options.has(name)) options.set(name, { name, version });
  }
  if (!options.size) throw new Error("Engine did not return a usable strategy registry with versions.");
  return Array.from(options.values());
}

function normalizeRuns(payload: any): any[] {
  return asArray(payload?.runs ?? payload?.items ?? payload?.data);
}

function textValue(value: unknown, fallback = "—") {
  if (value === null || value === undefined) return fallback;
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  return fallback;
}

function money(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `$${value.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function pct(value: number | null | undefined) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${value.toFixed(2)}%`;
}

function numberFmt(value: number | null | undefined, digits = 2) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return value.toFixed(digits);
}

function Panel({ title, subtitle, icon, children }: { title: string; subtitle?: string; icon?: ReactNode; children: ReactNode }) {
  return (
    <section className="rounded-[28px] border border-white/10 bg-white/6 p-5 shadow-glass backdrop-blur-xl">
      <div className="mb-4 flex items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2 text-lg font-semibold tracking-tight text-white">
            {icon}
            {title}
          </div>
          {subtitle ? <div className="mt-1 text-sm text-white/45">{subtitle}</div> : null}
        </div>
      </div>
      {children}
    </section>
  );
}

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block">
      <div className="mb-1.5 text-xs font-medium uppercase tracking-[0.16em] text-white/40">{label}</div>
      {children}
      {hint ? <div className="mt-1 text-xs text-white/35">{hint}</div> : null}
    </label>
  );
}

function inputClass() {
  return "w-full rounded-2xl border border-white/10 bg-black/20 px-3 py-2 text-sm text-white outline-none transition placeholder:text-white/25 focus:border-cyan-300/40 focus:bg-black/30";
}

function MetricTile({ label, value, tone = "neutral" }: { label: string; value: string; tone?: "neutral" | "good" | "bad" }) {
  const color = tone === "good" ? "text-emerald-200" : tone === "bad" ? "text-rose-200" : "text-white";
  return (
    <div className="rounded-2xl border border-white/10 bg-black/18 p-4">
      <div className="text-xs uppercase tracking-[0.18em] text-white/35">{label}</div>
      <div className={`mt-2 truncate text-2xl font-semibold ${color}`}>{value}</div>
    </div>
  );
}

function TopTab({ active, icon, title, subtitle, onClick }: { active: boolean; icon: ReactNode; title: string; subtitle: string; onClick: () => void }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`rounded-[24px] border p-4 text-left transition ${
        active
          ? "border-cyan-300/30 bg-cyan-400/12 text-white shadow-glass"
          : "border-white/10 bg-white/6 text-white/55 hover:bg-white/10"
      }`}
    >
      <div className="flex items-center gap-2 text-sm font-semibold">
        {icon}
        {title}
      </div>
      <div className="mt-1 text-xs text-white/40">{subtitle}</div>
    </button>
  );
}

export default function BacktestPage() {
  const [pageTab, setPageTab] = useState<PageTab>("run");
  const [selectedRunId, setSelectedRunId] = useState<number | null>(null);
  const [config, setConfig] = useState<BacktestRunConfig>(DEFAULT_CONFIG);
  const [symbolsText, setSymbolsText] = useState(DEFAULT_CONFIG.symbols.join(", "));
  const [strategies, setStrategies] = useState<StrategyOption[]>([]);
  const [registryLoading, setRegistryLoading] = useState(true);
  const [registryError, setRegistryError] = useState<string | null>(null);
  const isV2 = isPortfolioV2(config.strategy_name);
  const [strategyDetail, setStrategyDetail] = useState<any | null>(null);
  const [runs, setRuns] = useState<any[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const submittingRef = useRef(false);
  const [jobs, setJobs] = useState<BacktestJobSummary[]>([]);
  const [jobsError, setJobsError] = useState<string | null>(null);
  const [jobsRefresh, setJobsRefresh] = useState(0);
  const [progressError, setProgressError] = useState<string | null>(null);
  const [jobMissing, setJobMissing] = useState(false);
  const initialJobSelection = useRef(true);
  const selectionRef = useRef<string | null>(null);
  const [result, setResult] = useState<BacktestRunResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [backendValidation, setBackendValidation] = useState<BacktestValidationResponse | null>(null);
  const [validatingConfig, setValidatingConfig] = useState(false);
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [jobProgress, setJobProgress] = useState<BacktestJobProgress | null>(null);
  const [cancellingJob, setCancellingJob] = useState(false);

  useEffect(() => {
    loadBootstrap();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    let cancelled = false;
    setStrategyDetail(null);
    setBackendValidation(null);
    fetchBacktestStrategyDetail(config.strategy_name).then((response) => {
      if (!cancelled) setStrategyDetail(getStrategyObject(response));
    }).catch(() => {
      if (!cancelled) setStrategyDetail(null);
    });
    return () => { cancelled = true; };
  }, [config.strategy_name]);

  // The engine owns job identity and queue order; they are not tied to this tab.
  useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    async function pollJobs() {
      try {
        const response = await fetchBacktestJobs();
        if (stopped) return;
        if (!response.ok) throw new Error(response.error ?? "Job list unavailable");
        setJobs(response.jobs ?? []);
        setJobsError(null);
        if (initialJobSelection.current) {
          initialJobSelection.current = false;
          const first = response.jobs.find((job) => job.job_id === response.active_job_id)
            ?? response.jobs.find((job) => job.status === "queued");
          if (first) selectJob(first.job_id);
        }
      } catch (err) {
        if (!stopped) setJobsError(err instanceof Error ? err.message : "Job list unavailable");
      } finally {
        if (!stopped) timer = window.setTimeout(pollJobs, 3000);
      }
    }
    void pollJobs();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [jobsRefresh]);

  // Refresh persisted history while it is visible. Never load full run bundles.
  useEffect(() => {
    if (pageTab !== "history") return;
    let stopped = false;
    let timer: number | undefined;
    async function pollHistory() {
      try {
        const response = await fetchBacktestRuns(20);
        if (!stopped) setRuns(normalizeRuns(response));
      } catch { /* keep the last successful history */ }
      if (!stopped) timer = window.setTimeout(pollHistory, 10000);
    }
    void pollHistory();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [pageTab]);

  useEffect(() => {
    if (!selectedJobId) return;
    const jobId = selectedJobId;
    let stopped = false;
    let timer: number | undefined;
    async function poll() {
      let terminal = false;
      try {
        const progress = await fetchBacktestProgress(jobId);
        if (stopped || selectionRef.current !== jobId) return;
        if (!progress.ok || !progress.job) {
          if (progress.error === "job_not_found") {
            setProgressError("This job is no longer in the engine registry. Check History for its saved run; do not resubmit blindly.");
            setJobMissing(true);
            terminal = true;
            return;
          }
          throw new Error(progress.error ?? "Progress unavailable");
        }
        setProgressError(null);
        setJobProgress(progress);
        const job = progress.job;
        if (["completed", "failed", "cancelled"].includes(job.status)) {
          terminal = true;
          setResult(job.result ?? null);
          if (job.status === "completed") {
            setSelectedRunId(job.run_id ?? job.result?.run_id ?? job.result?.summary?.run_id ?? null);
          }
          void fetchBacktestRuns(20).then((r) => {
            if (!stopped) setRuns(normalizeRuns(r));
          }).catch(() => {});
        }
      } catch (err) {
        if (!stopped && selectionRef.current === jobId)
          setProgressError((err instanceof Error ? err.message : "Progress temporarily unavailable") + " — retrying.");
      } finally {
        if (!stopped && !terminal) timer = window.setTimeout(poll, 1500);
      }
    }
    void poll();
    return () => { stopped = true; window.clearTimeout(timer); };
  }, [selectedJobId]);

  function selectJob(jobId: string, initial?: BacktestJobProgress) {
    initialJobSelection.current = false;
    // Reopening the same job from History keeps its last received snapshot.
    if (selectionRef.current === jobId && !initial) return;
    selectionRef.current = jobId;
    setSelectedJobId(jobId);
    setJobProgress(initial ?? null);
    setProgressError(null);
    setJobMissing(false);
    setResult(null);
    setSelectedRunId(null);
  }

  function selectSavedRun(runId: number) {
    initialJobSelection.current = false;
    selectionRef.current = null;
    setSelectedJobId(null);
    setJobProgress(null);
    setProgressError(null);
    setJobMissing(false);
    setResult(null);
    setSelectedRunId(runId);
    setPageTab("results");
  }

  async function loadBootstrap() {
    // Registry must not wait for history. Never present a fake baseline-only catalog.
    setRegistryLoading(true);
    setRegistryError(null);
    const catalogTask = fetchBacktestStrategies().then((strategyPayload) => {
      const options = normalizeStrategies(strategyPayload);
      setStrategies(options);
      setConfig((current) => options.some((item) => item.name === current.strategy_name)
        ? current : { ...current, strategy_name: options[0].name });
    }).catch((err) => {
      setStrategies([]);
      setRegistryError(err instanceof Error ? err.message : "Failed to load strategy registry.");
    }).finally(() => setRegistryLoading(false));
    const historyTask = fetchBacktestRuns(20).then((runPayload) => {
      setRuns(normalizeRuns(runPayload));
    }).catch(() => { /* keep existing history if unavailable */ });
    await Promise.all([catalogTask, historyTask]);
  }

  function update<K extends keyof BacktestRunConfig>(key: K, value: BacktestRunConfig[K]) {
    setConfig((current) => ({ ...current, [key]: value }));
  }

  function toggleTimeframe(timeframe: string) {
    setConfig((current) => {
      const exists = current.timeframes.includes(timeframe);
      const next = exists ? current.timeframes.filter((item) => item !== timeframe) : [...current.timeframes, timeframe];
      return { ...current, timeframes: next };
    });
  }

  const payload = useMemo<BacktestRunConfig>(() => {
    const symbols = symbolsText.split(",").map((value) => value.trim().toUpperCase()).filter(Boolean);
    const strategyVersion = strategies.find((item) => item.name === config.strategy_name)?.version;
    const { v2_sleeve, v2_btc_alignment, v2_model_sha256, v2_compression_enabled, v21_entry_timeframe, v21_range_mode, v21_trend_management, v21_trend_long_mode, v21_sleeve_management: _sleeveManagement, ...common } = config;
    const modelConfig = isPortfolioV2(config.strategy_name)
      ? { v2_sleeve: v2_sleeve ?? "all", v2_btc_alignment: v2_btc_alignment ?? false, sl2_enabled: false, research_experiment_enabled: false }
      : {};
    return normalizeBacktestTimelineConfig({ ...common, ...modelConfig, ...(config.strategy_name === V21_NAME ? { v2_model_sha256: (v2_model_sha256 ?? "").trim(), v2_compression_enabled: v2_compression_enabled ?? true, v21_entry_timeframe: v21_entry_timeframe ?? "1h", v21_range_mode: v21_range_mode ?? "legacy", v21_trend_management: v21_trend_management ?? "fixed", v21_trend_long_mode: v21_trend_long_mode ?? "channel_break_24h_expansion", v21_sleeve_management: Object.fromEntries(V21_ENTRY_SLEEVES.map(({ value }) => [value, sleeveManagement(config, value)])) } : {}), symbols, strategy_version: strategyVersion });
  }, [config, symbolsText, strategies]);

  const validation = useMemo(() => {
    const issues: string[] = [];
    if (registryLoading || registryError || !payload.strategy_version) issues.push("A registered strategy and engine version are required.");
    if (!payload.strategy_name) issues.push("Strategy is required.");
    if (isPortfolioV2(payload.strategy_name) && !payload.symbols.includes("BTCUSDT")) issues.push("V2 requires BTCUSDT in the symbol universe.");
    if (payload.strategy_name === V21_NAME && !/^[0-9a-f]{64}$/.test(payload.v2_model_sha256 ?? "")) issues.push("V2.1 requires the trained model SHA-256.");
    const longActive = payload.v2_sleeve === "all" || payload.v2_sleeve === "trend_long";
    const shortActive = payload.v2_sleeve === "all" || payload.v2_sleeve === "trend_short";
    const channelLong = payload.v21_trend_long_mode !== "ema_reclaim";
    if (payload.strategy_name === V21_NAME && longActive && channelLong && payload.v21_entry_timeframe !== "1h") issues.push("Channel Trend Long requires 1h entries; select experimental EMA for 5m entries.");
    if (payload.strategy_name === V21_NAME && longActive && !channelLong && sleeveManagement(payload, "trend_long") === "atr_floor_1_5") issues.push("The ATR floor experiment requires channel Trend Long.");
    if (payload.strategy_name === V21_NAME && payload.v21_entry_timeframe !== "1h" && ((longActive && sleeveManagement(payload, "trend_long") === "tp1_half_risk") || (shortActive && sleeveManagement(payload, "trend_short") === "tp1_half_risk"))) issues.push("Trend TP1 half-risk management requires hourly entries.");
    if (payload.strategy_name === V21_NAME && (payload.v21_range_mode === "sweep_reclaim" || payload.v21_range_mode === "sweep_retest_short" || payload.v21_range_mode === "sweep_or_edge_short") && payload.v21_entry_timeframe !== "1h") issues.push("Sweep/reclaim and retest require the hourly entry trigger.");
    if (payload.strategy_name === V21_NAME && (payload.v21_range_mode === "sweep_retest_short" || payload.v21_range_mode === "sweep_or_edge_short") && payload.v2_sleeve !== "range_short") issues.push("Range Short reconstruction requires the isolated Range Short sleeve.");
    if (!payload.symbols.length) issues.push("At least one symbol is required.");
    if (!payload.timeframes.length) issues.push("At least one timeframe is required.");
    if (payload.cycle_timeframe !== "5m") issues.push("Backtest cycle timeframe must be 5m for production parity.");
    if (payload.decision_timeframe !== "5m") issues.push("Decision timeframe must be 5m for production parity.");
    if (payload.execution_timeframe !== "1m") issues.push("Execution timeframe must be 1m for paper-order parity.");
    if (payload.execution_data_timeframe !== "5m") issues.push("Execution data timeframe must be 5m.");
    if (!payload.start_time || !payload.end_time) issues.push("Start and end dates are required.");
    if (payload.starting_capital <= 0) issues.push("Starting capital must be positive.");
    if (payload.risk_per_trade_pct <= 0) issues.push("Risk per trade must be positive.");
    if (payload.dataset_id <= 0 && payload.data_mode === "local_historical_dataset") issues.push("Dataset ID is required for local historical data.");
    return issues;
  }, [payload, registryLoading, registryError]);

  async function handleValidateConfig() {
    if (validation.length > 0) return;
    try {
      setValidatingConfig(true);
      setError(null);
      const response = await validateBacktestRunConfig(payload);
      setBackendValidation(response);
    } catch (err) {
      setBackendValidation(null);
      setError(err instanceof Error ? err.message : "Validation failed");
    } finally {
      setValidatingConfig(false);
    }
  }

  async function handleRun() {
    if (validation.length > 0 || submittingRef.current) return;
    submittingRef.current = true;
    setSubmitting(true);
    setError(null);
    try {
      const validationResponse = await validateBacktestRunConfig(payload);
      setBackendValidation(validationResponse);
      if (validationResponse?.validation?.valid === false || validationResponse?.valid === false) {
        setError("Configuration validation failed.");
        return;
      }
      const started = await startBacktestAsync(payload);
      const jobId = started.job_id ?? started.job?.job_id;
      if (!started.ok || !jobId) {
        setError(started.error ?? "Failed to submit backtest");
        return;
      }
      selectJob(jobId, started);
      // Follow the submitted job immediately; the list poll will discover
      // concurrent terminal/UI submissions and update the queue position.
    } catch (err) {
      setError((err instanceof Error ? err.message : "Backtest submission failed") + " — check History before retrying.");
    } finally {
      submittingRef.current = false;
      setSubmitting(false);
    }
  }

  async function handleCancelBacktest() {
    if (!selectedJobId || cancellingJob) return;
    const jobId = selectedJobId;
    try {
      setCancellingJob(true);
      const response = await cancelBacktest(jobId);
      if (!response.ok) throw new Error(response.error ?? "Cancellation failed");
      if (selectionRef.current === jobId) setJobProgress(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to cancel backtest");
    } finally {
      setCancellingJob(false);
    }
  }

  const currentRunId = selectedRunId;
  const saved = runs.find((run) => Number(run.run_id) === currentRunId);
  const metric = (value: unknown) => value == null || !Number.isFinite(Number(value)) ? undefined : Number(value);
  const summary = result?.summary ?? (saved?.status === "completed" ? {
    run_id: Number(saved.run_id),
    final_equity: metric(saved.final_equity),
    return_pct: saved.return_pct == null && saved.final_equity != null && Number(saved.starting_capital) > 0
      ? (Number(saved.final_equity) / Number(saved.starting_capital) - 1) * 100 : metric(saved.return_pct),
    gross_pnl: metric(saved.gross_pnl), net_pnl: metric(saved.net_pnl),
    max_drawdown_pct: metric(saved.max_drawdown_pct), total_trades: metric(saved.total_trades),
    win_rate: metric(saved.win_rate), profit_factor: metric(saved.profit_factor),
  } : undefined);
  const returnTone = (summary?.return_pct ?? 0) > 0 ? "good" : (summary?.return_pct ?? 0) < 0 ? "bad" : "neutral";
  const activeJob = jobProgress?.job;
  const selectedJobSummary = jobs.find((job) => job.job_id === selectedJobId);
  const jobStatus = activeJob?.status ?? selectedJobSummary?.status;
  const running = !jobMissing && (jobStatus === "running" || jobStatus === "queued");
  const queuePosition = activeJob?.queue_position ?? selectedJobSummary?.queue_position;
  const progressPct = Math.max(0, Math.min(100, activeJob?.progress_pct ?? selectedJobSummary?.progress_pct ?? (result?.ok ? 100 : 0)));
  const elapsedSeconds = activeJob?.elapsed_seconds ?? 0;
  const etaSeconds = activeJob?.estimated_remaining_seconds ?? null;
  const progressLogs = activeJob?.logs ?? [];
  const queuedCount = jobs.filter((job) => job.status === "queued").length;
  const engineBusy = running || jobs.some((job) => job.status === "running" || job.status === "queued");
  const liveJobs = jobs.filter((job) => job.status === "running" || job.status === "queued");
  // Include terminal jobs without a DB run (cancelled while queued or failed
  // before allocation), and bridge the short interval before history refresh.
  const recentJobs = jobs.filter((job) => !liveJobs.includes(job) &&
    (job.run_id == null || !runs.some((r) => Number(r.run_id) === job.run_id))).slice(0, 8);
  const historyJobs = [...liveJobs, ...recentJobs];
  const visibleRuns = runs.filter((run) => !historyJobs.some((job) => job.run_id === Number(run.run_id)));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="text-[11px] uppercase tracking-[0.28em] text-cyan-200/55">Backtest</div>
          <h1 className="mt-2 text-3xl font-semibold tracking-tight text-white">Backtest Lab</h1>
          <p className="mt-2 max-w-3xl text-sm leading-6 text-white/50">
            Configure runs, review results, and inspect past tests.
          </p>
        </div>
        <div className="flex items-center gap-2 rounded-2xl border border-cyan-300/15 bg-cyan-400/10 px-4 py-2 text-sm text-cyan-100">
          <Database size={16} />
          Dataset #{config.dataset_id}
        </div>
      </div>

      <div className="grid gap-3 lg:grid-cols-3">
        <TopTab active={pageTab === "run"} onClick={() => setPageTab("run")} icon={<Settings2 size={16} />} title="Run" subtitle="Configuration and progress" />
        <TopTab active={pageTab === "results"} onClick={() => setPageTab("results")} icon={<BarChart3 size={16} />} title="Results" subtitle="Metrics, charts, and details" />
        <TopTab active={pageTab === "history"} onClick={() => setPageTab("history")} icon={<History size={16} />} title="History" subtitle="Queue and previous backtests" />
      </div>

      {error ? <div className="rounded-3xl border border-rose-400/20 bg-rose-500/10 p-4 text-sm text-rose-100">{error}</div> : null}

      {pageTab === "run" ? (
        <div className="grid gap-5 xl:grid-cols-[420px_1fr]">
          <Panel title="Run Configuration" subtitle="Choose the data, strategy, and risk settings." icon={<SlidersHorizontal size={18} className="text-cyan-200" />}>
            <div className="space-y-5">
              <div className="grid gap-3">
                <Field label="Strategy">
                  <div className="flex gap-2">
                    <select className={inputClass()} disabled={registryLoading || !strategies.length || submitting} value={strategies.some((item) => item.name === config.strategy_name) ? config.strategy_name : ""} onChange={(event) => update("strategy_name", event.target.value)}>
                      {!strategies.length ? <option value="">{registryLoading ? "Loading registry..." : "Registry unavailable"}</option> : null}
                      {strategies.map((item) => (
                        <option key={item.name} value={item.name} className="bg-slate-950">{item.name === V2_NAME ? "TradeTower Portfolio V2.0 (control)" : item.name === V21_NAME ? "TradeTower Portfolio V2.1 (probabilistic)" : item.name}</option>
                      ))}
                    </select>
                    <button type="button" disabled={registryLoading} title="Refresh engine strategy registry" aria-label="Refresh strategy registry" onClick={loadBootstrap} className="rounded-2xl border border-white/10 px-3 text-white/70 disabled:opacity-50"><RefreshCcw size={16} /></button>
                  </div>
                </Field>
                {registryError ? <p className="text-sm text-rose-200">{registryError}</p> : null}
                {!registryLoading && !registryError && strategies.length > 0 && !strategies.some((item) => item.name === V2_NAME) ? (
                  <p className="text-xs text-amber-200">Portfolio V2 is not registered by the running engine. Check the engine /strategies endpoint and the deployed image, then refresh.</p>
                ) : null}
                <Field label="Strategy version" hint="Reported by the running engine.">
                  <input className={inputClass()} value={payload.strategy_version ?? ""} readOnly />
                </Field>
                {isV2 ? (
                  <div className="grid gap-3 rounded-2xl border border-cyan-300/15 bg-cyan-400/8 p-3">
                    {config.strategy_name === V21_NAME ? (
                      <Field label="V2.1 model SHA-256" hint="Paste the digest printed by Phase 19E.2 training.">
                        <input className={inputClass()} value={config.v2_model_sha256 ?? ""} onChange={(event) => update("v2_model_sha256", event.target.value)} placeholder="64 lowercase hex characters" />
                      </Field>
                    ) : null}
                    {config.strategy_name === V21_NAME ? (
                      <Field label="Entry trigger timeframe" hint="5m uses the frozen hourly setup. The regime classifier remains hourly.">
                        <select className={inputClass()} value={config.v21_entry_timeframe ?? "1h"} onChange={(event) => update("v21_entry_timeframe", event.target.value as "1h" | "5m")}>
                          <option value="1h">1h — reference</option>
                          <option value="5m">5m — experimental</option>
                        </select>
                      </Field>
                    ) : null}
                    {config.strategy_name === V21_NAME ? (
                      <Field label="Range strategy" hint="Sweep/reclaim uses hourly failed breaches and midpoint exits. Short reconstruction modes require the Range Short sleeve and 1h entries.">
                        <select className={inputClass()} value={config.v21_range_mode ?? "legacy"} onChange={(event) => update("v21_range_mode", event.target.value as "legacy" | "sweep_reclaim" | "sweep_retest_short" | "sweep_or_edge_short")}>
                          <option value="legacy">Legacy — reference</option>
                          <option value="sweep_reclaim">Sweep / reclaim — experimental</option>
                          <option value="sweep_retest_short">Sweep / short retest — sparse research variant</option>
                          <option value="sweep_or_edge_short">Sweep + upper-edge short — isolated experiment</option>
                        </select>
                      </Field>
                    ) : null}
                    {config.strategy_name === V21_NAME ? (
                      <Field label="Trend Long entry" hint="Reference: 24h channel + local 24h RMS ≥ prior 6d RMS. Channel entries always require hourly triggers and aligned BTC (non-BTC assets), including in portfolio runs.">
                        <select className={inputClass()} value={config.v21_trend_long_mode ?? "channel_break_24h_expansion"} onChange={(event) => update("v21_trend_long_mode", event.target.value as "ema_reclaim" | "channel_break_24h" | "channel_break_24h_expansion")}>
                          <option value="channel_break_24h_expansion">24h channel + volatility expansion — reference</option>
                          <option value="channel_break_24h">24h channel — experimental control</option>
                          <option value="ema_reclaim">EMA reclaim — experimental legacy control</option>
                        </select>
                      </Field>
                    ) : null}
                    {config.strategy_name === V21_NAME ? (
                      <div className="grid gap-2">
                        <p className="text-sm font-medium text-white/90">Position management by entry sleeve</p>
                        <p className="text-xs text-white/50">Fixed retains existing exits. Test one change per sleeve; the profile stays with the position after regime changes.</p>
                        {V21_ENTRY_SLEEVES.filter(({ value }) => (config.v2_sleeve ?? "all") === "all" || config.v2_sleeve === value).map(({ value, label }) => (
                          <Field key={value} label={label}>
                            <select className={inputClass()} value={sleeveManagement(config, value)} onChange={(event) => update("v21_sleeve_management", { ...config.v21_sleeve_management, [value]: event.target.value as V21ManagementProfile })}>
                              <option value="fixed">Fixed — reference</option>
                              <option value="fast_stop_fallback">Immediate fallback on breached stop — experimental</option>
                              {value.startsWith("trend_") && <option value="tp1_half_risk">TP1 half-risk stop — experimental</option>}
                              {value.startsWith("trend_") && <option value="tp_runner_30_30_40">TP allocation 30 / 30 / 40 — experimental</option>}
                              {value === "trend_long" && <option value="atr_floor_1_5">Initial stop floor 1.5 ATR — experimental</option>}
                            </select>
                          </Field>
                        ))}
                      </div>
                    ) : null}
                    <Field label="V2 strategy sleeve">
                      <select className={inputClass()} value={config.v2_sleeve ?? "all"} onChange={(event) => update("v2_sleeve", event.target.value as V2Sleeve)}>
                        {V2_SLEEVES.map((item) => <option key={item.value} value={item.value} className="bg-slate-950">{item.label}</option>)}
                      </select>
                    </Field>
                    <label className="flex items-center justify-between gap-3 text-sm text-white/80">
                      <span>BTC directional alignment {config.strategy_name === V21_NAME ? <span className="block text-xs text-white/50">Channel Trend Long always uses BTC alignment; toggle controls other eligible directional sleeves.</span> : null}</span>
                      <input type="checkbox" checked={config.v2_btc_alignment ?? false} onChange={(event) => update("v2_btc_alignment", event.target.checked)} className="h-4 w-4 accent-cyan-300" />
                    </label>
                    {config.strategy_name === V21_NAME ? (
                      <label className="flex items-center justify-between gap-3 text-sm text-white/80">
                        <span>Compression entries enabled <span className="block text-xs text-white/50">Disable new compression entries only; classification and reversal remain active.</span></span>
                        <input type="checkbox" checked={config.v2_compression_enabled ?? true} onChange={(event) => update("v2_compression_enabled", event.target.checked)} className="h-4 w-4 accent-cyan-300" />
                      </label>
                    ) : null}
                    <p className="text-xs leading-5 text-white/50">Applies to non-BTC trend and breakout entries. V2 uses protective and partial exits; V2.1 can opt into trend-only TP1 management. Legacy SL2 and research overrides are disabled.</p>
                  </div>
                ) : null}
                <Field label="Symbols" hint="Comma-separated symbols.">
                  <input className={inputClass()} value={symbolsText} onChange={(event) => setSymbolsText(event.target.value)} />
                </Field>
              </div>

              <div>
                <div className="mb-2 text-xs font-medium uppercase tracking-[0.16em] text-white/40">Timeframes</div>
                <div className="mb-2 rounded-2xl border border-cyan-300/15 bg-cyan-400/10 p-3 text-xs leading-5 text-cyan-100/80">
                  {isV2 ? `Cycle: 5m · Entry decision: ${config.strategy_name === V21_NAME && config.v21_entry_timeframe === "5m" ? "5m close (hourly setup)" : "hourly close"} · Structure: 4h · Execution: logical 1m on 5m data` : "Cycle: 5m · Decision: 5m · Execution: logical 1m · Primary strategy TF: 15m"}
                </div>
                <div className="flex flex-wrap gap-2">
                  {TIMEFRAME_OPTIONS.map((timeframe) => {
                    const active = config.timeframes.includes(timeframe);
                    return (
                      <button
                        key={timeframe}
                        type="button"
                        onClick={() => toggleTimeframe(timeframe)}
                        className={`rounded-2xl border px-3 py-2 text-sm transition ${active ? "border-cyan-300/30 bg-cyan-400/15 text-cyan-100" : "border-white/10 bg-white/6 text-white/55 hover:bg-white/10"}`}
                      >
                        {timeframe}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-2">
                <Field label="Start date"><input className={inputClass()} value={config.start_time} onChange={(event) => update("start_time", event.target.value)} /></Field>
                <Field label="End date"><input className={inputClass()} value={config.end_time} onChange={(event) => update("end_time", event.target.value)} /></Field>
                <Field label="Starting capital"><input className={inputClass()} type="number" value={config.starting_capital} onChange={(event) => update("starting_capital", Number(event.target.value))} /></Field>
                <Field label="Max cycles"><input className={inputClass()} type="number" value={config.max_cycles} onChange={(event) => update("max_cycles", Number(event.target.value))} /></Field>
                <Field label="Risk / trade %"><input className={inputClass()} type="number" step="0.1" value={config.risk_per_trade_pct} onChange={(event) => update("risk_per_trade_pct", Number(event.target.value))} /></Field>
                <Field label="Position leverage"><input className={inputClass()} type="number" value={config.guardian_max_position_leverage} onChange={(event) => update("guardian_max_position_leverage", Number(event.target.value))} /></Field>
                <Field label="Maker fee bps"><input className={inputClass()} type="number" value={config.maker_fee_bps} onChange={(event) => update("maker_fee_bps", Number(event.target.value))} /></Field>
                <Field label="Taker fee bps"><input className={inputClass()} type="number" value={config.taker_fee_bps} onChange={(event) => update("taker_fee_bps", Number(event.target.value))} /></Field>
                <Field label="Limit fill ratio"><input className={inputClass()} type="number" step="0.05" value={config.limit_order_fill_ratio} onChange={(event) => update("limit_order_fill_ratio", Number(event.target.value))} /></Field>
                <Field label="Slippage bps"><input className={inputClass()} type="number" value={config.slippage_bps} onChange={(event) => update("slippage_bps", Number(event.target.value))} /></Field>
                <Field label="Spread bps"><input className={inputClass()} type="number" value={config.spread_bps ?? 0} onChange={(event) => update("spread_bps", Number(event.target.value))} /></Field>
                <Field label="Dataset ID"><input className={inputClass()} type="number" value={config.dataset_id} onChange={(event) => update("dataset_id", Number(event.target.value))} /></Field>
              </div>

              <div className="grid gap-3">
                <Field label="Execution mode">
                  <select className={inputClass()} value={config.execution_mode} onChange={(event) => update("execution_mode", event.target.value)}>
                    <option className="bg-slate-950" value="current_engine">Current engine</option>
                    <option className="bg-slate-950" value="realistic_execution_pending">Realistic execution pending</option>
                  </select>
                </Field>
                <Field label="Macro bias">
                  <select className={inputClass()} value={config.macro_bias_mode} onChange={(event) => update("macro_bias_mode", event.target.value)}>
                    <option className="bg-slate-950" value="strategy_default">Strategy default</option>
                    <option className="bg-slate-950" value="disabled">Disabled</option>
                    <option className="bg-slate-950" value="btc_macro_proxy">BTC macro proxy</option>
                  </select>
                </Field>
              </div>

              {!isV2 ? <div className="rounded-2xl border border-amber-300/15 bg-amber-500/8 p-4">
                <label className="flex items-center justify-between gap-3 text-sm text-amber-100/80">
                  <span>
                    <span className="block font-medium">Controlled research experiment</span>
                    <span className="mt-1 block text-xs text-amber-100/50">Default off preserves the production-parity baseline.</span>
                  </span>
                  <input
                    type="checkbox"
                    checked={Boolean(config.research_experiment_enabled)}
                    onChange={(event) => update("research_experiment_enabled", event.target.checked)}
                    className="h-4 w-4 accent-amber-300"
                  />
                </label>
                <div className="mt-4 grid gap-3 md:grid-cols-2">
                  <Field label="Allowed side">
                    <select
                      className={inputClass()}
                      disabled={!config.research_experiment_enabled}
                      value={config.research_allowed_sides?.[0] ?? "all"}
                      onChange={(event) => update(
                        "research_allowed_sides",
                        event.target.value === "all" ? [] : [event.target.value as "long" | "short"],
                      )}
                    >
                      <option className="bg-slate-950" value="all">Long and short</option>
                      <option className="bg-slate-950" value="long">Long only</option>
                      <option className="bg-slate-950" value="short">Short only</option>
                    </select>
                  </Field>
                  <Field label="Minimum strategy score">
                    <input
                      className={inputClass()}
                      type="number"
                      disabled={!config.research_experiment_enabled}
                      value={config.research_min_strategy_score ?? ""}
                      placeholder="Baseline threshold"
                      onChange={(event) => update("research_min_strategy_score", event.target.value === "" ? null : Number(event.target.value))}
                    />
                  </Field>
                  <Field label="Excluded regime reasons" hint="Comma-separated exact reason keys, e.g. default_sideways.">
                    <input
                      className={inputClass()}
                      disabled={!config.research_experiment_enabled}
                      value={(config.research_excluded_regime_reasons ?? []).join(", ")}
                      onChange={(event) => update(
                        "research_excluded_regime_reasons",
                        event.target.value.split(",").map((value) => value.trim().toLowerCase()).filter(Boolean),
                      )}
                    />
                  </Field>
                  <Field label="Secondary stop (SL2)" hint="Change this alone for the SL2 on/off experiment.">
                    <select
                      className={inputClass()}
                      value={config.sl2_enabled === false ? "disabled" : "enabled"}
                      onChange={(event) => update("sl2_enabled", event.target.value === "enabled")}
                    >
                      <option className="bg-slate-950" value="enabled">Enabled (baseline)</option>
                      <option className="bg-slate-950" value="disabled">Disabled</option>
                    </select>
                  </Field>
                </div>
              </div> : null}

              {validation.length ? (
                <div className="rounded-2xl border border-amber-300/20 bg-amber-400/10 p-3 text-sm text-amber-100">
                  <div className="mb-1 flex items-center gap-2 font-medium"><AlertTriangle size={15} />Fix before running</div>
                  <ul className="list-disc space-y-1 pl-5 text-amber-100/80">{validation.map((item) => <li key={item}>{item}</li>)}</ul>
                </div>
              ) : null}

              <button
                type="button"
                disabled={submitting || validation.length > 0}
                onClick={handleRun}
                className="flex w-full items-center justify-center gap-2 rounded-2xl border border-emerald-300/20 bg-emerald-500/15 px-4 py-3 text-sm font-semibold text-emerald-100 transition hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {submitting ? <Loader2 size={17} className="animate-spin" /> : <Play size={17} />}
                {submitting ? "Submitting..." : engineBusy ? "Queue backtest" : "Run backtest"}
              </button>
            </div>
          </Panel>

          <div className="space-y-5">
            <div className="grid gap-5 xl:grid-cols-2">
              <BacktestStrategyDetailPanel strategyName={config.strategy_name} detail={strategyDetail} selectedTimeframes={config.timeframes} dataMode={config.data_mode} datasetId={config.dataset_id} backendValidation={backendValidation} />
              <BacktestValidationPanel localIssues={validation} backendValidation={backendValidation} validating={validatingConfig} onValidate={handleValidateConfig} />
            </div>

            <Panel title="Progress" subtitle="Live status for the selected job." icon={<Zap size={18} className="text-yellow-200" />}>
              <div className="space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2 text-sm text-white/60">
                  <span>{engineBusy ? "Worker busy" : "Worker idle"} · {queuedCount} queued</span>
                  <button type="button" onClick={() => setPageTab("history")} className="rounded-xl border border-cyan-300/20 bg-cyan-500/10 px-3 py-1.5 text-xs text-cyan-100">View queue / history</button>
                </div>
                {jobsError ? <p className="text-xs text-amber-200">{jobsError}</p> : null}
                {progressError ? <p className="text-xs text-amber-200">{progressError}</p> : null}
                <div className="rounded-2xl border border-white/10 bg-black/20 p-4">
                  <div className="flex items-center justify-between gap-4">
                    <div>
                      <div className="text-sm text-white/45">Status</div>
                      <div className="mt-1 text-xl font-semibold text-white">
                        {jobMissing ? "Job unavailable" : jobStatus === "queued" ? `Queued · position ${queuePosition ?? "—"}` : activeJob?.current_status ?? selectedJobSummary?.current_status ?? jobStatus ?? "Idle"}
                      </div>
                      <div className="mt-1 text-xs text-white/35">
                        {selectedJobId ? `Job ${selectedJobId.slice(0, 8)} · ${(activeJob?.run_id ?? selectedJobSummary?.run_id) ? `Run #${activeJob?.run_id ?? selectedJobSummary?.run_id}` : "Run ID assigned when started"}` : "No job selected"}
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {selectedJobId && running ? (
                        <button
                          type="button"
                          onClick={handleCancelBacktest}
                          disabled={cancellingJob || activeJob?.cancel_requested || selectedJobSummary?.cancel_requested}
                          className="rounded-2xl border border-rose-300/20 bg-rose-500/10 px-3 py-2 text-sm font-medium text-rose-100 transition hover:bg-rose-500/15 disabled:cursor-not-allowed disabled:opacity-50"
                        >
                          {cancellingJob || activeJob?.cancel_requested || selectedJobSummary?.cancel_requested ? "Cancelling..." : "Cancel"}
                        </button>
                      ) : null}
                      {running && jobStatus === "running" ? <Loader2 className="animate-spin text-cyan-200" /> : jobStatus === "completed" ? <ShieldCheck className="text-emerald-200" /> : null}
                    </div>
                  </div>

                  {selectedJobId ? <div className="mt-2 space-y-1 text-xs text-white/45">
                    <div>{textValue(activeJob?.payload?.strategy_name ?? selectedJobSummary?.strategy_name)} · {textValue(activeJob?.payload?.v2_sleeve ?? selectedJobSummary?.v2_sleeve)} · {textValue(activeJob?.payload?.v21_trend_long_mode ?? selectedJobSummary?.v21_trend_long_mode)}</div>
                    <div className="text-xs text-white/50">{managementSummary(activeJob?.payload ?? selectedJobSummary)}</div>
                    <div>{textValue(activeJob?.payload?.start_time ?? selectedJobSummary?.start_time)} → {textValue(activeJob?.payload?.end_time ?? selectedJobSummary?.end_time)}</div>
                    {activeJob?.error ? <div className="text-rose-200">{activeJob.error}</div> : null}
                  </div> : null}
                  {jobStatus === "completed" && currentRunId ? <button type="button" onClick={() => setPageTab("results")} className="mt-3 rounded-xl border border-cyan-300/20 bg-cyan-500/10 px-3 py-1.5 text-sm text-cyan-100">View results</button> : null}
                  <div className="mt-4 h-2 overflow-hidden rounded-full bg-white/10">
                    <div className={`h-full rounded-full transition-all duration-500 ${running ? "bg-cyan-300" : result ? "bg-emerald-300" : "bg-white/30"}`} style={{ width: `${progressPct}%` }} />
                  </div>

                  <div className="mt-2 flex justify-between text-xs text-white/40">
                    <span>{progressPct.toFixed(1)}%</span>
                    <span>elapsed {Math.round(elapsedSeconds)}s{etaSeconds !== null && etaSeconds !== undefined ? ` · ETA ${Math.round(etaSeconds)}s` : ""}</span>
                  </div>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                  <MetricTile label="Cycles" value={String(activeJob?.cycles_processed ?? result?.diagnostics?.cycle_count ?? "—")} />
                  <MetricTile
                    label={running ? "Approved entries" : "Exit legs"}
                    value={String(running ? (activeJob?.trades_generated ?? "—") : (result?.summary?.total_trades ?? "—"))}
                  />
                  <MetricTile label="Candles" value={String(activeJob?.candles_processed ?? "—")} />
                  <MetricTile label="Simulated date" value={textValue(activeJob?.current_simulated_date ?? result?.preflight?.end_time ?? result?.diagnostics?.preflight?.end_time)} />
                </div>

                <div className="rounded-2xl border border-white/10 bg-black/20 p-4">
                  <div className="mb-2 text-xs uppercase tracking-[0.18em] text-white/35">Logs</div>
                  <div className="max-h-44 space-y-2 overflow-auto pr-1 text-xs">
                    {progressLogs.length ? progressLogs.slice().reverse().map((log, index) => (
                      <div key={`${log.timestamp ?? "log"}-${index}`} className="rounded-xl border border-white/8 bg-white/5 p-2 text-white/55">
                        <span className="text-white/35">{log.timestamp ?? "—"}</span>
                        <span className="mx-2 text-white/25">·</span>
                        <span className="text-white/70">{log.event_type ?? log.level ?? "LOG"}</span>
                        <span className="mx-2 text-white/25">·</span>
                        <span>{log.message ?? "—"}</span>
                      </div>
                    )) : <div className="text-white/35">No logs yet.</div>}
                  </div>
                </div>

                <div className="rounded-2xl border border-white/10 bg-black/20 p-4 text-sm text-white/50">
                  Submitted: {textValue(activeJob?.created_at ?? selectedJobSummary?.created_at)} · Started: {textValue(activeJob?.started_at ?? selectedJobSummary?.started_at)}
                </div>
              </div>
            </Panel>
          </div>
        </div>
      ) : null}

      {pageTab === "results" ? (
        <div className="space-y-5">
          <Panel title="Results" subtitle="Summary for the selected run." icon={<BarChart3 size={18} className="text-emerald-200" />}>
            {summary ? (
              <div className="grid gap-3 md:grid-cols-3 xl:grid-cols-6">
                <MetricTile label="Final equity" value={money(summary.final_equity)} />
                <MetricTile label="Return" value={pct(summary.return_pct)} tone={returnTone} />
                <MetricTile label="Gross PnL" value={money(summary.gross_pnl)} tone={(summary.gross_pnl ?? 0) >= 0 ? "good" : "bad"} />
                <MetricTile label="Net PnL" value={money(summary.net_pnl)} tone={(summary.net_pnl ?? 0) >= 0 ? "good" : "bad"} />
                <MetricTile label="Max DD" value={pct(summary.max_drawdown_pct)} tone="bad" />
                <MetricTile label="Exit legs" value={String(summary.total_trades ?? "—")} />
                <MetricTile label="Win rate" value={summary.win_rate === null || summary.win_rate === undefined ? "—" : pct(summary.win_rate * 100)} />
                <MetricTile label="Profit factor" value={numberFmt(summary.profit_factor)} />
              </div>
            ) : (
              <div className="rounded-2xl border border-white/10 bg-black/20 p-6 text-center text-sm text-white/45">
                Run or select a backtest to view results.
              </div>
            )}
          </Panel>

          <BacktestExpandedMetricsPanel runId={currentRunId} />
          <BacktestResearchAnalyticsPanel runId={currentRunId} />
          <BacktestRobustnessPanel runId={currentRunId} />
          <BacktestChartsPanel runId={currentRunId} />
          <BacktestRunInspector runId={currentRunId} />
        </div>
      ) : null}

      {pageTab === "history" ? (
        <div className="space-y-5">
          <Panel title="Run History" subtitle="Running and queued jobs, followed by saved runs." icon={<CalendarDays size={18} className="text-cyan-200" />}>
            <div className="mb-4 flex items-center justify-between gap-3">
              <span className="text-sm text-white/50">{engineBusy ? "Worker busy" : "Worker idle"} · {queuedCount} queued</span>
              <button type="button" onClick={() => { void loadBootstrap(); setJobsRefresh((n) => n + 1); }} className="inline-flex items-center gap-2 rounded-2xl border border-white/10 bg-white/8 px-3 py-2 text-sm text-white/70 transition hover:bg-white/12">
                <RefreshCcw size={15} />
                Refresh
              </button>
            </div>

            {jobsError ? <p className="mb-3 text-xs text-amber-200">{jobsError}</p> : null}
            <div className="overflow-x-auto rounded-2xl border border-white/10">
              <table className="min-w-full divide-y divide-white/10 text-sm">
                <thead className="bg-white/5 text-left text-xs uppercase tracking-[0.16em] text-white/35">
                  <tr>
                    <th className="px-4 py-3">Run</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Strategy</th>
                    <th className="px-4 py-3">Return</th>
                    <th className="px-4 py-3">Exit legs</th>
                    <th className="px-4 py-3">Open</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/8 text-white/65">
                  {historyJobs.map((job) => (
                    <tr key={job.job_id}>
                      <td className="px-4 py-3 text-white">{job.run_id ? `#${job.run_id}` : `Job ${job.job_id.slice(0, 8)}`}</td>
                      <td className="px-4 py-3">
                        <span className={job.status === "queued" ? "text-amber-200" : job.status === "running" ? "text-cyan-200" : ""}>
                          {job.status === "queued" ? `Queued #${job.queue_position ?? "—"}` : job.status === "running" ? `Running · ${(job.progress_pct ?? 0).toFixed(1)}%` : job.status}
                        </span>
                      </td>
                      <td className="px-4 py-3"><div>{textValue(job.strategy_name)}</div><div className="text-xs text-white/40">{job.v2_sleeve ?? ""} {job.v21_trend_long_mode ?? ""}</div>{job.strategy_name === V21_NAME && <div className="text-xs text-white/40">{managementSummary(job)}</div>}<div className="text-xs text-white/40">{job.start_time?.slice(0, 10)} → {job.end_time?.slice(0, 10)}</div></td>
                      <td className="px-4 py-3">—</td>
                      <td className="px-4 py-3">—</td>
                      <td className="px-4 py-3">
                        <button type="button" onClick={() => { selectJob(job.job_id); setPageTab("run"); }} className="rounded-xl border border-cyan-300/20 bg-cyan-500/10 px-3 py-1.5 text-xs text-cyan-100 transition hover:bg-cyan-500/15">
                          {job.status === "running" || job.status === "queued" ? "Progress" : "Details"}
                        </button>
                      </td>
                    </tr>
                  ))}
                  {visibleRuns.map((run, index) => {
                    const job = jobs.find((item) => item.run_id === Number(run.run_id));
                    const status = job?.status ?? run.status;
                    const incomplete = ["created", "running", "queued"].includes(status);
                    return (
                      <tr key={run.run_id ?? index}>
                        <td className="px-4 py-3 text-white">#{run.run_id ?? "—"}</td>
                        <td className="px-4 py-3">{textValue(status)}{incomplete && !job && !jobsError ? " (no live job)" : ""}</td>
                        <td className="px-4 py-3">{textValue(run.strategy_name)}</td>
                        <td className="px-4 py-3">{pct(typeof run.return_pct === "number" ? run.return_pct : undefined)}</td>
                        <td className="px-4 py-3">{textValue(run.total_trades)}</td>
                        <td className="px-4 py-3">
                          <button type="button" disabled={!run.run_id}
                            onClick={() => {
                              if (job && status !== "completed") { selectJob(job.job_id); setPageTab("run"); }
                              else selectSavedRun(Number(run.run_id));
                            }}
                            className="rounded-xl border border-cyan-300/20 bg-cyan-500/10 px-3 py-1.5 text-xs text-cyan-100 transition hover:bg-cyan-500/15 disabled:opacity-40">
                            {job && status !== "completed" ? "Progress" : incomplete ? "View saved" : "View"}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                  {!historyJobs.length && !visibleRuns.length ? (
                    <tr><td className="px-4 py-6 text-center text-white/40" colSpan={6}>No recent runs loaded.</td></tr>
                  ) : null}
                </tbody>
              </table>
            </div>
          </Panel>
        </div>
      ) : null}
    </div>
  );
}
