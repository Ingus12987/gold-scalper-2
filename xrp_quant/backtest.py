import csv, math, statistics, datetime, os
from concurrent.futures import ProcessPoolExecutor
from collections import deque
from itertools import product
def load():
    with open("xrp_quant_history.csv") as f:
        rows=sorted((int(r["time"]),float(r["open"]),float(r["high"]),float(r["low"]),float(r["close"]),float(r["volume"])) for r in csv.DictReader(f))
    assert all(math.isfinite(r[5]) and r[5]>=0 and r[0]%60000==0 for r in rows)
    assert len({r[0] for r in rows})==len(rows)
    assert all(all(math.isfinite(x) for x in r[1:5]) for r in rows)
    assert all(0<r[3]<=min(r[1],r[4])<=max(r[1],r[4])<=r[2] for r in rows)
    return rows
def features(rows):
    out=[]
    streak=0
    closed={}
    previous={}
    periods=(1,5,15,30,60,240,1440)
    for i in range(len(rows)):
        t=rows[i][0]+60000
        for p in periods:
            if t%(p*60000)==0 and i>=2*p-1 and rows[i][0]-rows[i-2*p+1][0]==(2*p-1)*60000:
                previous.setdefault(i,{})[p]=(rows[i][4]/rows[i-p][4]-1)
    last={}
    for i in range(1,len(rows)):
        streak=streak+1 if rows[i][0]-rows[i-1][0]==60000 else 0
        if streak==0: last.clear()
        for p,v in previous.get(i,{}).items(): last[p]=v
        if streak<2880 or len(last)!=7: continue
        t,o,h,l,c,volume=rows[i]
        a=rows[i-15:i]
        hi=max(r[2] for r in a);lo=min(r[3] for r in a)
        vol=statistics.mean((r[2]-r[3])/r[4] for r in a)
        baseline=statistics.mean(r[5] for r in a)
        relative_volume=volume/baseline if baseline>0 else 0
        # A confirmed retest uses the original breakout range, not the breakout candle high/low.
        original=rows[i-16:i-1]
        if confirmed_retest(rows,i,1): hi=max(r[2] for r in original)
        if confirmed_retest(rows,i,-1): lo=min(r[3] for r in original)
        out.append((i,c/rows[i-240][4]-1,c/rows[i-60][4]-1,c/hi-1,c/lo-1,vol,relative_volume,tuple(last[p] for p in periods)))
    return out
def signal_for(kind,s,t,tr,m,h,l,v):
    br=h if s==1 else -l
    opp=-l if s==1 else h
    a=s*tr; b=s*m
    if kind == "trend": return a>t and b>0
    if kind == "breakout": return br>0 and a>t
    if kind == "reversal": return b < -t and a>0
    if kind == "momentum": return b>t
    if kind == "dual_momentum": return a>t and b>t
    if kind == "acceleration": return b>t and b>a/4
    if kind == "deceleration": return a>t and 0<b<a/4
    if kind == "countertrend": return a < -t and b>t
    if kind == "range_break": return br>t/4
    if kind == "quiet_break": return br>0 and v<t/4
    if kind == "volatile_break": return br>0 and v>t/2
    if kind == "trend_quiet": return a>t and b>0 and v<t/4
    if kind == "trend_volatile": return a>t and b>0 and v>t/2
    if kind == "pullback": return a>t and -t<b<0
    if kind == "deep_pullback": return a>2*t and b < -t
    if kind == "range_reclaim": return a>0 and b>0 and 0<opp<t/4
    if kind == "range_fade": return a<0 and b<0 and 0<opp<t/4
    if kind == "break_momentum": return br>0 and b>t
    if kind == "break_countertrend": return br>0 and a < -t
    if kind == "trend_extension": return a>2*t and b>t/2 and br>0
    raise ValueError(kind)

KINDS=("trend","breakout","reversal","momentum","dual_momentum","acceleration","deceleration","countertrend","range_break","quiet_break","volatile_break","trend_quiet","trend_volatile","pullback","deep_pullback","range_reclaim","range_fade","break_momentum","break_countertrend","trend_extension")

