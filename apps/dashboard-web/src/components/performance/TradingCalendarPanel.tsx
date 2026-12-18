import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, RefreshCcw } from "lucide-react";
import ChartCard from "./ChartCard";
import { money } from "../../lib/performance";
import { fetchPerformanceCalendar } from "../../lib/dashboardV2";
import type { CalendarDay, PerformanceCalendarResponse } from "../../types/performanceCalendar";

const VERSION = "dp2_monthly_closed_position_calendar";
const BUTTON = "rounded-xl border border-white/10 bg-white/5 p-2 text-white/75 hover:bg-white/10 disabled:opacity-30";
const HEADERS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun", "Week PnL"];

function utcMonth(now = new Date()) {
  return now.toISOString().slice(0, 7);
}
function monthDate(month: string, day = 1) {
  const [year, m] = month.split("-").map(Number);
  return new Date(Date.UTC(year, m - 1, day));
}
function adjacentMonth(month: string, delta: number) {
  const d = monthDate(month);
  d.setUTCMonth(d.getUTCMonth() + delta);
  return utcMonth(d);
}
function monthLabel(month: string) {
  return monthDate(month).toLocaleDateString(undefined, { year: "numeric", month: "long", timeZone: "UTC" });
}
function isoDay(d: Date) { return d.toISOString().slice(0, 10); }

function monthRows(month: string) {
  const first = monthDate(month);
  const next = monthDate(adjacentMonth(month, 1));
  const weekStart = new Date(first);
  weekStart.setUTCDate(first.getUTCDate() - (first.getUTCDay() + 6) % 7);
  const rows: Date[][] = [];
  for (let d = new Date(weekStart); d < next; ) {
    const row: Date[] = [];
    for (let i = 0; i < 7; i++) {
      row.push(new Date(d));
      d.setUTCDate(d.getUTCDate() + 1);
    }
    rows.push(row);
  }
  return rows;
}

function pnlColor(value: number) {
  return value > 0 ? "text-emerald-300" : value < 0 ? "text-rose-300" : "text-white/70";
}
function cellStyle(day: CalendarDay | undefined, active: boolean) {
  if (!active) return "border-white/5 bg-white/[0.025] text-white/25";
  if (!day) return "border-white/8 bg-white/[0.035] text-white/40";
  return day.pnl > 0 ? "border-emerald-400/20 bg-emerald-500/10" :
    day.pnl < 0 ? "border-rose-400/20 bg-rose-500/10" : "border-white/8 bg-white/5";
}

export default function TradingCalendarPanel({ accountId, autoRefresh }: { accountId: number; autoRefresh: boolean }) {
  // Account changes remount the parent key; return to the current UTC month.
  const [month, setMonth] = useState(utcMonth);
  return <CalendarMonth key={`${accountId}:${month}`} accountId={accountId}
    month={month} setMonth={setMonth} autoRefresh={autoRefresh}/>;
}

