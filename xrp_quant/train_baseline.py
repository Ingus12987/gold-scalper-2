"""Exploratory BingX-only baseline. Never evaluate final 20%."""
import csv,sys,json,math,statistics
rows=list(csv.DictReader(open(sys.argv[1])))
n=len(rows)
rows=rows[:int(n*.8)]
t=[int(r["time"]) for r in rows]
p=[float(r["close"]) for r in rows]
o=[float(r["open"]) for r in rows]
assert all(b>a for a,b in zip(t,t[1:]))
assert all(math.isfinite(x) and x>0 for x in p+o)
def test(a,b,side,look,threshold,hold,cost):
    net=[];i=max(a,look)
    while i+hold+1<b:
        if t[i]-t[i-look]==look*60000 and side*(p[i]/p[i-look]-1)>=threshold:
            j=i+hold+1
            if t[j]-t[i]==(hold+1)*60000:
                # Conservative assumed funding reserve per trade, not actual historical funding.
                net.append(400*(side*(o[j]/o[i+1]-1)-cost-.0003))
                i=j+1;continue
        i+=1
    gains=sum(x for x in net if x>0);loss=-sum(x for x in net if x<0)
    equity=peak=100.;dd=0
    for x in net:
        equity+=x;peak=max(peak,equity);dd=max(dd,(peak-equity)/peak)
    return dict(trades=len(net),win_rate=sum(x>0 for x in net)/max(1,len(net)),net=round(sum(net),4),pf=gains/loss if loss else None,dd=dd)
split=int(n*.6)
out={}
for side in (1,-1):
    candidates=[]
    for look in (30,120):
        for threshold in (.003,.008):
            for hold in (30,120):
                args=(side,look,threshold,hold)
                m=test(0,split,*args,.0014)
                if m["trades"]>=100:candidates.append((m["net"],args,m))
    if candidates:
        _,args,m=max(candidates)
        out[str(side)]=dict(parameters=args,train=m,validation=test(split,len(rows),*args,.0014),stress=test(split,len(rows),*args,.0028))
print(json.dumps(dict(total_rows=n,holdout="not evaluated",funding="assumed reserve, not actual",initial_equity_assumption=100,results=out),indent=2))
