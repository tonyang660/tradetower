import type { BootstrapOverview } from "../types/dashboard";
import type { LiveCycleMonitorBootstrap } from "../types/liveCycle";
import type {
  OpenPositionsResponse,
  RecentClosedPositionsResponse,
  OpenOrdersResponse,
  ExecutedOrdersResponse,
} from "../types/positionsOrders";
import type { PerformanceBootstrapResponse } from "../types/performance";
import type { SystemHealthBootstrapResponse } from "../types/systemHealth";
import type {
  ConfigurationBootstrapResponse,
  SymbolUniverseItem,
  ValidateSymbolResponse,
  SaveSymbolUniverseResponse,
  SetAutoLoopResponse,
} from "../types/configuration";
import type { StrategyAnalyticsBootstrapResponse } from "../types/strategyAnalytics";

const BASE_URL = import.meta.env.VITE_DASHBOARD_API_BASE_URL;

if (!BASE_URL) {
  throw new Error("VITE_DASHBOARD_API_BASE_URL is not defined");
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(`${BASE_URL}${path}`, { signal });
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

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(body),
  });

  const text = await response.text();
  const payload = text ? JSON.parse(text) : null;

  if (!response.ok) {
    throw new Error(
      `Request failed: ${response.status} - ${typeof payload === "object" ? JSON.stringify(payload) : text}`
    );
  }

  return payload as T;
}

export function fetchBootstrapOverview(accountId = 1) {
  return getJson<BootstrapOverview>(`/bootstrap/overview?account_id=${accountId}`);
}

export function fetchSystemHealth() {
  return getJson(`/system/health`);
}

export function fetchMarketBanner() {
  return getJson(`/market/banner`);
}

export function suspendTrading(accountId = 1) {
  return postJson(`/controls/trading/suspend`, { account_id: accountId });
}

export function resumeTrading(accountId = 1) {
  return postJson(`/controls/trading/resume`, { account_id: accountId });
}

export function enableSchedulerAutoLoop() {
  return postJson(`/controls/scheduler/enable`, {});
}

export function disableSchedulerAutoLoop() {
  return postJson(`/controls/scheduler/disable`, {});
}

export function fetchLiveCycleMonitor(accountId = 1, limit = 15) {
  return getJson<LiveCycleMonitorBootstrap>(
    `/bootstrap/live-cycle-monitor?account_id=${accountId}&limit=${limit}`
  );
}

export function fetchOpenPositions(accountId = 1, refresh = true) {
  return getJson<OpenPositionsResponse>(
    `/positions/open?account_id=${accountId}&refresh=${refresh ? "true" : "false"}`
  );
}

export function fetchRecentClosedPositions(accountId = 1, limit = 20) {
  return getJson<RecentClosedPositionsResponse>(
    `/positions/recent?account_id=${accountId}&limit=${limit}`
  );
}

export function fetchExecutedOrders(accountId = 1, limit = 50) {
  return getJson<ExecutedOrdersResponse>(
    `/orders/executed?account_id=${accountId}&limit=${limit}`
  );
}

export function fetchOpenOrders(accountId = 1) {
  return getJson<OpenOrdersResponse>(
    `/orders/open?account_id=${accountId}`
  );
}

export function fetchPerformanceBootstrap(accountId = 1) {
  return getJson<PerformanceBootstrapResponse>(
    `/bootstrap/performance?account_id=${accountId}`
  );
}

export async function fetchStrategyAnalyticsBootstrap(accountId = 1) {
  return getJson<StrategyAnalyticsBootstrapResponse>(
    `/bootstrap/strategy-analytics?account_id=${accountId}`
  );
}

export function fetchSystemHealthBootstrap(accountId = 1) {
  return getJson<SystemHealthBootstrapResponse>(
    `/bootstrap/system-health?account_id=${accountId}`
  );
}

export function fetchConfigurationBootstrap(signal?: AbortSignal) {
  return getJson<ConfigurationBootstrapResponse>("/bootstrap/configuration", signal);
}

export function validateConfigurationSymbol(symbol: string) {
  return postJson<ValidateSymbolResponse>("/configuration/validate-symbol", {
    symbol,
  });
}

export function saveConfigurationSymbolUniverse(symbols: SymbolUniverseItem[]) {
  return postJson<SaveSymbolUniverseResponse>("/configuration/symbol-universe", {
    symbols,
  });
}

export function setConfigurationAutoLoop(enabled: boolean) {
  return postJson<SetAutoLoopResponse>("/configuration/auto-loop", {
    enabled,
  });
}

export function fetchAccounts() {
  return getJson<{
    ok: boolean;
    accounts: import("./accountContext").TradeTowerAccount[];
    default_selected_account_id: number | null;
  }>("/accounts");
}
export function createAccount(payload: Record<string, unknown>) { return postJson("/accounts/create", payload); }
export function updateAccount(payload: Record<string, unknown>) { return postJson("/accounts/update", payload); }

export function fetchGuardianAccountPolicy(accountId: number) {
  return getJson<{
    ok: boolean;
    policy: any;
  }>(`/accounts/guardian-policy?account_id=${accountId}`);
}

export function updateGuardianAccountPolicy(accountId: number, payload: Record<string, unknown>) {
  return postJson("/accounts/guardian-policy/update", {
    ...payload,
    account_id: accountId,
  });
}

