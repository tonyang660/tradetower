import { useSelectedAccount } from "../lib/accountContext";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { RefreshCcw } from "lucide-react";
import { buildPositionsOrdersViewModel } from "../lib/positionsOrders";
import { fetchPositionsOrdersV2 } from "../lib/dashboardV2";
import { fetchConfigurationBootstrap } from "../lib/api";
import type { ConfigurationBootstrapResponse } from "../types/configuration";
import type { PositionsOrdersV2Response } from "../types/positionsOrdersV2";

import GlassCard from "../components/ui/GlassCard";
import SectionTitle from "../components/ui/SectionTitle";
import PositionAnalyticsStrip from "../components/positions-orders/PositionAnalyticsStrip";
import ExposureRibbon from "../components/positions-orders/ExposureRibbon";
import OpenPositionsPanel from "../components/positions-orders/OpenPositionsPanel";
import WorkingOrdersPanel from "../components/positions-orders/WorkingOrdersPanel";
import RecentClosedPositionsPanel from "../components/positions-orders/RecentClosedPositionsPanel";
import OrderCycleStatusCard from "../components/positions-orders/OrderCycleStatusCard";
import ExecutedOrdersPanel from "../components/positions-orders/ExecutedOrdersPanel";
import PositionEventsPanel from "../components/positions-orders/PositionEventsPanel";

function UnavailablePanel({ label }: { label: string }) {
  return <GlassCard><div className="text-sm text-amber-100/80">{label} unavailable. Refresh to retry.</div></GlassCard>;
}

export default function PositionsOrdersPage() {
  const { selectedAccountId, selectedAccount } = useSelectedAccount();
  // Remount when the account changes, so a prior account is never rendered.
  return <PositionsOrdersAccountPage key={selectedAccountId} accountId={selectedAccountId}
    accountName={selectedAccount?.account_name} />;
}

