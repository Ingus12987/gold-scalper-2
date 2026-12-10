"""Paper research only. No order endpoints."""
from collections import deque
import csv
PERIODS=(1,5,15,30,60,240,1440)
class Observer:
    def __init__(self):
        self.bars={p:deque(maxlen=21) for p in PERIODS}
        self.pending={}
        self.last=None
        self.previous=0
    def push(self,t,o,h,l,c,v):
        if t%60000 or not 0<l<=min(o,c)<=max(o,c)<=h or v<0:
            raise ValueError("invalid candle")
        if self.last is not None and t!=self.last+60000:
            self.__init__()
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
        b=list(self.bars[5]); last=b[-1]; prior=b[:-1]
        volume=last[5]>sum(x[5] for x in prior)/20
        direction=1 if last[4]>max(x[2] for x in prior) else -1 if last[4]<min(x[3] for x in prior) else 0
        raw=direction if volume and direction and all(trend(p)==direction for p in PERIODS) else 0
        confirmed=raw if raw==self.previous else 0
        self.previous=raw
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
    print("FACT_OBSERVER_SELFTEST_OK")
if __name__=="__main__":
    selftest()
