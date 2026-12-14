"""Read-only public market observations; no orders or credentials."""
import concurrent.futures, json, time, urllib.request, statistics, math
from datetime import datetime, timezone

SOURCES = {
    "BingX": ("https://open-api.bingx.com/openApi/swap/v2/quote/price?symbol=XRP-USDT", lambda d: d["data"]["price"]),
    "Binance": ("https://fapi.binance.com/fapi/v1/ticker/price?symbol=XRPUSDT", lambda d: d["price"]),
    "Bybit": ("https://api.bybit.com/v5/market/tickers?category=linear&symbol=XRPUSDT", lambda d: d["result"]["list"][0]["lastPrice"]),
    "OKX": ("https://www.okx.com/api/v5/market/ticker?instId=XRP-USDT-SWAP", lambda d: d["data"][0]["last"]),
}
def fetch(item):
    name,(url,extract)=item
    start=time.monotonic()
    try:
        with urllib.request.urlopen(url,timeout=8) as r:
            price=float(extract(json.load(r)))
        if not math.isfinite(price) or price<=0: raise ValueError("Invalid price")
        return name,{"price":price,"latency_ms":round((time.monotonic()-start)*1000),"received_at":time.time()}
    except Exception as e:
        return name,{"error":str(e)}
def snapshot():
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        quotes=dict(pool.map(fetch,SOURCES.items()))
    good=[q["price"] for q in quotes.values() if "price" in q]
    median=statistics.median(good) if good else None
    bingx=quotes["BingX"].get("price")
    return {"utc":datetime.now(timezone.utc).isoformat(),"quotes":quotes,
            "usable":bingx is not None,
            "cross_exchange_usable":bingx is not None and len(good)>=3,
            "bingx_basis_bps":10000*(bingx/median-1) if bingx and median and len(good)>=3 else None}
if __name__=="__main__":
    row=snapshot()
    print(json.dumps(row))
    with open("xrp_market_observations.jsonl","a") as f:
        f.write(json.dumps(row)+"\n")
    if not row["usable"]: raise SystemExit("BingX quote unavailable")
