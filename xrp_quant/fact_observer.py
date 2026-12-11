"""Paper research only. No order endpoints."""
from collections import deque
from math import isfinite
import csv
PERIODS=(1,5,15,30,60,240,1440)
class Observer:
    def __init__(self, votes=7, lookback=20, volume_ratio=1.0):
        self.votes=votes; self.lookback=lookback; self.volume_ratio=volume_ratio
        self.bars={p:deque(maxlen=21) for p in PERIODS}
        self.pending={}
        self.last=None
        self.previous=0
        self.breakout_level=None
    def push(self,t,o,h,l,c,v):
        if not all(isfinite(x) for x in (o,h,l,c,v)) or t%60000 or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
            raise ValueError("invalid candle")
        if self.last is not None and t!=self.last+60000:
            self.__init__(self.votes,self.lookback,self.volume_ratio)
        self.last=t
        for p in PERIODS:
            width=p*60000
            start=t//width*width
            if t==start:
                self.pending[p]=[start,o,h,l,c,v,1]
            elif p in self.pending:
                b=self.pending[p]
                b[2]=max(b[2],h);b[3]=min(b[3],l);b[4]=c;b[5]+=v;b[6]+=1
            if t+60000==start+width:
                b=self.pending.pop(p,None)
                if b and b[6]==p:self.bars[p].append(b)
        if any(len(self.bars[p])<21 for p in PERIODS):
            return 0
        def trend(p):
            b=self.bars[p]
            avg=sum(x[4] for x in b)/len(b)
            return 1 if b[-1][4]>avg else -1 if b[-1][4]<avg else 0
        # Evaluate confirmation only at a newly closed five-minute candle.
        if (t+60000)%300000:
            return 0
        b=list(self.bars[5]); last=b[-1]; prior=b[-1-self.lookback:-1]
        volume=last[5]>self.volume_ratio*sum(x[5] for x in prior)/len(prior)
        direction=1 if last[4]>max(x[2] for x in prior) else -1 if last[4]<min(x[3] for x in prior) else 0
        raw=direction if volume and direction and sum(trend(p)==direction for p in PERIODS)>=self.votes else 0
        # Confirm a breakout on the next closed 5m bar by holding its
        # original level, rather than demanding another fresh 20-bar extreme.
        confirmed=0
        if self.previous and self.breakout_level is not None:
            side=self.previous
            if side*(last[4]-self.breakout_level)>0 and sum(trend(p)==side for p in PERIODS)>=self.votes:
                confirmed=side
        self.previous=raw if not confirmed else 0
        self.breakout_level=(max(x[2] for x in prior) if raw==1 else min(x[3] for x in prior)) if self.previous else None
        return confirmed
def selftest():
    x=Observer()
    for i in range(1440):
        x.push(i*60000,1,1,1,1,1)
    assert len(x.bars[1440])==1
    assert x.bars[1440][-1][5]==1440
    assert len(x.bars[240])==6
    x.push(1441*60000,1,1,1,1,1)
    assert not x.bars[1440]
    # Non-finite volume must never contaminate the aggregate.
    try:
        x.push(1442*60000,1,1,1,1,float("nan"))
    except ValueError:
        pass
    else:
        raise AssertionError("nonfinite candle accepted")
    print("FACT_OBSERVER_SELFTEST_OK")
if __name__=="__main__":
    selftest()
