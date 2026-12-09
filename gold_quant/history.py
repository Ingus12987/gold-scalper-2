from discover import get
import time, csv, datetime
SYMBOL="NCCOGOLD2USD-USDT"
def main():
    end=int(time.time()*1000)//60000*60000-1
    target=end-366*86400000
    rows={}
    while end>target:
        for attempt in range(7):
            try:
                batch=get("/openApi/swap/v3/quote/klines",symbol=SYMBOL,interval="1m",limit=1000,endTime=end)
                break
            except Exception as e:
                print("retry",attempt,str(e),flush=True)
                if attempt==6:
                    batch=[]
                    break
                time.sleep(min(60,2**attempt))
        if not batch: break
        valid=[r for r in batch if int(r["time"])<=end]
        if not valid:
            print("Historical boundary or pagination failure; preserving partial data",flush=True)
            break
        for r in valid: rows[int(r["time"])]=r
        end=min(int(r["time"]) for r in valid)-1
        print(len(rows),datetime.datetime.fromtimestamp(end/1000,datetime.timezone.utc),flush=True)
        time.sleep(0.5)
    if not rows: raise RuntimeError("No GOLD data")
    with open("gold_quant_history.csv","w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=["time","open","high","low","close","volume"],extrasaction="ignore")
        w.writeheader()
        w.writerows(rows[k] for k in sorted(rows))
    print("COVERAGE DAYS",(max(rows)-min(rows))/86400000)
if __name__=="__main__": main()