def confirmed_retest(rows,i,direction):
    if i<1 or rows[i][0]-rows[i-1][0]!=60000:
        return False
    prev=rows[i-1]
    # Confirm a prior breakout of a fixed range, then retest that same level.
    if i<17 or rows[i][0]-rows[i-16][0]!=16*60000:
        return False
    level=max(r[2] for r in rows[i-16:i-1]) if direction==1 else min(r[3] for r in rows[i-16:i-1])
    current=rows[i]
    if direction==1:
        return prev[4]>level and current[3]<=level and current[4]>level
    return prev[4]<level and current[2]>=level and current[4]<level

def run(rows,fs,start,end,kind,side,threshold,stop,take,volume_min,confirmation,retest,stress=1):
    trades=[];free=start;equity=100;peak=100;dd=0
    feature_by_index=TRAIN_FEATURE_MAP
    exits={}
    exit_net={}
    def count_exit(reason): exits[reason]=exits.get(reason,0)+1
    for i,trend,mom,hi,lo,vol,relative_volume,mtf in fs:
        if i<free or i<start or i+241>=end: continue
        if dd >= .10-1e-12: break
        candidates = [s for s in (1,-1) if signal_for(kind,s,threshold,trend,mom,hi,lo,vol)] if side == 0 else [side] if signal_for(kind,side,threshold,trend,mom,hi,lo,vol) else []
        if len(candidates) != 1 or vol<=0 or relative_volume<volume_min: continue
        direction = candidates[0]
        if confirmation and sum(direction*v>0 for v in mtf[1:])<confirmation: continue
        if (retest or kind in ("breakout","range_break","quiet_break","volatile_break","break_momentum","break_countertrend","trend_extension")) and not confirmed_retest(rows,i,direction): continue
        # TRAIN-only cost-aware entry filter: require a directional close
        # in the upper/lower half of the signal candle for volume-filtered variants.
        if volume_min > 0:
            _,_,signal_high,signal_low,signal_close,_=rows[i]
            if direction*(2*signal_close-signal_high-signal_low)<=0:
                count_exit("close_quality_reject")
                continue
        if equity < 20 or dd >= .10: break
        t,p,*_=rows[i+1]
        if t-rows[i][0]!=60000:continue
        sl=max(stop,vol*1.25);tp=max(take,vol*1.5)
        # Reject entries whose planned stop plus scenario-specific round-trip costs
        # would exhaust the remaining drawdown budget in this scenario. Gaps can still exceed it.
        # Reject targets that cannot cover scenario-specific round-trip execution costs
        # and one conservative funding charge, even if the target is reached.
        target_ratio=1+direction*tp
        if target_ratio<=0 or 400*tp<=400*(1+target_ratio)*.0008*stress+400*.0003*stress:
            count_exit("target_cost_reject")
            continue
        stop_ratio=1-direction*sl
        if stop_ratio<=0:
            continue
        planned_loss=400*sl+400*(1+stop_ratio)*.0008*stress
        # A four-hour holding window can cross at most one 8h funding boundary.
        planned_loss+=400*.0003*stress
        if planned_loss>=equity-peak*.90:
            count_exit("entry_risk_reject")
            continue
        exitp=rows[i+240][4];j=i+240;reason="timeout"
        for k in range(i+1,i+241):
            _,o,h,l,c,_=rows[k]
            if rows[k][0]-rows[k-1][0]!=60000:
                exitp=o;j=k;reason="gap";break
            adverse=l if direction==1 else h; favorable=h if direction==1 else l
            # Conservative intrabar equity floor, including estimated exit costs.
            # Do not assume favorable intrabar ordering or exact liquidation price.
            reserve=400*(1+adverse/p)*.0008*stress
            reserve+=400*.0003*stress*(rows[k][0]//28800000-t//28800000)
            worst_equity=equity+400*direction*(adverse/p-1)-reserve
            if worst_equity<=peak*.90:
                # Solve equity floor using costs at the actual trigger price, not candle extreme.
                rate=.0008*stress
                funding=400*.0003*stress*(rows[k][0]//28800000-t//28800000)
                floor_ratio=(peak*.90-equity+400*direction+400*rate+funding)/(400*(direction-rate))
                floor_price=p*floor_ratio
                stop_price=p*(1-direction*sl)
                trigger=max(floor_price,stop_price) if direction==1 else min(floor_price,stop_price)
                exitp=min(o,trigger) if direction==1 else max(o,trigger)
                j=k;reason="equity_floor";break
            if direction*(adverse/p-1)<=-sl:
                exitp=min(o,p*(1-sl)) if direction==1 else max(o,p*(1+sl));j=k;reason="stop";break
            # Position survived the adverse extreme; record its unrealized drawdown.
            dd=max(dd,(peak-worst_equity)/peak)
            if direction*(favorable/p-1)>=tp:
                exitp=p*(1+direction*tp);j=k;reason="target";break
            # Update peak only after the adverse check: no assumed high/low ordering.
            favorable_cost=400*(1+favorable/p)*.0008*stress
            favorable_cost+=400*.0003*stress*(rows[k][0]//28800000-t//28800000)
            peak=max(peak,equity+400*direction*(favorable/p-1)-favorable_cost)
            # A favorable extreme may precede the adverse extreme in this bar.
            # Conservatively account for that possible peak-to-trough drawdown.
            dd=max(dd,(peak-worst_equity)/peak)
            # If a new intrabar peak makes the conservative drawdown limit
            # ambiguous, exit at the next open rather than continue holding.
            if dd>=.10 and k<i+240:
                j=k+1;exitp=rows[j][1];reason="gap" if rows[j][0]-rows[k][0]!=60000 else "drawdown_exit";break
            f=feature_by_index.get(k)
            if f is not None and k<i+240:
                _,tr,mo,bh,bl,v,rv,mt=f
                if signal_for(kind,-direction,threshold,tr,mo,bh,bl,v) and rv>=volume_min and (not (retest or kind in ("breakout","range_break","quiet_break","volatile_break","break_momentum","break_countertrend","trend_extension")) or confirmed_retest(rows,k,-direction)) and (not confirmation or sum(-direction*x>0 for x in mt[1:])>=confirmation):
                    j=k+1;exitp=rows[j][1];reason="gap" if rows[j][0]-rows[k][0]!=60000 else "opposite_signal";break
        count_exit(reason)
        gross=400*direction*(exitp/p-1)
        # Conservative assumed fee/slippage/spread and funding per crossed UTC 8h boundary.
        cost=400*(1+exitp/p)*(.0005+.0002+.0001)*stress
        cost+=400*.0003*stress*(rows[j][0]//28800000-t//28800000)
        # On an exit candle use the executed exit, not a later adverse extreme.
        net=gross-cost;exit_net[reason]=exit_net.get(reason,0.0)+net;trades.append(net);equity+=net;peak=max(peak,equity);dd=max(dd,(peak-equity)/peak);free=j+1
        if equity<20 or dd>=0.10:break
    wins=sum(x>0 for x in trades);loss=-sum(x for x in trades if x<0)
    return dict(n=len(trades),ending_equity=equity,remaining_risk_budget=max(0.0,equity-peak*.90),win=wins/max(1,len(trades)),net=sum(trades),pf=sum(x for x in trades if x>0)/loss if loss else None,zero_loss_positive=bool(wins and not loss),dd=dd,exits=exits,exit_net=exit_net)
def init_worker(rows,fs,end):
    global TRAIN_ROWS, TRAIN_FS, TRAIN_END, TRAIN_FEATURE_MAP
    TRAIN_ROWS,TRAIN_FS,TRAIN_END=rows,fs,end
    TRAIN_FEATURE_MAP={f[0]:f for f in fs}
def screen(args):
    m=run(TRAIN_ROWS,TRAIN_FS,240,TRAIN_END,*args)
    stress=run(TRAIN_ROWS,TRAIN_FS,240,TRAIN_END,*args,stress=2)
    return args,m,stress
def main():
    rows=load();n=len(rows);a=int(n*.6);b=int(n*.8)
    if a<2881: raise ValueError("Insufficient TRAIN warmup")
    # Holdout prices are not used in feature construction or selection.
    rows=rows[:a];fs=features(rows)
    if not fs: raise ValueError("No eligible contiguous TRAIN features")
    # Reject an unfinished TRAIN candle even if the source accidentally includes it.
    now_ms=int(datetime.datetime.now(datetime.timezone.utc).timestamp()*1000)
    if not rows or rows[-1][0]+60000>now_ms:
        raise ValueError("TRAIN contains an unfinished UTC candle")
    gaps=sum(rows[i][0]-rows[i-1][0]!=60000 for i in range(1,len(rows)))
    print("TRAIN_COVERAGE", "first", rows[0][0], "last", rows[-1][0], "gaps", gaps, "eligible_bars", len(fs), flush=True)
    print("ROWS_TOTAL",n,"TRAIN_LAST",rows[-1][0],"TRAIN_ROWS",a,flush=True)
    # TRAIN-only research: validation requires a separately frozen protocol.
    shard=int(os.getenv("XRP_SHARD","0")); shards=int(os.getenv("XRP_SHARDS","1"))
    if not 0<=shard<shards<=len(KINDS): raise ValueError("invalid XRP shard")
    kinds=KINDS[shard::shards]
    print("TRAIN_SHARD",shard,shards,kinds,flush=True)
    workers=max(1,min(4,os.cpu_count() or 1))
    # Rank only TRAIN results; preserve exploration of every strategy in cycle 2.
    ranked={}
    rejection_counts={}
    passed=0
    family_diagnostics={}
    with ProcessPoolExecutor(max_workers=workers,initializer=init_worker,initargs=(rows[:a],fs,a)) as pool:
        for cycle, (thresholds, targets) in enumerate((((.005,.01,.02),(.006,)),((.003,.0075,.015),(.0035,.009)),((.0075,.015,.025),(.012,.018)),((.004,.008,.012),(.006,.010))),1):
            args_list=list(product(kinds,(1,-1,0),thresholds,((.0015,.002) if cycle==3 else (.002,.003) if cycle==4 else (.0025,.004)),targets,(0,1.25),(0,4),(False,True)))
            if cycle>=2:
                # Keep the best two side/filter combinations per family from cycle 1.
                selected={k:set(x[1] for x in sorted(v,key=lambda x:x[0],reverse=True)[:2]) for k,v in ranked.items()}
                args_list=[x for x in args_list if (x[1],x[5],x[6],x[7]) in selected.get(x[0],set()) or (x[5],x[6],x[7])==(0,0,False)]
            print("TRAIN_CYCLE_CONFIGS",cycle,len(args_list),flush=True)
            for args,m,stress in pool.map(screen,args_list,chunksize=2):
                if cycle==1:
                    key=(args[1],args[5],args[6],args[7])
                    # Prefer repeatable evidence over isolated profitable trades.
                    sample=min(m["n"],stress["n"])
                    score=(stress["net"]>0 and m["net"]>0 and sample>=200, stress["net"]>0 and m["net"]>0, min(sample,200), min(m["win"],stress["win"]), min(m["net"],stress["net"]), -max(m["dd"],stress["dd"]))
                    bucket=ranked.setdefault(args[0],[])
                    prior=next((x for x in bucket if x[1]==key),None)
                    if prior is None or score>prior[0]:
                        if prior is not None: bucket.remove(prior)
                        bucket.append((score,key))
                reasons=[]
                if m["n"]<200: reasons.append("sample")
                if m["dd"]>.10+1e-12: reasons.append("drawdown")
                if m["net"]<=0: reasons.append("net")
                if m["win"]<.8: reasons.append("win")
                if not m["zero_loss_positive"] and (m["pf"] is None or m["pf"]<1.5): reasons.append("pf")
                if stress["win"]<.8: reasons.append("stress_win")
                if not stress["zero_loss_positive"] and (stress["pf"] is None or stress["pf"]<1.5): reasons.append("stress_pf")
                if stress["net"]<=0: reasons.append("stress")
                if stress["dd"]>.10+1e-12: reasons.append("stress_drawdown")
                if stress["n"]<200: reasons.append("stress_sample")
                for reason in reasons:
                    rejection_counts[reason]=rejection_counts.get(reason,0)+1
                bucket=family_diagnostics.setdefault(args[0],{})
                for reason,amount in stress["exit_net"].items():
                    bucket[reason]=bucket.get(reason,0.0)+amount
                passed+=int(not reasons)
                print("TRAIN_SCREEN",cycle,args,m,"STRESS",stress,"REJECT",reasons,flush=True)
    print("TRAIN_FAMILY_EXIT_NET_STRESS",family_diagnostics,flush=True)
    print("TRAIN_SUMMARY", "passed", passed, "rejections", rejection_counts, flush=True)
    print("TRAIN_FUNDING_SOURCE", "ASSUMED_NOT_HISTORICAL", flush=True)
    print("TRAIN_COST_ASSUMPTIONS", "fee_per_side", .0005, "slippage_per_side", .0002, "spread_per_side", .0001, "funding_per_8h_assumed", .0003, "stress_multiplier", 2, flush=True)
    print("VALIDATION_NOT_RUN: freeze candidate and dataset before independent evaluation",flush=True)
if __name__=="__main__":main()
