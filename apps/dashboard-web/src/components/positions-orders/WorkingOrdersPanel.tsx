import GlassCard from "../ui/GlassCard";
import SectionTitle from "../ui/SectionTitle";
import type { WorkingOrder } from "../../types/positionsOrders";

function statusTone(status: string) {
  if (status === "PENDING_ENTRY" || status === "RESTING" || status === "PARTIALLY_FILLED" || status === "CANCEL_PENDING") {
    return "bg-amber-500/12 text-amber-200";
  }
  if (status === "CANCELLED") {
    return "bg-white/10 text-white/65";
  }
  if (status === "REJECTED") {
    return "bg-rose-500/12 text-rose-200";
  }
  if (status === "FILLED") {
    return "bg-emerald-500/12 text-emerald-200";
  }
  return "bg-white/10 text-white/70";
}

function roleTone(role?: string) {
  if (role === "stop_loss") return "bg-rose-500/12 text-rose-200";
  if (role === "tp1" || role === "tp2" || role === "tp3") return "bg-emerald-500/12 text-emerald-200";
  if (role === "entry") return "bg-amber-500/12 text-amber-200";
  return "bg-white/10 text-white/70";
}

function numberText(value: number | null | undefined, digits = 8) {
  if (value == null || !Number.isFinite(value)) return "-";
  if (value !== 0 && Math.abs(value) < 10 ** -digits) return value.toExponential(3);
  return value.toLocaleString(undefined, {
    minimumFractionDigits: 0,
    maximumFractionDigits: digits,
  });
}

export default function WorkingOrdersPanel({
  orders,
}: {
  orders: WorkingOrder[];
}) {
  return (
    <GlassCard>
      <SectionTitle title="Working Orders" subtitle="Pending entries, targets, and stop protection" />

      {orders.length === 0 ? (
        <div className="mt-3 rounded-[24px] border border-white/8 bg-white/5 p-6 text-sm text-white/50">
          No working orders. Resting entries, linked stops, and targets will appear here.
        </div>
      ) : (
        <div className="mt-3 space-y-3">
          {orders.map((order) => (
            <div
              key={order.order_id}
              className="grid gap-3 rounded-[24px] border border-white/8 bg-white/5 px-4 py-5 text-xs text-white/60 transition hover:bg-white/7 xl:grid-cols-[0.9fr_0.72fr_0.72fr_0.9fr_0.95fr_0.95fr_1fr_0.9fr_1fr]"
            >
              <div>
                <div className="font-semibold text-white text-sm">{order.symbol}</div>
                <div className="mt-1 text-[10px] text-white/40">Order #{order.order_id} · Account #{order.account_id ?? "—"}</div>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  <span
                    className={`inline-flex rounded-full px-2 py-0.5 text-[10px] uppercase tracking-wide ${
                      order.side === "long"
                        ? "bg-emerald-500/12 text-emerald-200"
                        : "bg-rose-500/12 text-rose-200"
                    }`}
                  >
                    {order.side}
                  </span>

                  {order.role ? (
                    <span className={`inline-flex rounded-full px-2 py-0.5 text-[10px] uppercase tracking-wide ${roleTone(order.role)}`}>
                      {order.role}
                    </span>
                  ) : null}
                </div>
              </div>

              <div>
                <div className="text-white/40">Type</div>
                <div className="mt-0.5 font-medium text-white">{order.order_type}</div>
              </div>

              <div>
                <div className="text-white/40">Price</div>
                <div className="mt-0.5 font-medium text-white">{numberText(order.entry_price)}</div>
              </div>

              <div>
                <div className="text-white/40">Requested</div>
                <div className="mt-0.5 font-medium text-white">{numberText(order.requested_size)}</div>
                <div className="mt-1 text-[10px] text-white/55">Filled {numberText(order.filled_size)}</div>
                <div className="text-[10px] text-white/55">Remaining {numberText(order.remaining_size)}</div>
              </div>

              <div>
                <div className="text-white/40">Protection</div>
                <div className="mt-0.5 flex flex-wrap gap-1">
                  {order.stop_loss != null ? (
                    <span className="whitespace-nowrap rounded-full border border-rose-400/15 bg-rose-500/10 px-1.5 py-0.5 text-[10px] text-rose-200">
                      SL {numberText(order.stop_loss, 8)}
                    </span>
                  ) : null}

                  {order.tp1 != null ? (
                    <span className="whitespace-nowrap rounded-full border border-emerald-400/15 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-200">
                      TP1 {numberText(order.tp1, 8)}
                    </span>
                  ) : null}

                  {order.tp2 != null ? (
                    <span className="whitespace-nowrap rounded-full border border-emerald-400/15 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-200">
                      TP2 {numberText(order.tp2, 8)}
                    </span>
                  ) : null}

                  {order.tp3 != null ? (
                    <span className="whitespace-nowrap rounded-full border border-emerald-400/15 bg-emerald-500/10 px-1.5 py-0.5 text-[10px] text-emerald-200">
                      TP3 {numberText(order.tp3, 8)}
                    </span>
                  ) : null}
                </div>
              </div>

              <div>
                <div className="text-white/40">Linked Position</div>
                <div className="mt-0.5 truncate font-medium text-white">{order.linked_position_id ?? "-"}</div>
              </div>

              <div>
                <div className="text-white/40">Status</div>
                <div className={`mt-0.5 inline-flex rounded-full px-2 py-0.5 text-[10px] font-medium tracking-wide ${statusTone(order.status)}`}>
                  {order.status}
                </div>
              </div>

              <div>
                <div className="text-white/40">Submitted</div>
                <div className="mt-0.5 leading-tight text-white/80">
                  {order.submitted_at ? new Date(order.submitted_at).toLocaleString() : "-"}
                </div>
              </div>

              <div>
                <div className="text-white/40">Updated</div>
                <div className="mt-0.5 leading-tight text-white/80">
                  {order.updated_at ? new Date(order.updated_at).toLocaleString() : "-"}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </GlassCard>
  );
}
