"""Verify 1000PEPE contract on the VST demo host; no credentials or orders."""
import json
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError
from check_connection import HOST, SYMBOL, NoRedirect

def get(path):
    url = HOST + path + "?" + urllib.parse.urlencode({"symbol": SYMBOL})
    with urllib.request.build_opener(NoRedirect()).open(url, timeout=15) as response:
        payload = json.load(response)
    if str(payload.get("code")) != "0":
        raise RuntimeError("BingX code=" + str(payload.get("code")))
    return payload["data"]

def main():
    contracts = get("/openApi/swap/v2/quote/contracts")
    if not isinstance(contracts, list):
        raise RuntimeError("Unexpected contract response")
    matches = [c for c in contracts if c.get("symbol") == SYMBOL]
    if len(matches) != 1:
        raise RuntimeError("Exact PEPE contract not found on VST host")
    c = matches[0]
    if str(c.get("status")) != "1":
        raise RuntimeError("PEPE contract not active")
    print(json.dumps({"contract": c}, indent=2), flush=True)
    limits = [c.get("maxLongLeverage"), c.get("maxShortLeverage")]
    if all(v is not None for v in limits):
        print("20x contract limit:", "supported" if min(float(v) for v in limits) >= 20 else "below 20x", flush=True)
    else:
        print("20x contract limit: not supplied by this endpoint; requires separate leverage check", flush=True)
    quote = get("/openApi/swap/v2/quote/ticker")
    if not isinstance(quote, dict) or quote.get("symbol") != SYMBOL:
        raise RuntimeError("Unexpected quote response")
    fields = ("symbol", "size", "quantityPrecision", "pricePrecision", "tradeMinQuantity", "tradeMinUSDT", "makerFeeRate", "takerFeeRate", "maxLongLeverage", "maxShortLeverage", "apiStateOpen", "apiStateClose")
    print(json.dumps({"mode": "VST_MARKET_READ_ONLY", "contract": {k:c[k] for k in fields if k in c}, "lastPrice": quote.get("lastPrice")}, indent=2))

if __name__ == "__main__":
    try:
        main()
    except (HTTPError, URLError, TimeoutError, RuntimeError, ValueError, KeyError) as exc:
        raise SystemExit("Market check failed: " + str(exc))
