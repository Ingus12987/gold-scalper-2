"""Offline paper research. No exchange orders."""
import csv, math, sys
from itertools import product
from fact_observer import Observer, selftest
def load():
    with open("xrp_quant_history.csv") as f:
        rows=sorted((int(r["time"]),*(float(r[k]) for k in ("open","high","low","close","volume"))) for r in csv.DictReader(f))
    assert len({r[0] for r in rows})==len(rows)
    assert all(all(math.isfinite(x) for x in r) for r in rows)
    assert all(t % 60000 == 0 and 0 < l <= min(o,c) <= max(o,c) <= h and v >= 0 for t,o,h,l,c,v in rows), "Invalid UTC OHLCV input"
    return rows
def signals(rows, **kwargs):
    obs=Observer(**kwargs)
    return [obs.push(*r) for r in rows]
def simulate(rows,sigs,start,end,mode,stress=1):
    # Explicit adverse execution allowance, separate from exchange commission.
    fee_rate=.0008
    slippage_rate=.0002
    cost_rate=(fee_rate+slippage_rate)*stress
    equity=peak=100.; dd=0.; trades=[]; pos=None; skipped_risk=0
    for i in range(start,end):
        t,o,h,l,c,v=rows[i]
        if pos:
            side,p,entry=pos
            def net(price):
                return 400*side*(price/p-1)-400*(1+price/p)*cost_rate-400*.0003*stress*(t//28800000-entry//28800000)
            adverse=l if side==1 else h
            favorable=h if side==1 else l
            # Fixed 0.5% stop, conservative stop-first, signal exit next open.
            stop=p*(1-side*.005)
            exitp=None
            if dd>=.1-1e-12 or t-rows[i-1][0]!=60000 or sigs[i-1]==-side: exitp=o
            elif side*(adverse-stop)<=0 or equity+net(adverse)<=peak*.9:
                # Solve the equity floor including exit costs and accrued funding.
                fee=cost_rate
                funding=400*.0003*stress*(t//28800000-entry//28800000)
                floor=p*(peak*.9-equity+400*side+400*fee+funding)/(400*(side-fee))
                trigger=max(stop,floor) if side==1 else min(stop,floor)
                exitp=min(o,trigger) if side==1 else max(o,trigger)
            elif i==end-1: exitp=c
            if exitp is not None:
                pnl=net(exitp); equity+=pnl; trades.append(pnl);pos=None
                peak=max(peak,equity);dd=max(dd,(peak-equity)/peak)
                if dd>=.1-1e-12 or equity<20:break
                continue
            dd=max(dd,(peak-equity-net(adverse))/peak)
            # Close-only peak avoids assuming favorable extreme preceded the low.
            peak=max(peak,equity+net(c))
            # Conservative OHLC bound: favorable extreme may precede adverse.
            # Do not use this bound to invent an executable exit price.
            intrabar_peak=max(peak,equity+net(favorable))
            dd=max(dd,(intrabar_peak-equity-net(adverse))/intrabar_peak)
            continue
        if i==start or i==end-1 or equity<20 or dd>=.1-1e-12:continue
        side=sigs[i-1]
        if side and (mode==0 or side==mode) and t-rows[i-1][0]==60000:
            # Reject entries whose full planned stop loss plus round-trip costs
            # exceeds remaining drawdown budget. Never shrink the fixed notional.
            planned_stop=o*(1-side*.005)
            planned_loss=400*.005+400*(1+planned_stop/o)*cost_rate
            if equity-planned_loss < peak*.9+1e-9:
                skipped_risk+=1
                continue
            pos=(side,o,t)
            # Entry candle is exposed to stop and drawdown too.
            adverse=l if side==1 else h
            stop=o*(1-side*.005)
            if side*(adverse-stop)<=0 or equity+400*side*(adverse/o-1)-400*(1+adverse/o)*cost_rate<=peak*.9:
                fee=cost_rate
                floor=o*(peak*.9-equity+400*side+400*fee)/(400*(side-fee))
                price=max(stop,floor) if side==1 else min(stop,floor)
                price=min(o,price) if side==1 else max(o,price)
                pnl=400*side*(price/o-1)-400*(1+price/o)*cost_rate
                equity+=pnl;trades.append(pnl);pos=None
                dd=max(dd,(peak-equity)/peak)
                if dd>=.1-1e-12:break
            else:
                dd=max(dd,(peak-equity-400*side*(adverse/o-1)+400*(1+adverse/o)*cost_rate)/peak)
                favorable=h if side==1 else l
                peak=max(peak,equity+400*side*(c/o-1)-400*(1+c/o)*cost_rate)
                intrabar_peak=max(peak,equity+400*side*(favorable/o-1)-400*(1+favorable/o)*cost_rate)
                adverse_equity=equity+400*side*(adverse/o-1)-400*(1+adverse/o)*cost_rate
                dd=max(dd,(intrabar_peak-adverse_equity)/intrabar_peak)
    loss=-sum(x for x in trades if x<0)
    return dict(n=len(trades),win=sum(x>0 for x in trades)/max(1,len(trades)),net=sum(trades),pf=sum(x for x in trades if x>0)/loss if loss else None,dd=dd,skipped_risk=skipped_risk)
def passes(m):
    return (m["n"]>=200 and m["win"]>=.8 and m["pf"] is not None
            and m["pf"]>=1.5 and m["dd"]<=.1+1e-12 and m["net"]>0)

def main():
    selftest()
    rows=load();n=len(rows);a=int(n*.6);b=int(n*.8)
    # Do not compute validation signals until a TRAIN candidate passes.
    rows=rows[:b];s=signals(rows[:a])
    print("ROWS",n,"SIGNALS_TRAIN",sum(x!=0 for x in s[:a]),"FUNDING_ASSUMED_NOT_ACTUAL",flush=True)
    for mode in (1,-1,0):
        m=simulate(rows,s,0,a,mode)
        print("FACT_TRAIN",mode,m,flush=True)
        stress=simulate(rows,s,0,a,mode,2)
        print("FACT_TRAIN_STRESS",mode,stress,flush=True)
        if passes(m) and stress["net"]>0 and stress["dd"]<=.1+1e-12:
            if len(s)==a: s=signals(rows)
            valid=simulate(rows,s,a,b,mode)
            valid_stress=simulate(rows,s,a,b,mode,2)
            print("FACT_VALID",mode,valid,valid_stress,flush=True)
            print("VALID_GATE",mode,passes(valid) and valid_stress["net"]>0 and valid_stress["dd"]<=.1,flush=True)
        else: print("REJECTED_TRAIN",mode,flush=True)
def grid(shard):
    selftest()
    rows=load()
    rows=rows[:int(len(rows)*.6)]
    variants=list(product((4,5,6,7),(10,20),(.8,1.0,1.3)))
    for idx,(votes,lookback,volume_ratio) in enumerate(variants):
        if idx%6!=shard: continue
        s=signals(rows,votes=votes,lookback=lookback,volume_ratio=volume_ratio)
        for mode in (1,-1,0):
            m=simulate(rows,s,0,len(rows),mode)
            stress=simulate(rows,s,0,len(rows),mode,2)
            accepted=passes(m) and stress["net"]>0 and stress["dd"]<=.1+1e-12
            print("GRID_TRAIN",idx,votes,lookback,volume_ratio,mode,"signals",sum(bool(x) for x in s),m,"STRESS",stress,"PASS",accepted,flush=True)
if __name__=="__main__":
    if len(sys.argv)>1: grid(int(sys.argv[1]))
    else: main()

