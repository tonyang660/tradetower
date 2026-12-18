import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchStrategyAnalyticsPageV2 } from "../lib/dashboardV2";
import { useSelectedAccount } from "../lib/accountContext";
import { buildStrategyAnalyticsViewModel, money } from "../lib/strategyAnalytics";
import type { StrategyAnalyticsPageV2Response } from "../types/strategyAnalyticsV2";

import StrategyAnalyticsSummaryStrip from "../components/strategy-analytics/StrategyAnalyticsSummaryStrip";
import ScoreBucketTable from "../components/strategy-analytics/ScoreBucketTable";
import SymbolEdgeTable from "../components/strategy-analytics/SymbolEdgeTable";
import HoldingTimePanel from "../components/strategy-analytics/HoldingTimePanel";
import ExitOutcomePanel from "../components/strategy-analytics/ExitOutcomePanel";
import FeePressurePanel from "../components/strategy-analytics/FeePressurePanel";

const BUTTON = "rounded-xl border border-white/10 bg-white/5 px-3 py-2 text-sm text-white transition hover:bg-white/10 disabled:opacity-50";

export default function StrategyAnalyticsPage() {
  const { selectedAccountId, selectedAccount } = useSelectedAccount();
  return <StrategyAnalyticsAccountPage key={selectedAccountId} accountId={selectedAccountId}
    accountName={selectedAccount?.account_name} />;
}

function Unavailable({ children }: { children: string }) {
  return <div className="rounded-2xl border border-amber-500/20 bg-amber-500/10 p-4 text-sm text-amber-100">{children}</div>;
}

