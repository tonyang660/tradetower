"""Train once in a read-only DB session; only writes a small content-addressed model/report."""
from collections import Counter
from datetime import timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import struct
import sys
import tempfile
import time
import numpy as np
from strategies.tradetower_portfolio_v21 import model as M
from strategies.tradetower_portfolio_v2 import core as C

# Data-quality policy, fixed before fitting; never change source candles or
# bridge invalid observations. A native 4h bar participates in 72-bar context.
QUALITY_POLICY = {
    "version": "phase19e2_hf1_cross_clock_quarantine",
    "relative_close_tolerance": 1e-9,
    "absolute_close_tolerance": 0.0,
    "four_hour_context_bars": 72,
    "minimum_usable_fraction_per_symbol_per_split": 0.90,
    "missing_or_malformed_candles": "reject",
    "cross_clock_mismatch": "exclude all observations using affected native 4h context",
    "btc_mismatch": "exclude affected observations for every training symbol",
}

def load(symbol,frame,step):
    from datasets.local_dataset import load_candles
    a,b=M.utc(M.FIT_START),M.utc(M.VALIDATION_END)
    rows=load_candles(dataset_id=1,symbol=symbol,timeframe=frame,start_time=a,end_time=b-step)
    expected=int((b-a)/step)
    if len(rows)!=expected: raise ValueError(f"{symbol} {frame}: expected {expected}, got {len(rows)}")
    bars=[]; h=sha256()
    for i,row in enumerate(rows):
        t=a+i*step
        o,hi,lo,c=map(float,(row.open,row.high,row.low,row.close))
        if row.timestamp!=t or not all(math.isfinite(v) and v>0 for v in (o,hi,lo,c)) or hi<max(o,c,lo) or lo>min(o,c,hi):
            raise ValueError(f"{symbol} {frame} invalid/misaligned row {t}")
        bars.append(C.Bar(t,o,hi,lo,c)); h.update(struct.pack("!qdddd",int(t.timestamp()),o,hi,lo,c))
    return bars,h.hexdigest()

def verify_closes(hour,four,symbol):
    """Inventory mismatches without changing either native series."""
    if len(hour)!=4*len(four):
        raise ValueError(f"{symbol} cross-clock row count mismatch")
    issues=[]
    for i,b in enumerate(four):
        hb=hour[4*i+3]
        if hb.opened+C.H!=b.opened+C.FOUR:
            raise ValueError(f"{symbol} cross-clock timestamp mismatch {b.opened}")
        if not math.isclose(hb.close,b.close,rel_tol=QUALITY_POLICY["relative_close_tolerance"],
                            abs_tol=QUALITY_POLICY["absolute_close_tolerance"]):
            issues.append(dict(four_hour_index=i,four_hour_open=b.opened.isoformat(),
                               shared_close=(b.opened+C.FOUR).isoformat(),
                               hourly_close=hb.close,four_hour_close=b.close,
                               relative_delta=abs(hb.close-b.close)/max(abs(hb.close),abs(b.close))))
    print(f"[phase19e2-quality] {symbol}: {len(issues)}/{len(four)} shared closes mismatch",
          file=sys.stderr,flush=True)
    for issue in issues[:10]:
        print("[phase19e2-quality] "+json.dumps(issue,separators=(",",":")),file=sys.stderr,flush=True)
    return issues

def bad_prefix(size,issues):
    """Prefix count makes each causal 72×4h window check constant-time."""
    bad={v["four_hour_index"] for v in issues}
    if any(i<0 or i>=size for i in bad): raise ValueError("invalid quarantine index")
    p=[0]
    for i in range(size):p.append(p[-1]+int(i in bad))
    return p

def rows_for(hour,four,btc_hour,btc_four,local_bad,btc_bad,coverage):
    # At decision t, classifier sees only bars closed <= t-1h.
    first=M.utc(M.FIT_START)
    local_context={}; btc_context={}
    w=QUALITY_POLICY["four_hour_context_bars"]
    fit_end=M.utc(M.FIT_END); validation_end=M.utc(M.VALIDATION_END)
    for i in range(289,len(hour)+1):
        # i = prior cutoff index: prior closes at first+i*h; trigger close is one hour later
        t=first+(i+1)*C.H
        if t>=validation_end: break
        stats=coverage["fit" if t<fit_end else "validation"]
        stats["expected"]+=1
        j=i//4
        # Only completed 4h bars in [j-w, j) contribute. No future mismatch
        # may exclude an earlier observation. Both local and BTC context matter.
        local_invalid=local_bad[j]!=local_bad[j-w]
        btc_invalid=btc_bad[j]!=btc_bad[j-w]
        if local_invalid or btc_invalid:
            stats["quarantined"]+=1
            stats["local_context_invalid"]+=int(local_invalid)
            stats["btc_context_invalid"]+=int(btc_invalid)
            stats["both_contexts_invalid"]+=int(local_invalid and btc_invalid)
            continue
        if j not in local_context:
            local_context={j:C.trend_context(four[j-w:j])}
            btc_context={j:C.trend_context(btc_four[j-w:j])}
        prior=hour[i-72:i]
        ctx=C.classify(prior,local_context[j])
        x=M.extract(prior,ctx,btc_context[j],btc_hour[i-72:i])
        if x is None:
            stats["features_unavailable"]+=1
            continue
        stats["usable"]+=1
        yield t,x,M.STATES.index(M.structure_state(ctx)),ctx