function PositionsOrdersAccountPage({ accountId, accountName }: { accountId: number; accountName?: string }) {
  const accountLabel = `Account #${accountId}${accountName ? ` · ${accountName}` : ""}`;
  const [positionsOrdersV2, setPositionsOrdersV2] = useState<PositionsOrdersV2Response | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [configurationBootstrap, setConfigurationBootstrap] = useState<ConfigurationBootstrapResponse | null>(null);
  const [configurationError, setConfigurationError] = useState(false);
  const request = useRef<AbortController | null>(null);
  const configRequest = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setRefreshing(true);
    const timer = window.setTimeout(() => controller.abort(), 35000);
    try {
      const result = await fetchPositionsOrdersV2(accountId, 20, 50, 10, controller.signal);
      if (request.current !== controller || controller.signal.aborted) return;
      if (result.account_id !== accountId || result.positions_orders_v2_version !== "dp1b_account_history_verified_positions_orders") {
        throw new Error("Account mismatch or incompatible dashboard API version.");
      }
      const rowGroups = [result.open_positions, result.recent_closed_positions,
        result.open_orders, result.executed_orders, result.recent_position_lifecycles];
      if (rowGroups.some(rows => !Array.isArray(rows) ||
        rows.some(row => Number(row.account_id) !== accountId))) {
        throw new Error("Account verification failed. Mismatched or missing row ownership; response rejected.");
      }
      if (result.recent_position_lifecycles.some(position => !Array.isArray(position.events) ||
        position.events.some(event => event.account_id !== accountId || event.position_id !== position.position_id))) {
        throw new Error("Position event ownership mismatch; response rejected.");
      }
      setPositionsOrdersV2(result);
      setError(null);
      setLastUpdated(new Date());
    } catch (err) {
      if (request.current === controller) {
        setError(controller.signal.aborted ? "Positions & Orders request timed out." :
          err instanceof Error ? err.message : "Unknown error");
      }
    } finally {
      window.clearTimeout(timer);
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [accountId]);

  // Configuration is supplementary; it must never block the positions page.
  const loadConfiguration = useCallback(async () => {
    if (configRequest.current) return;
    const controller = new AbortController();
    configRequest.current = controller;
    const timer = window.setTimeout(() => controller.abort(), 15000);
    try {
      const result = await fetchConfigurationBootstrap(controller.signal);
      if (configRequest.current === controller && !controller.signal.aborted) {
        setConfigurationBootstrap(result);
        setConfigurationError(false);
      }
    } catch {
      if (configRequest.current === controller) setConfigurationError(true);
    } finally {
      window.clearTimeout(timer);
      if (configRequest.current === controller) configRequest.current = null;
    }
  }, []);

  useEffect(() => {
    const initial = window.setTimeout(() => {
      if (!document.hidden) {
        void load();
        void loadConfiguration();
      }
    }, 0);
    return () => {
      window.clearTimeout(initial);
      request.current?.abort();
      request.current = null;
      configRequest.current?.abort();
      configRequest.current = null;
    };
  }, [load, loadConfiguration]);

  const needsInitialSnapshot = positionsOrdersV2 === null;
  useEffect(() => {
    // Skip hidden-tab intervals; visibility change starts at most one new request.
    const onVisibility = () => {
      if (!document.hidden && (autoRefresh || needsInitialSnapshot)) {
        void load();
        void loadConfiguration();
      }
    };
    document.addEventListener("visibilitychange", onVisibility);
    const pageTimer = autoRefresh ? window.setInterval(() => {
      if (!document.hidden) void load();
    }, 30000) : undefined;
    const configTimer = autoRefresh ? window.setInterval(() => {
      if (!document.hidden) void loadConfiguration();
    }, 60000) : undefined;
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      if (pageTimer !== undefined) window.clearInterval(pageTimer);
      if (configTimer !== undefined) window.clearInterval(configTimer);
    };
  }, [autoRefresh, load, loadConfiguration, needsInitialSnapshot]);

  const model = useMemo(() => {
    if (!positionsOrdersV2) return null;
    return buildPositionsOrdersViewModel(
      positionsOrdersV2.open_positions, positionsOrdersV2.recent_closed_positions,
      positionsOrdersV2.executed_orders, positionsOrdersV2.open_orders,
    );
  }, [positionsOrdersV2]);

  if (loading) {
    return <div className="text-white/70">Loading positions & orders for {accountLabel}...</div>;
  }

  if (!model || !positionsOrdersV2) {
    return (
      <div className="rounded-3xl border border-red-400/20 bg-red-500/10 p-6 text-red-200">
        Failed to load positions & orders for {accountLabel}. {error}
        <button className="ml-3 rounded-xl border border-white/15 px-3 py-2" disabled={refreshing}
          onClick={() => void load()}>{refreshing ? "Retrying..." : "Retry"}</button>
      </div>
    );
  }

  const sourceOk = (name: string) => positionsOrdersV2.services[name]?.ok === true;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 xl:flex-row xl:items-stretch xl:justify-between">
        <GlassCard className="flex-1">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
            <div>
              <div className="text-[11px] uppercase tracking-[0.28em] text-white/40">Execution Surface</div>
              <div className="mt-2 text-3xl font-semibold tracking-tight text-white">
                Positions & Orders
              </div>
              <div className="mt-2 text-sm text-white/45">
                {accountLabel} · Portfolio, live exposure, execution state, and recent trade outcomes.
              </div>
            </div>

            <div className="rounded-2xl border border-white/10 bg-white/6 px-4 py-3 text-sm text-white/60">
              Last updated: {lastUpdated ? lastUpdated.toLocaleTimeString() : "Not yet"}
            </div>
          </div>
        </GlassCard>

        <GlassCard className="xl:w-[320px]">
          <SectionTitle title="Controls" subtitle="Refresh and page behavior" />
          <div className="flex flex-wrap gap-3">
            <button
              onClick={() => { void load(); void loadConfiguration(); }}
              disabled={refreshing}
              className="rounded-2xl border border-white/10 bg-white/8 px-4 py-2 text-sm text-white/80 transition hover:bg-white/12 hover:text-white disabled:opacity-50"
            >
              <span className="inline-flex items-center gap-2">
                <RefreshCcw size={16} />
                {refreshing ? "Refreshing..." : "Refresh Now"}
              </span>
            </button>

            <button
              onClick={() => setAutoRefresh((v) => !v)}
              className="rounded-2xl border border-white/10 bg-white/8 px-4 py-2 text-sm text-white/80 transition hover:bg-white/12 hover:text-white"
            >
              Auto-refresh: {autoRefresh ? "On" : "Off"}
            </button>
          </div>
        </GlassCard>
      </div>

      {error && <div className="rounded-3xl border border-amber-400/20 bg-amber-500/10 p-4 text-sm text-amber-100/80">
        Refresh failed. Showing the last received snapshot, not current live data. {error}
      </div>}
      {positionsOrdersV2.partial ? (
        <div className="rounded-3xl border border-amber-400/20 bg-amber-500/10 p-4 text-sm text-amber-100/80">
          Positions & Orders loaded with partial data. Unavailable sources: {positionsOrdersV2.errors.map(e => `${e.source ?? "unknown"}: ${typeof e.error === "string" ? e.error : "unavailable"}`).join("; ")}.
        </div>
      ) : null}

      {sourceOk("open_positions") ? <>
        <PositionAnalyticsStrip analytics={model.analytics} />
        <ExposureRibbon analytics={model.analytics} segments={model.exposureSegments} />
        {positionsOrdersV2.pricing_errors?.length ? <div className="text-xs text-amber-100">
          Some position prices could not be refreshed ({positionsOrdersV2.pricing_errors.length} pricing errors).
        </div> : null}
      </> : <UnavailablePanel label="Exposure and open-position analytics" />}

      {configurationError && <div className="text-xs text-amber-100">Order-cycle configuration {configurationBootstrap ? "may be stale" : "is unavailable"}.</div>}

      {configurationBootstrap ? (
        <OrderCycleStatusCard
          autoLoopEnabled={configurationBootstrap.settings.auto_loop_enabled}
          loopIntervalSeconds={configurationBootstrap.settings.loop_interval_seconds}
          pendingEntryLoopIntervalSeconds={
            configurationBootstrap.settings.pending_entry_loop_interval_seconds
          }
          pendingEntryMaxAttempts={
            configurationBootstrap.settings.pending_entry_max_attempts
          }
          pendingEntriesCount={configurationBootstrap.settings.pending_entries_count}
          pendingEntries={configurationBootstrap.settings.pending_entries}
          lastPendingEntryLoopAt={
            configurationBootstrap.settings.last_pending_entry_loop_at ?? null
          }
          lastPendingEntryLoopProcessed={
            configurationBootstrap.settings.last_pending_entry_loop_processed ?? 0
          }
          lastPendingEntryLoopFills={
            configurationBootstrap.settings.last_pending_entry_loop_fills ?? 0
          }
          lastPendingEntryLoopPending={
            configurationBootstrap.settings.last_pending_entry_loop_pending ?? 0
          }
          lastPendingEntryLoopCancelled={
            configurationBootstrap.settings.last_pending_entry_loop_cancelled ?? 0
          }
          lastPendingEntryLoopBlocked={
            configurationBootstrap.settings.last_pending_entry_loop_blocked ?? 0
          }
          lastPendingEntryLoopErrors={
            configurationBootstrap.settings.last_pending_entry_loop_errors ?? 0
          }
        />
      ) : null}

      {sourceOk("open_positions") ? <OpenPositionsPanel positions={model.openPositions} /> : <UnavailablePanel label="Open positions" />}

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(360px,1fr)]">
        <PositionEventsPanel accountId={accountId} lifecycles={positionsOrdersV2.recent_position_lifecycles}
          preview={positionsOrdersV2.lifecycle_preview} unavailable={!sourceOk("recent_position_lifecycles")} />
        {sourceOk("open_orders") ? <WorkingOrdersPanel orders={model.workingOrders} /> : <UnavailablePanel label="Working orders" />}
      </div>

      {sourceOk("executed_orders") ? <ExecutedOrdersPanel items={model.executedOrders} /> : <UnavailablePanel label="Executed orders" />}

      {sourceOk("recent_positions") ? <RecentClosedPositionsPanel positions={model.recentClosed} /> : <UnavailablePanel label="Recent closed positions" />}
    </div>
  );
}
