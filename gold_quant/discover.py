"""Public BingX data discovery. DEMO research only; no order endpoints."""
import json, urllib.request, urllib.parse
BASE = "https://open-api.bingx.com"
def get(path, **params):
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=30) as r:
        payload = json.load(r)
    if str(payload.get("code")) != "0":
        raise RuntimeError(str(payload))
    return payload["data"]
def main():
    contracts = get("/openApi/swap/v2/quote/contracts")
    gold = [c for c in contracts if any(s in str(c.get("symbol","")).upper() for s in ("XAU","GOLD"))]
    print(json.dumps(gold, indent=2))
    if not gold:
        raise RuntimeError("No gold contracts discovered")
    for c in gold:
        symbol = c["symbol"]
        try:
            rows = get("/openApi/swap/v3/quote/klines", symbol=symbol, interval="1m", limit=10)
            print(symbol, json.dumps(rows))
        except Exception as e:
            print(symbol, "DATA ERROR", str(e))
if __name__ == "__main__":
    main()