def coverage_stats():
    return {split:dict(expected=0,usable=0,quarantined=0,local_context_invalid=0,
                       btc_context_invalid=0,both_contexts_invalid=0,features_unavailable=0)
            for split in ("fit","validation")}

def finish_coverage(coverage):
    failed=[]
    for split,stats in coverage.items():
        if stats["expected"]!=stats["usable"]+stats["quarantined"]+stats["features_unavailable"]:
            raise ValueError("coverage accounting mismatch")
        stats["usable_fraction"]=stats["usable"]/stats["expected"] if stats["expected"] else 0.
        if stats["usable_fraction"]<QUALITY_POLICY["minimum_usable_fraction_per_symbol_per_split"]:
            failed.append(split)
    return failed

def fit(sequences):
    # Each series is kept separately; no cross-symbol or skipped-hour transitions.
    data=np.asarray([x for seq in sequences for _,x,_ in seq],dtype=np.float64)
    labels=np.asarray([y for seq in sequences for _,_,y in seq],dtype=int)
    k=len(M.STATES)
    counts=np.bincount(labels,minlength=k)
    if min(counts)<100: raise ValueError(f"insufficient market structure samples: {dict(zip(M.STATES,counts.tolist()))}")
    center=data.mean(axis=0); scale=np.maximum(data.std(axis=0),1e-6)
    z=np.clip((data-center)/scale,-M.CLIP,M.CLIP)
    means=[];variances=[]
    for i in range(k):
        group=z[labels==i]
        means.append(group.mean(axis=0).tolist())
        variances.append(np.maximum(group.var(axis=0),M.VAR_FLOOR).tolist())
    trans=np.ones((k,k),dtype=float)  # symmetric Laplace smoothing
    for seq in sequences:
        for (t0,_,y0),(t1,_,y1) in zip(seq,seq[1:]):
            if t1-t0==C.H:trans[y0,y1]+=1
    trans/=trans.sum(axis=1,keepdims=True)
    return dict(center=center.tolist(),scale=scale.tolist(),means=means,variances=variances,
                initial=M.normalized((counts+1).tolist()),transition=trans.tolist(),
                fit_counts=dict(zip(M.STATES,counts.tolist())))

def evaluate(artifact,sequences):
    allocator=M.Allocator(M.GaussianFilter(artifact)); k=len(M.STATES)
    confusion=np.zeros((k,k),dtype=int); active=Counter(); proxy=Counter(); routed=Counter(); decisions=Counter()
    n=0; brier=0.; loss=0.; instant_switches=0; active_switches=0; pair_count=0
    # All metrics against the frozen structural proxy only, no future returns or trading results.
    for sym,seq in sequences.items():
        last_t=last_best=last_active=None
        for t,x,y,ctx in seq:
            d=allocator.update(sym,t,x); p=d["probabilities"]
            best=d["most_likely"]; state=d["active_state"]
            yhat=M.STATES.index(best); confusion[y,yhat]+=1
            n+=1; brier+=sum((p[s]-(i==y))**2 for i,s in enumerate(M.STATES))
            loss-=math.log(max(p[M.STATES[y]],1e-300))
            proxy[M.STATES[y]]+=1; active[state or "cash_uncertain"]+=1; decisions[d["allocator_reason"]]+=1
            routed[state if M.route_context(state,ctx) is not None else "cash_or_structure_conflict"]+=1
            if last_t is not None and t-last_t==C.H:
                pair_count+=1; instant_switches+=int(best!=last_best); active_switches+=int(state!=last_active)
            last_t,last_best,last_active=t,best,state
    if not n:raise ValueError("no validation rows")
    return dict(rows=n,proxy_counts=dict(proxy),posterior_confusion_matrix=confusion.tolist(),proxy_argmax_agreement=float(np.trace(confusion)/n),
                multiclass_brier=brier/n,proxy_log_loss=loss/n,active_counts=dict(active),route_eligible_structure_counts=dict(routed),
                allocator_reasons=dict(decisions),adjacent_pairs=pair_count,argmax_state_changes=instant_switches,
                active_state_changes_including_cash=active_switches)

