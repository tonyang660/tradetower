import { useEffect, useMemo, useRef, useState } from "react";
import GlassCard from "../ui/GlassCard";
import SectionTitle from "../ui/SectionTitle";
import { fetchPositionLifecycleV2, fetchPositionLifecycleEventV2 } from "../../lib/dashboardV2";
import type {
  LifecyclePreview, PositionLifecycle, PositionLifecycleEvent, PositionLifecycleV2Summary, RawLifecycleEvent,
} from "../../types/positionsOrdersV2";

type Props = {
  accountId: number;
  lifecycles: PositionLifecycleV2Summary[];
  preview: LifecyclePreview | null;
  unavailable?: boolean;
};

const BUTTON = "rounded-xl border border-white/10 bg-white/8 px-3 py-2 text-xs text-white/80 hover:bg-white/12 disabled:opacity-40";
const PAGE_SIZE = 50;

function compactDetails(event: PositionLifecycleEvent) {
  return Object.entries(event.details ?? {})
    .filter(([, value]) => value !== null)
    .map(([key, value]) => `${key}: ${value}`).join(" · ");
}

function eventKey(event: PositionLifecycleEvent) {
  return `${event.position_id}:${event.source}:${event.event_id}`;
}

export default function PositionEventsPanel({ accountId, lifecycles, preview, unavailable }: Props) {
  const [positionId, setPositionId] = useState("");
  const [detail, setDetail] = useState<PositionLifecycle | null>(null);
  const [raw, setRaw] = useState<RawLifecycleEvent | null>(null);
  const [rawKey, setRawKey] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [rawLoading, setRawLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [rawError, setRawError] = useState<string | null>(null);
  const request = useRef<AbortController | null>(null);
  const rawRequest = useRef<AbortController | null>(null);

  useEffect(() => () => {
    request.current?.abort();
    request.current = null;
    rawRequest.current?.abort();
    rawRequest.current = null;
  }, [accountId]);

  const symbols = useMemo(() => new Map(lifecycles.map(p => [p.position_id, p.symbol])), [lifecycles]);
  const recentEvents = useMemo(() => lifecycles.flatMap(p => p.events ?? [])
    .sort((a, b) => (Date.parse(b.event_timestamp ?? "") || 0) - (Date.parse(a.event_timestamp ?? "") || 0))
    .slice(0, 80), [lifecycles]);
  const events = detail?.timeline ?? recentEvents;

  function resetRaw() {
    rawRequest.current?.abort();
    rawRequest.current = null;
    setRaw(null);
    setRawKey(null);
    setRawLoading(false);
    setRawError(null);
  }

  function resetDetail() {
    request.current?.abort();
    request.current = null;
    resetRaw();
    setDetail(null);
    setLoading(false);
    setError(null);
  }

  async function loadDetail(id: number, offset = 0) {
    if (request.current || !Number.isInteger(id) || id < 1 || id > 2147483647) return;
    resetRaw();
    if (detail?.position_id !== id) setDetail(null);
    const controller = new AbortController();
    request.current = controller;
    setLoading(true);
    setError(null);
    const timer = window.setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetchPositionLifecycleV2(accountId, id, PAGE_SIZE, offset, controller.signal);
      if (request.current !== controller || controller.signal.aborted) return;
      if (!response.ok || !response.lifecycle || response.account_id !== accountId ||
        response.lifecycle.account_id !== accountId || response.lifecycle.position_id !== id ||
        response.lifecycle.position.account_id !== accountId ||
        response.lifecycle.position.position_id !== id ||
        !Array.isArray(response.lifecycle.timeline) ||
        response.lifecycle.timeline.some(event => event.account_id !== accountId || event.position_id !== id) ||
        response.lifecycle.position_lifecycle_version !== "dp1b_account_bound_position_lifecycle") {
        throw new Error("Lifecycle response unavailable or does not match the selected position.");
      }
      setDetail(response.lifecycle);
    } catch (err) {
      if (request.current === controller) {
        setError(controller.signal.aborted ? "Lifecycle request timed out. Please retry." :
          err instanceof Error ? err.message : "Unable to load lifecycle.");
      }
    } finally {
      window.clearTimeout(timer);
      if (request.current === controller) {
        request.current = null;
        setLoading(false);
      }
    }
  }

  async function loadRaw(event: PositionLifecycleEvent) {
    if (rawRequest.current || request.current || event.account_id !== accountId) return;
    resetRaw();
    const controller = new AbortController();
    rawRequest.current = controller;
    setRawKey(eventKey(event));
    setRawLoading(true);
    const timer = window.setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetchPositionLifecycleEventV2(accountId, event.position_id, event.source, event.event_id, controller.signal);
      if (rawRequest.current !== controller || controller.signal.aborted) return;
      const result = response.event;
      if (!response.ok || !result || result.account_id !== accountId ||
        result.position_id !== event.position_id || result.source !== event.source || result.event_id !== event.event_id) {
        throw new Error("Event response does not match the requested position and event.");
      }
      setRaw(result);
    } catch (err) {
      if (rawRequest.current === controller) {
        setRawError(controller.signal.aborted ? "Event request timed out. Please retry." :
          err instanceof Error ? err.message : "Unable to load event.");
      }
    } finally {
      window.clearTimeout(timer);
      if (rawRequest.current === controller) {
        rawRequest.current = null;
        setRawLoading(false);
      }
    }
  }

  const validPositionId = /^\d+$/.test(positionId) && Number(positionId) > 0 && Number(positionId) <= 2147483647;

  return (
    <GlassCard className="h-full">
      <SectionTitle title="Position Events" subtitle={`Account #${accountId} · Recent ledger events and on-demand lifecycle`} />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <select aria-label="Recent position" value={lifecycles.some(p => String(p.position_id) === positionId) ? positionId : ""}
          onChange={e => { resetDetail(); setPositionId(e.target.value); }}
          className="min-w-0 max-w-full rounded-xl border border-white/10 bg-slate-900 p-2 text-xs text-white">
          <option value="">Select recent position</option>
          {lifecycles.map(p => <option key={p.position_id} value={p.position_id}>#{p.position_id} · {p.symbol} · {p.status}</option>)}
        </select>
        <input aria-label="Position ID" placeholder="Position ID" value={positionId}
          onChange={e => { resetDetail(); setPositionId(e.target.value); }}
          inputMode="numeric" className="w-28 rounded-xl border border-white/10 bg-white/5 p-2 text-xs text-white" />
        <button className={BUTTON} disabled={!validPositionId || loading} onClick={() => void loadDetail(Number(positionId))}>
          {loading ? "Loading..." : "Load lifecycle"}
        </button>
        {detail || loading || error ? <button className={BUTTON} onClick={resetDetail}>Recent preview</button> : null}
      </div>

      {error && <div className="mb-3 rounded-xl bg-amber-500/10 p-3 text-xs text-amber-100">{error}</div>}
      {detail ? (
        <div className="mb-3 space-y-2">
          <div className="text-sm text-white/80">#{detail.position_id} · {detail.position.symbol} · {detail.position.status}</div>
          <p className="text-xs text-white/50">{detail.attribution_notice}</p>
          <div className="flex flex-wrap items-center gap-2 text-xs text-white/60">
            <button className={BUTTON} disabled={loading || detail.pagination.offset === 0}
              onClick={() => void loadDetail(detail.position_id, Math.max(0, detail.pagination.offset - PAGE_SIZE))}>Previous</button>
            <span>{detail.pagination.returned} events · page {Math.floor(detail.pagination.offset / PAGE_SIZE) + 1}</span>
            <button className={BUTTON} disabled={loading || detail.pagination.next_offset === null}
              onClick={() => { if (detail.pagination.next_offset !== null) void loadDetail(detail.position_id, detail.pagination.next_offset); }}>Next</button>
          </div>
          {detail.pagination.ceiling_reached && <p className="text-xs text-amber-100">Audit page limit reached; older events remain in the database.</p>}
        </div>
      ) : (
        <p className="mb-3 text-xs text-white/50">
          {unavailable ? "Recent event preview unavailable. You can still request a known position ID." :
            `Latest ${preview?.event_count ?? recentEvents.length} ledger events across ${lifecycles.length} recent positions${preview?.has_more ? " (preview capped)" : ""}. Open a lifecycle to inspect management and execution events.`}
        </p>
      )}
      {events.length === 0 ? (
        <div className="rounded-2xl border border-white/10 bg-white/5 p-4 text-sm text-white/45">
          {loading ? "Loading position events..." : unavailable && !detail ? "Preview unavailable." : "No events on this page."}
        </div>
      ) : (
        <div className="max-h-[560px] space-y-2 overflow-y-auto pr-2">
          {events.map(event => {
            const key = eventKey(event);
            const details = compactDetails(event);
            const symbol = detail?.position.symbol ?? symbols.get(event.position_id) ?? "—";
            return (
              <div key={key} className="rounded-2xl border border-white/10 bg-white/6 p-3">
                <div className="flex flex-col gap-2 2xl:flex-row 2xl:items-start 2xl:justify-between">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-sm font-semibold text-white">{symbol}</span>
                      <span className="rounded-full border border-white/10 bg-white/8 px-2 py-0.5 text-[10px] text-white/60">Acct {event.account_id} · Pos {event.position_id}</span>
                      <span className="rounded-full border border-white/10 bg-white/8 px-2 py-0.5 text-[10px] text-white/45">{event.source}</span>
                      <span className="rounded-full border border-cyan-300/15 bg-cyan-400/10 px-2 py-0.5 text-[10px] text-cyan-100">{event.event_type}</span>
                    </div>
                    {details && <div className="mt-1.5 line-clamp-2 break-words text-xs leading-relaxed text-white/55">{details}</div>}
                  </div>
                  <div className="shrink-0 text-left text-xs 2xl:text-right">
                    {event.price !== null && <div className="text-white/85">Price {event.price.toFixed(6)}</div>}
                    <div className="text-white/40">{event.event_timestamp ? new Date(event.event_timestamp).toLocaleString() : "No timestamp"}</div>
                  </div>
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {!detail && <button className={BUTTON} disabled={loading} onClick={() => {
                    setPositionId(String(event.position_id)); void loadDetail(event.position_id);
                  }}>Open lifecycle</button>}
                  <button className={BUTTON} disabled={rawLoading || loading}
                    onClick={() => rawKey === key && raw ? resetRaw() : void loadRaw(event)}>
                    {rawKey === key && rawLoading ? "Loading details..." : rawKey === key && raw ? "Hide raw details" : "Raw details"}
                  </button>
                </div>
                {rawKey === key && rawError && <p className="mt-2 text-xs text-amber-100">{rawError}</p>}
                {rawKey === key && raw && (
                  <div className="mt-2">
                    {raw.truncated && <p className="mb-1 text-xs text-amber-100">Raw detail truncated to 16,384 characters; full record remains stored.</p>}
                    <pre className="max-h-60 overflow-auto whitespace-pre-wrap break-all rounded-xl bg-black/20 p-2 text-xs text-white/65">{raw.raw_text}</pre>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </GlassCard>
  );
}
