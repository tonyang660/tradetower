"""Market-only, weakly supervised Gaussian Markov filter. No trade outcomes."""
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import json
import math
import re

from strategies.tradetower_portfolio_v2 import core as C

NAME = "tradetower_portfolio_v21"
VERSION = "0.2.0"
SCHEMA = "phase19e2_structure_gaussian_markov_v1"
STATES = ("trend_up", "trend_down", "sideways", "compression", "reversal_up", "reversal_down", "chop")
FEATURES = ("ema_spread_atr4h", "ema_slope_atr4h", "er4h", "er24h", "impulse6h_atr1h",
            "er6h", "log_tr_ratio", "range_width_atr1h", "range_min_touches", "btc_spread_atr4h",
            "btc_return_corr")
FIT_START = "2021-01-01T00:00:00+00:00"
FIT_END = "2024-01-01T00:00:00+00:00"
VALIDATION_END = "2025-01-01T00:00:00+00:00"
TRAIN_SYMBOLS = ("BTCUSDT", "ETHUSDT", "LINKUSDT", "ADAUSDT", "BNBUSDT", "XMRUSDT", "DOGEUSDT", "DOTUSDT")
ROOT = Path("/data/historical/binance/.backtest-regime-models")
ENTER, STAY, PERSIST = .65, .45, 2
TEMPERATURE = 2.0  # fixed a priori; reduces double-counting of correlated features, not a P&L fit
CLIP = 5.
VAR_FLOOR = .20

def utc(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    if d.tzinfo is None:
        # Repository treats naive dashboard datetime-local as UTC.
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)

def source_contract():
    return sha256(Path(__file__).read_bytes() + Path(C.__file__).read_bytes()).hexdigest()

def structure_state(ctx):
    r, s = ctx["regime"], ctx["subregime"]
    if r == "trending": return "trend_up" if s == "up" else "trend_down"
    if r == "sideways": return "sideways"
    if r == "transition" and s == "compression": return "compression"
    if r == "transition" and s == "reversal":
        return "reversal_up" if ctx["reversal_direction"] == 1 else "reversal_down"
    return "chop"

def extract(prior, ctx, btc_ctx, btc_prior):
    """Inputs end before trigger bar; identical code at fit and inference."""
    a, b, m = ctx["atr1h"], ctx["atr4h"], btc_ctx["atr4h"]
    ratio = ctx["compression_ratio"]
    corr = C.correlation(prior, btc_prior)
    if min(a,b,m) <= 0 or ratio is None or ratio <= 0 or corr is None: return None
    c = [x.close for x in prior]
    x = ((ctx["ema20"]-ctx["ema50"])/b, ctx["slope"]/b, ctx["efficiency4h"],
         ctx["range_er"], (c[-1]-c[-7])/a, C.efficiency(c[-7:]),
         math.log(ratio), (ctx["range_high"]-ctx["range_low"])/a,
         min(ctx["lower_touches"],ctx["upper_touches"]),
         (btc_ctx["ema20"]-btc_ctx["ema50"])/m, corr)
    return x if all(math.isfinite(v) for v in x) else None

def normalized(v):
    s = sum(v)
    if s <= 0 or not math.isfinite(s): raise ValueError("invalid probability mass")
    return [a/s for a in v]

class GaussianFilter:
    def __init__(self, artifact):
        self.a = artifact
    def posterior(self, x, previous=None):
        a = self.a
        z = [max(-CLIP, min(CLIP, (v-m)/s)) for v,m,s in zip(x,a["center"],a["scale"])]
        p = a["initial"] if previous is None else [
            sum(previous[i]*a["transition"][i][j] for i in range(len(STATES))) for j in range(len(STATES))]
        logp = []
        for i in range(len(STATES)):
            ll = -.5*sum(math.log(v)+(q-u)**2/v for q,u,v in zip(z,a["means"][i],a["variances"][i]))
            logp.append(math.log(p[i]) + ll/TEMPERATURE)
        mx = max(logp)
        return normalized([math.exp(v-mx) for v in logp])