def atomic_new(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".phase19e2-")
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(raw);f.flush();os.fsync(f.fileno())
        try:os.link(tmp,path)
        except FileExistsError:
            if path.read_bytes()!=raw:raise ValueError(f"existing file differs {path}")
    finally:os.unlink(tmp)

def main():
    from db import get_conn
    with get_conn() as conn,conn.cursor() as cur:
        cur.execute("SHOW transaction_read_only")
        if cur.fetchone()[0]!="on":raise ValueError("set PGOPTIONS=-c default_transaction_read_only=on")
    start=time.monotonic();fit_seq=[];valid={};inventory={};coverage_failures=[]
    btc_h,h=load("BTCUSDT","1h",C.H); btc_4,q=load("BTCUSDT","4h",C.FOUR)
    btc_issues=verify_closes(btc_h,btc_4,"BTCUSDT")
    btc_bad=bad_prefix(len(btc_4),btc_issues)
    for sym in M.TRAIN_SYMBOLS:
        print(f"Extracting {sym} (2021–2024 native completed bars)",file=sys.stderr,flush=True)
        if sym=="BTCUSDT": hour,four,hh,qq=btc_h,btc_4,h,q
        else:hour,hh=load(sym,"1h",C.H);four,qq=load(sym,"4h",C.FOUR)
        issues=btc_issues if sym=="BTCUSDT" else verify_closes(hour,four,sym)
        local_bad=bad_prefix(len(four),issues)
        coverage=coverage_stats()
        seq=[];va=[]
        for t,x,y,ctx in rows_for(hour,four,btc_h,btc_4,local_bad,btc_bad,coverage):
            if t<M.utc(M.FIT_END):seq.append((t,x,y))
            else:va.append((t,x,y,ctx))
        failed=finish_coverage(coverage)
        coverage_failures.extend(dict(symbol=sym,split=split,coverage=coverage[split]) for split in failed)
        print(f"[phase19e2-quality] {sym} coverage: "+json.dumps(coverage,separators=(",",":")),
              file=sys.stderr,flush=True)
        fit_seq.append(seq);valid[sym]=va
        inventory[sym]=dict(hourly_rows=len(hour),four_hour_rows=len(four),hourly_ohlc_sha256=hh,four_hour_ohlc_sha256=qq,
                            fit_rows=len(seq),validation_rows=len(va),
                            native_4h_close_mismatch_count=len(issues),native_4h_close_mismatches=issues,
                            coverage=coverage)
        del hour,four
    trainer_hash=sha256(Path(__file__).read_bytes()).hexdigest()
    if coverage_failures:
        # Deliver a complete audit on stdout even when fit is refused; no model written.
        print(json.dumps(dict(ok=False,error="insufficient_clean_market_structure_coverage",
                              quality_policy=QUALITY_POLICY,trainer_sha256=trainer_hash,
                              coverage_failures=coverage_failures,source_data=inventory),indent=2,allow_nan=False))
        raise SystemExit("STOP: usable observation coverage below 90% for at least one symbol/split; review JSON report")
    a=dict(schema=M.SCHEMA,states=list(M.STATES),features=list(M.FEATURES),source_contract=M.source_contract(),
           fit_start=M.FIT_START,fit_end=M.FIT_END,validation_end=M.VALIDATION_END,dataset_id=1,training_symbols=list(M.TRAIN_SYMBOLS),
           source_data=inventory,quality_policy=QUALITY_POLICY,trainer_sha256=trainer_hash,**fit(fit_seq))
    validation=evaluate(a,valid)
    raw=json.dumps(a,sort_keys=True,separators=(",",":"),allow_nan=False).encode()+b"\n"
    digest=sha256(raw).hexdigest();path=M.model_path(digest)
    atomic_new(path,raw);M.load_model(digest)
    report=dict(ok=True,model_sha256=digest,model_path=str(path),training_counts=a["fit_counts"],features=a["features"],
                source_data=inventory,quality_policy=QUALITY_POLICY,trainer_sha256=trainer_hash,validation_2024=validation,validation_kind="market-structure proxy agreement, not independent labels or P&L",
                fit_start=M.FIT_START,fit_end=M.FIT_END,validation_end=M.VALIDATION_END,
                gate=dict(enter=M.ENTER,stay=M.STAY,persistence=M.PERSIST,temperature=M.TEMPERATURE))
    report_path=path.with_suffix(".report.json")
    atomic_new(report_path,json.dumps(report,sort_keys=True,indent=2,allow_nan=False).encode()+b"\n")
    print(json.dumps(report,indent=2)); print(f"Elapsed seconds: {time.monotonic()-start:.1f}",file=sys.stderr)

if __name__=="__main__":main()
