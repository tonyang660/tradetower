import type { PerformanceCalendarResponse } from "../types/performanceCalendar";
import type { SystemHealthPageV2Response, ConfigurationPageV2Response } from "../types/systemConfigurationV2";
import type { StrategyAnalyticsPageV2Response } from "../types/strategyAnalyticsV2";
import type { PerformancePageV2Response, PerformanceRangeDays } from "../types/performanceV2";
import type { PositionsOrdersV2Response, PositionLifecycleV2Response, PositionLifecycleEventV2Response, LifecycleEventSource } from "../types/positionsOrdersV2";
import type { DashboardV2Overview } from "../types/dashboardV2";
import type { DashboardV2LiveResponse } from "../types/dashboardLiveV2";

const BASE_URL = import.meta.env.VITE_DASHBOARD_API_BASE_URL;

if (!BASE_URL) {
  throw new Error("VITE_DASHBOARD_API_BASE_URL is not defined");
}

async function getJson<T>(path: string, signal?: AbortSignal, cache?: RequestCache): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, { signal, cache });
  const text = await res.text();

  if (!res.ok) {
    throw new Error(`Request failed: ${res.status} - ${text.slice(0, 200)}`);
  }

  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error(`Expected JSON but received: ${text.slice(0, 120)}`);
  }
}

export function fetchDashboardV2Overview(accountId = 1) {
  return getJson<DashboardV2Overview>(`/dashboard/v2/overview?account_id=${accountId}`);
}

export function fetchDashboardV2Live(accountId = 1, limit = 50) {
  return getJson<DashboardV2LiveResponse>(`/dashboard/v2/live?account_id=${accountId}&limit=${limit}`);
}

export function fetchPositionsOrdersV2(accountId = 1, recentLimit = 20, executedLimit = 50, lifecycleLimit = 10, signal?: AbortSignal) {
  return getJson<PositionsOrdersV2Response>(
    `/dashboard/v2/positions-orders?account_id=${accountId}&recent_limit=${recentLimit}&executed_limit=${executedLimit}&lifecycle_limit=${lifecycleLimit}`, signal, "no-store"
  );
}

export function fetchPositionLifecycleV2(accountId = 1, positionId: number, limit = 50, offset = 0, signal?: AbortSignal) {
  return getJson<PositionLifecycleV2Response>(
    `/dashboard/v2/positions-orders/lifecycle?account_id=${accountId}&position_id=${positionId}&limit=${limit}&offset=${offset}`, signal, "no-store"
  );
}

export function fetchPositionLifecycleEventV2(accountId: number, positionId: number, source: LifecycleEventSource, eventId: string, signal?: AbortSignal) {
  return getJson<PositionLifecycleEventV2Response>(
    `/dashboard/v2/positions-orders/lifecycle/event?account_id=${accountId}&position_id=${positionId}&source=${encodeURIComponent(source)}&event_id=${encodeURIComponent(eventId)}`, signal, "no-store"
  );
}

export function fetchPerformancePageV2(accountId = 1, limit = 500, equityLimit = 600, rangeDays: PerformanceRangeDays = 30, signal?: AbortSignal) {
  return getJson<PerformancePageV2Response>(
    `/dashboard/v2/performance-page?account_id=${accountId}&limit=${limit}&equity_limit=${equityLimit}&range_days=${rangeDays}`, signal, "no-store"
  );
}

export function fetchStrategyAnalyticsPageV2(accountId = 1, limit = 500, cycleLimit = 100, signal?: AbortSignal) {
  return getJson<StrategyAnalyticsPageV2Response>(
    `/dashboard/v2/strategy-analytics-page?account_id=${accountId}&limit=${limit}&cycle_limit=${cycleLimit}`, signal, "no-store"
  );
}

export function fetchSystemHealthPageV2(accountId = 1) {
  return getJson<SystemHealthPageV2Response>(`/dashboard/v2/system-health-page?account_id=${accountId}`);
}

export function fetchConfigurationPageV2() {
  return getJson<ConfigurationPageV2Response>("/dashboard/v2/configuration-page");
}


export function fetchPerformanceCalendar(accountId: number, month: string, signal?: AbortSignal) {
  return getJson<PerformanceCalendarResponse>(
    `/dashboard/v2/performance-calendar?account_id=${accountId}&month=${encodeURIComponent(month)}`, signal, "no-store"
  );
}