function StrategyAnalyticsAccountPage({ accountId, accountName }: { accountId: number; accountName?: string }) {
  const [payload, setPayload] = useState<StrategyAnalyticsPageV2Response | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [error, setError] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setRefreshing(true);
    const timer = window.setTimeout(() => controller.abort(), 33000);
    try {
      const result = await fetchStrategyAnalyticsPageV2(accountId, 500, 100, controller.signal);
      if (request.current !== controller || controller.signal.aborted) return;
      if (result.account_id !== accountId || result.strategy_analytics_page_v2_version !== "dp1b_bounded_strategy_page") {
        throw new Error("Account mismatch or incompatible strategy API version.");
      }
      if (!result.sections || !Object.values(result.sections).some(Boolean)) {
        throw new Error("No Strategy Analytics sections are available.");
      }
      setPayload(result);
      setLastUpdated(new Date());
      setError(null);
    } catch (err) {
      if (request.current === controller) setError(controller.signal.aborted ?
        "Strategy Analytics request timed out." : err instanceof Error ? err.message : "Strategy Analytics unavailable.");
    } finally {
      window.clearTimeout(timer);
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
        setRefreshing(false);
      }
    }
  }, [accountId]);

  useEffect(() => {
    // Avoid a redundant network call during development StrictMode effect replay.
    const initial = window.setTimeout(() => void load(), 0);
    return () => {
      window.clearTimeout(initial);
      request.current?.abort();
      request.current = null;
    };
  }, [load]);

  const model = useMemo(() => payload ? buildStrategyAnalyticsViewModel(payload) : null, [payload]);
  const header = <div>
    <h1 className="text-2xl font-semibold text-white">Strategy Analytics</h1>
    <p className="mt-1 text-sm text-white/55">Edge attribution, selection quality, and trade behavior diagnostics.</p>
    <div className="mt-2 text-xs text-white/60">Account #{accountId}{accountName ? ` · ${accountName}` : ""}</div>
  </div>;

  if (loading || !payload || !model) return <div className="space-y-6">
    {header}
    <div className="rounded-2xl border border-white/10 bg-white/5 p-6 text-white/70">
      {loading ? `Loading Strategy Analytics for account #${accountId}...` :
        <>Failed to load Strategy Analytics. {error}
          <button className={`ml-3 ${BUTTON}`} disabled={refreshing} onClick={() => void load()}>
            {refreshing ? "Retrying..." : "Retry"}
          </button></>}
    </div>
  </div>;

  const decision = payload.v2.decision_summary;
  const attribution = payload.score_attribution;
  const positionAvailable = payload.sections.position_outcomes;
  return <div className="space-y-6">
    <header className="flex flex-wrap items-start justify-between gap-4">
      {header}
      <div className="flex items-center gap-3">
        {lastUpdated && <div className="text-xs text-white/55">Updated {lastUpdated.toLocaleString()}</div>}
        <button type="button" className={BUTTON} disabled={refreshing} onClick={() => void load()}>
          {refreshing ? "Refreshing..." : "Refresh"}
        </button>
      </div>
    </header>

    {error && <Unavailable>{`Refresh failed; showing the last verified snapshot for this account. ${error}`}</Unavailable>}
    {payload.partial && <Unavailable>{`Some analytics sections are unavailable: ${payload.errors.map(e =>
      `${e.source}: ${String(e.error)}`).join("; ") || "See section availability below."}`}</Unavailable>}

    {payload.sample && <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-white/65">
      Trade outcomes use up to {payload.sample.position_limit} recent positions; decision analytics use up to {payload.sample.decision_limit} recent decisions.
      {payload.sample.pnl_scope === "account_balances" ? " Top-line PnL and fees use account balances (lifetime); outcome tables use the position sample." :
        " Account balance unavailable: top-line PnL and fees represent the position sample only."}
    </div>}

    {payload.sections.decision_analytics && decision ? <div className="rounded-2xl border border-white/10 bg-white/5 p-4">
      <div className="text-sm font-semibold text-white">Decision sample</div>
      <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {[
          ["Decision rows", decision.rows], ["Trade candidates", decision.trade_candidates],
          ["Submitted", decision.paper_submitted], ["Filled", decision.filled],
        ].map(([label, value]) => <div key={label} className="rounded-xl bg-black/15 p-3">
          <div className="text-xs text-white/50">{label}</div><div className="mt-1 text-lg font-semibold text-white">{Number(value).toLocaleString()}</div>
        </div>)}
      </div>
    </div> : <Unavailable>Decision sample unavailable.</Unavailable>}

    {positionAvailable && model.summary ? <>
      <StrategyAnalyticsSummaryStrip summary={model.summary} />
      {payload.sections.score_attribution && attribution ? <>
        <div className="rounded-xl border border-white/10 bg-white/5 p-3 text-xs text-white/65">
          Historical score attribution: {attribution.positions_matched ?? 0} matched / {attribution.positions_requested} closed positions;
          {" "}{attribution.positions_unknown ?? 0} unknown. Latest eligible same-account, same-symbol decision at or before entry; not an exact entry-decision link.
        </div>
        <ScoreBucketTable items={model.scoreBuckets} />
      </> : <Unavailable>Score attribution unavailable; score buckets have not been estimated.</Unavailable>}
      <SymbolEdgeTable items={model.symbols} />
      <div className="grid gap-6 xl:grid-cols-2">
        <HoldingTimePanel section={model.holdingTimes} />
        <ExitOutcomePanel section={model.exitOutcomes} />
      </div>
      <FeePressurePanel section={model.feePressure} />
    </> : <>
      <Unavailable>Position outcome analytics unavailable. Closed-trade statistics are not reported as zero.</Unavailable>
      {payload.account_balance_pnl && <div className="rounded-xl border border-white/10 bg-white/5 p-4 text-sm text-white/70">
        Verified account-balance totals: gross PnL {money(payload.account_balance_pnl.gross_pnl)} · net PnL {money(payload.account_balance_pnl.net_pnl)} · fees {money(payload.account_balance_pnl.total_fees)}.
      </div>}
    </>}
    {!payload.sections.cycle_analytics && <Unavailable>Cycle score-component and risk-rejection analytics unavailable.</Unavailable>}
  </div>;
}
