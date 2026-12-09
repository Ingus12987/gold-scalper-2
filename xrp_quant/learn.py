"""Online logistic learner, paper only. Predict before updating on matured labels."""
import math,json,time,os
from market_monitor import snapshot
STATE="xrp_learning_state.json"
FEE=.0005
SLIP=.0002
NOTIONAL=400
def sigmoid(x): return 1/(1+math.exp(-max(-35,min(35,x))))
def main():
    s=json.load(open(STATE)) if os.path.exists(STATE) else {"w":[0]*3,"pending":None,"last":None,"position":None,"net":0,"trades":0,"wins":0,"samples":0}
    while True:
        q=snapshot()
        if not q["usable"]:
            time.sleep(30);continue
        p=q["quotes"]["BingX"]["price"]
        now=time.time()
        old=s["pending"]
        if old and now-old["t"]>=300:
            r=p/old["p"]-1
            y=float(r>0)
            pred=sigmoid(sum(a*b for a,b in zip(s["w"],old["x"])))
            s["w"]=[w+.03*(y-pred)*x for w,x in zip(s["w"],old["x"])]
            s["samples"]+=1
            s["pending"]=None
        x=[1,max(-3,min(3,q["bingx_basis_bps"]/10)),max(-3,min(3,1000*(p/s["last"]-1))) if s["last"] else 0]
        prob=sigmoid(sum(a*b for a,b in zip(s["w"],x)))
        pos=s["position"]
        if pos:
            gross=NOTIONAL*pos["side"]*(p/pos["p"]-1)
            if gross>=2.5 or gross<=-2 or now-pos["t"]>=1800 or (prob-.5)*pos["side"]<-.1:
                net=gross-2*NOTIONAL*(FEE+SLIP)
                s["net"]+=net;s["trades"]+=1;s["wins"]+=int(net>0);s["position"]=None
        elif s["samples"]>=200 and abs(prob-.5)>=.2:
            s["position"]={"p":p,"side":1 if prob>.5 else -1,"t":now}
        if s["pending"] is None:s["pending"]={"p":p,"x":x,"t":now}
        s["last"]=p
        with open(STATE+".tmp","w") as f:json.dump(s,f)
        os.replace(STATE+".tmp",STATE)
        print(json.dumps({"prob_up":prob,"samples":s["samples"],"trades":s["trades"],"net":s["net"],"wins":s["wins"]}),flush=True)
        time.sleep(30)
if __name__=="__main__":main()
