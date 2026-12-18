import type {
  ExecutedOrder, OpenPosition, OpenPositionsResponse, RecentClosedPosition, WorkingOrder,
} from "./positionsOrders";

export type PositionsOrdersV2Error = {
  source?: string;
  path?: string;
  status_code?: number | null;
  error?: unknown;
};

export type PositionsOrdersV2ServiceBlock = {
  ok: boolean;
  error: PositionsOrdersV2Error | null;
};

export type LifecycleEventSource = "position_events" | "execution_reports" | "evaluator_events";

export type PositionLifecycleEvent = {
  source: LifecycleEventSource;
  event_id: string;
  account_id: number;
  position_id: number;
  event_timestamp: string | null;
  event_type: string;
  price: number | null;
  details: Record<string, string | number | boolean | null>;
};

export type LifecyclePosition = {
  position_id: number;
  account_id: number;
  symbol: string;
  side: string;
  status: string;
  opened_at: string | null;
  closed_at: string | null;
  tp1_hit: boolean;
  tp2_hit: boolean;
  tp3_hit: boolean;
};

export type PositionLifecycleV2Summary = LifecyclePosition & {
  events: PositionLifecycleEvent[];
};

export type LifecyclePreview = {
  source: "position_events";
  event_limit: number;
  event_count: number;
  has_more: boolean;
};

export type PositionsOrdersV2Response = {
  ok: boolean;
  partial: boolean;
  positions_orders_v2_version: string;
  account_id: number;
  generated_at: string;
  open_positions: OpenPosition[];
  recent_closed_positions: RecentClosedPosition[];
  open_orders: WorkingOrder[];
  executed_orders: ExecutedOrder[];
  recent_position_lifecycles: PositionLifecycleV2Summary[];
  lifecycle_preview: LifecyclePreview | null;
  account_status?: OpenPositionsResponse["account_status"];
  pricing_errors?: OpenPositionsResponse["pricing_errors"];
  counts: {
    open_positions: number;
    recent_closed_positions: number;
    open_orders: number;
    executed_orders: number;
    recent_position_lifecycles: number;
  };
  services: Record<string, PositionsOrdersV2ServiceBlock | undefined>;
  errors: PositionsOrdersV2Error[];
};

export type PositionLifecycle = {
  ok: boolean;
  position_lifecycle_version: string;
  account_id: number;
  position_id: number;
  position: LifecyclePosition;
  timeline: PositionLifecycleEvent[];
  pagination: {
    limit: number;
    offset: number;
    returned: number;
    has_more: boolean;
    next_offset: number | null;
    ceiling_reached: boolean;
  };
  attribution_notice: string;
};

export type PositionLifecycleV2Response = {
  ok: boolean;
  positions_orders_v2_version: string;
  account_id: number;
  position_id: number;
  generated_at: string;
  lifecycle?: PositionLifecycle;
  error?: PositionsOrdersV2Error;
};

export type RawLifecycleEvent = {
  ok: boolean;
  account_id: number;
  position_id: number;
  source: LifecycleEventSource;
  event_id: string;
  raw_text: string;
  truncated: boolean;
};

export type PositionLifecycleEventV2Response = {
  ok: boolean;
  account_id: number;
  position_id: number;
  event?: RawLifecycleEvent;
  error?: PositionsOrdersV2Error;
};