function CalendarMonth({ accountId, month, setMonth, autoRefresh }: {
  accountId: number; month: string; setMonth: (m: string) => void; autoRefresh: boolean;
}) {
  const [data, setData] = useState<PerformanceCalendarResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);
  const retryRef = useRef<number | null>(null);
  const retried = useRef(false);

  const load = useCallback(async function run() {
    if (controllerRef.current || document.hidden) return;
    if (retryRef.current !== null) window.clearTimeout(retryRef.current);
    retryRef.current = null;
    const controller = new AbortController();
    controllerRef.current = controller;
    setRefreshing(true);
    const deadline = window.setTimeout(() => controller.abort(), 20000);
    try {
      const p = await fetchPerformanceCalendar(accountId, month, controller.signal);
      if (controllerRef.current !== controller || controller.signal.aborted) return;
      if (!p.ok || p.account_id !== accountId || p.month !== month || p.calendar_version !== VERSION ||
          p.timezone !== "UTC" || !Array.isArray(p.days) || !Array.isArray(p.weeks) || !p.summary ||
          p.days.some(d => !d.date.startsWith(month + "-"))) throw new Error("Calendar account or month could not be verified.");
      setData(p);
      setError(null);
      retried.current = false;
    } catch (err) {
      if (controllerRef.current !== controller) return;
      const message = controller.signal.aborted ? "Calendar request timed out." : err instanceof Error ? err.message : "Calendar unavailable.";
      const busy = message.includes("Request failed: 429");
      setError(busy ? "Calendar reader busy. Retrying once or refresh manually." : message);
      if (busy && !retried.current) {
        retried.current = true;
        retryRef.current = window.setTimeout(() => { retryRef.current = null; void run(); }, 3000);
      }
    } finally {
      window.clearTimeout(deadline);
      if (controllerRef.current === controller) {
        controllerRef.current = null;
        setRefreshing(false);
        setLoading(false);
      }
    }
  }, [accountId, month]);

  useEffect(() => {
    const initial = window.setTimeout(() => { void load(); }, 0);
    return () => {
      window.clearTimeout(initial);
      if (retryRef.current !== null) window.clearTimeout(retryRef.current);
      retryRef.current = null;
      controllerRef.current?.abort();
      controllerRef.current = null;
    };
  }, [load]);

  const needsFirst = data === null;
  useEffect(() => {
    const visible = () => { if (!document.hidden && (needsFirst || (autoRefresh && month === utcMonth()))) void load(); };
    document.addEventListener("visibilitychange", visible);
    const timer = autoRefresh ? window.setInterval(() => {
      if (month === utcMonth() && !document.hidden) { retried.current = false; void load(); }
    }, 60000) : undefined;
    return () => {
      document.removeEventListener("visibilitychange", visible);
      if (timer !== undefined) window.clearInterval(timer);
    };
  }, [load, autoRefresh, month, needsFirst]);

  const rows = useMemo(() => monthRows(month), [month]);
  const dayMap = useMemo(() => new Map((data?.days ?? []).map(d => [d.date, d])), [data]);
  const weekMap = useMemo(() => new Map((data?.weeks ?? []).map(w => [w.week_start, w])), [data]);
  const current = utcMonth();
  const today = isoDay(new Date());
  const summary = data?.summary;

  return <ChartCard title="Trading Calendar" subtitle="Net PnL from closed positions · UTC close date" right={`Account #${accountId}`}>
    <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
      <div className="flex items-center gap-2">
        <button type="button" aria-label="Previous month" className={BUTTON} disabled={month <= "1970-01"}
          onClick={() => setMonth(adjacentMonth(month, -1))}><ChevronLeft size={18}/></button>
        <div className="min-w-[145px] text-center font-semibold text-white" aria-live="polite">{monthLabel(month)}</div>
        <button type="button" aria-label="Next month" className={BUTTON} disabled={month >= current}
          onClick={() => setMonth(adjacentMonth(month, 1))}><ChevronRight size={18}/></button>
        {month !== current && <button type="button" className="rounded-xl border border-white/10 px-3 py-2 text-xs text-white/65"
          onClick={() => setMonth(current)}>This month</button>}
      </div>
      <button type="button" className={BUTTON} aria-label="Refresh calendar" disabled={refreshing}
        onClick={() => { retried.current = false; void load(); }}>
        <RefreshCcw size={16} className={refreshing ? "animate-spin" : ""}/>
      </button>
    </div>
    {loading && <div className="rounded-xl bg-white/5 p-4 text-sm text-white/60">Loading {monthLabel(month)}…</div>}
    {error && <div className="mb-3 rounded-xl border border-amber-400/20 bg-amber-500/10 p-3 text-sm text-amber-100">
      {data ? "Refresh failed; showing this month's last verified snapshot. " : ""}{error}
    </div>}
    {data && summary && <div className="grid gap-4 2xl:grid-cols-[minmax(0,1.6fr)_minmax(190px,0.65fr)]">
      <div className="overflow-x-auto pb-1">
        <div className="min-w-[700px]">
          <div className="mb-2 grid grid-cols-8 gap-2">
            {HEADERS.map(h => <div key={h} className="text-center text-[11px] font-medium uppercase tracking-wider text-white/45">{h}</div>)}
          </div>
          <div className="space-y-2">
            {rows.map(row => {
              const week = weekMap.get(isoDay(row[0]));
              return <div key={isoDay(row[0])} className="grid grid-cols-8 gap-2">
                {row.map(d => {
                  const key = isoDay(d);
                  const inMonth = key.startsWith(month + "-");
                  const day = dayMap.get(key);
                  const isToday = inMonth && key === today;
                  return <div key={key} className={`min-h-[86px] rounded-xl border p-2 ${cellStyle(day, inMonth)} ${isToday ? "ring-1 ring-violet-300/50" : ""}`}>
                    <div className="flex items-center justify-between text-xs font-medium">
                      <span>{d.getUTCDate()}</span>{isToday && <span className="text-[10px] text-violet-200">Today</span>}
                    </div>
                    {inMonth && day ? <div className="mt-3 space-y-1">
                      <div className={`break-words text-xs font-semibold tabular-nums ${pnlColor(day.pnl)}`}>{money(day.pnl)}</div>
                      <div className="text-[10px] text-white/45">{day.trades} {day.trades === 1 ? "closed trade" : "closed trades"}</div>
                    </div> : inMonth ? <div className="mt-3 text-xs text-white/30">—</div> : null}
                  </div>;
                })}
                <div className="min-h-[86px] rounded-xl border border-white/10 bg-white/[0.065] p-2">
                  <div className="text-[10px] uppercase text-white/45">Week total</div>
                  <div className={`mt-3 break-words text-sm font-semibold tabular-nums ${week ? pnlColor(week.pnl) : "text-white/30"}`}>
                    {week ? money(week.pnl) : "—"}
                  </div>
                  {week && <div className="mt-1 text-[10px] text-white/45">{week.trades} closed</div>}
                </div>
              </div>;
            })}
          </div>
        </div>
      </div>
      <div className="space-y-3">
        <div className="rounded-[22px] border border-white/8 bg-white/5 p-4">
          <div className="text-sm text-white/45">Monthly net PnL</div>
          <div className={`mt-1 text-xl font-semibold tabular-nums ${pnlColor(summary.pnl)}`}>{money(summary.pnl)}</div>
          <div className="mt-1 text-xs text-white/45">{summary.closed_trades} closed trades</div>
        </div>
        <div className="space-y-2 rounded-[22px] border border-white/8 bg-white/5 p-4 text-sm text-white/65">
          <div className="flex justify-between gap-2"><span>Winning days</span><span className="text-white">{summary.winning_days}</span></div>
          <div className="flex justify-between gap-2"><span>Losing days</span><span className="text-white">{summary.losing_days}</span></div>
          <div className="flex justify-between gap-2"><span>No closed trades</span><span className="text-white">{summary.no_closed_trade_days}</span></div>
          <div className="flex justify-between gap-2 border-t border-white/10 pt-3"><span>Best day</span><span className={summary.best_day === null ? "text-white/40" : pnlColor(summary.best_day)}>{summary.best_day === null ? "—" : money(summary.best_day)}</span></div>
          <div className="flex justify-between gap-2"><span>Worst day</span><span className={summary.worst_day === null ? "text-white/40" : pnlColor(summary.worst_day)}>{summary.worst_day === null ? "—" : money(summary.worst_day)}</span></div>
          <div className="border-t border-white/10 pt-3 text-xs text-white/45">
            No closed trades counts elapsed UTC dates without a closure, including today so far. Weeks total only days inside this month.
            {summary.zero_net_with_closures_days > 0 && ` ${summary.zero_net_with_closures_days} trading day(s) had exactly zero net PnL.`}
          </div>
        </div>
        <div className="text-xs text-white/45">
          All closed positions in this month, independent of the recent trade sample and equity chart range.
        </div>
      </div>
    </div>}
  </ChartCard>;
}