class Allocator:
    """One update per asset per completed hour; no historical smoothing or account inputs."""
    def __init__(self, model):
        self.model = model
        self.records = {}
    def reset(self, symbol):
        self.records.pop(symbol, None)
    def update(self, symbol, timestamp, features):
        old = self.records.get(symbol)
        if old and old["timestamp"] == timestamp: return old["diagnostics"]
        if old and timestamp < old["timestamp"]: raise ValueError("nonmonotonic regime clock")
        if old and timestamp-old["timestamp"] != C.H: old = None
        p = self.model.posterior(features, old["p"] if old else None)
        best = STATES[max(range(len(STATES)),key=p.__getitem__)]
        inc = old["active"] if old else None
        pending = old["pending"] if old else None
        n = old["n"] if old else 0
        prob = dict(zip(STATES,p))
        if inc is not None and prob[inc] < STAY: inc = None
        if best != inc and prob[best] >= ENTER:
            n = n+1 if pending == best else 1
            pending = best
            if n >= PERSIST: inc,pending,n = best,None,0
        else: pending,n = None,0
        # Pending higher-prob challenger is not allowed to route via the incumbent.
        active = inc if pending is None else None
        reason = "ACTIVE" if active else "PERSISTENCE_PENDING" if pending else "UNCERTAIN"
        d = dict(probabilities=prob, most_likely=best, active_state=active, incumbent=inc,
                 persistence_candidate=pending, persistence_count=n, allocator_reason=reason,
                 reset=old is None, feature_cutoff=(timestamp-C.H).isoformat())
        self.records[symbol]=dict(timestamp=timestamp,p=p,active=inc,pending=pending,n=n,diagnostics=d)
        return d

def route_context(state, ctx):
    """Probability chooses a single sleeve family. Original structural safeguards remain."""
    c = dict(ctx)
    a = c["atr1h"]
    if state is None or state == "chop" or a <= 0: return None
    if state in ("trend_up","trend_down"):
        direction = 1 if state == "trend_up" else -1
        if c["qualified"] != direction: return None
        c.update(regime="trending", subregime="up" if direction==1 else "down")
    elif state == "sideways":
        if not (c["qualified"]==0 and c["range_er"]<=.30 and 2*a<=c["range_high"]-c["range_low"]<=10*a
                and c["lower_touches"]>=2 and c["upper_touches"]>=2): return None
        c.update(regime="sideways",subregime="confirmed_range")
    elif state == "compression":
        if c["compression_ratio"] is None or c["compression_ratio"]>.75: return None
        c.update(regime="transition",subregime="compression",reversal_direction=0)
    elif state in ("reversal_up","reversal_down"):
        direction=1 if state=="reversal_up" else -1
        if c["reversal_direction"]!=direction: return None
        c.update(regime="transition",subregime="reversal")
    else: return None
    return c

def model_path(digest):
    if not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest):
        raise ValueError("V2.1 requires lowercase model SHA-256 (64 hex characters)")
    return ROOT / ("phase19e2-"+digest+".json")

def load_model(digest):
    path=model_path(digest)
    raw=path.read_bytes()
    if sha256(raw).hexdigest()!=digest: raise ValueError("V2.1 model hash mismatch")
    a=json.loads(raw)
    if (a.get("schema")!=SCHEMA or a.get("states")!=list(STATES) or a.get("features")!=list(FEATURES)
            or a.get("source_contract")!=source_contract()
            or a.get("fit_start")!=FIT_START or a.get("fit_end")!=FIT_END or a.get("validation_end")!=VALIDATION_END
            or a.get("dataset_id")!=1 or a.get("training_symbols")!=list(TRAIN_SYMBOLS)):
        raise ValueError("V2.1 model contract mismatch")
    def vector(v,n,positive=False):
        return (isinstance(v,list) and len(v)==n and all(type(x) in (float,int) and math.isfinite(x)
                and (not positive or x>0) for x in v))
    k=len(STATES); d=len(FEATURES)
    if not vector(a["center"],d) or not vector(a["scale"],d,True): raise ValueError("invalid model normalization")
    for key,n,positive in (("means",d,False),("variances",d,True),("transition",k,True)):
        if len(a[key])!=k or not all(vector(v,n,positive) for v in a[key]): raise ValueError("invalid model "+key)
    if not vector(a["initial"],k,True) or any(abs(sum(v)-1)>1e-8 for v in [a["initial"],*a["transition"]]):
        raise ValueError("invalid model state probability")
    return a

def errors(payload):
    if payload.get("strategy_name")!=NAME:return []
    try:
        load_model(payload.get("v2_model_sha256"))
        if int(payload.get("dataset_id") or 0)!=1: raise ValueError("V2.1 model fitted for dataset_id=1")
        if utc(payload.get("start_time")) < utc(VALIDATION_END): raise ValueError("V2.1 runs must start on or after 2025-01-01 UTC")
    except (OSError,ValueError,KeyError,TypeError) as exc: return [str(exc)]
    return []
