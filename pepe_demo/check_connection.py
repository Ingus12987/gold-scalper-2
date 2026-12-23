"""Read-only BingX VST connection check; never executes or modifies orders."""
import getpass
import hashlib
import hmac
import json
import os
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError

HOST = "https://open-api-vst.bingx.com"
SYMBOL = "1000PEPE-USDT"
BALANCE = "/openApi/swap/v3/user/balance"

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise RuntimeError("Unexpected redirect blocked")

def query_balance(api_key, secret):
    params = {"currency": "VST", "recvWindow": "5000", "timestamp": str(int(time.time()*1000))}
    query = urllib.parse.urlencode(sorted(params.items()))
    signature = hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(HOST + BALANCE + "?" + query + "&signature=" + signature,
                                 headers={"X-BX-APIKEY": api_key}, method="GET")
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as response:
        payload = json.load(response)
    if str(payload.get("code")) != "0":
        raise RuntimeError("BingX refused request; code=" + str(payload.get("code")))
    data = payload.get("data")
    if not isinstance(data, list):
        raise RuntimeError("Unexpected balance response")
    matches = [row for row in data if isinstance(row, dict) and row.get("asset") == "VST"]
    if not matches:
        raise RuntimeError("No explicitly identified VST balance; stopped.")
    return [{k: row[k] for k in ("asset", "balance", "equity", "availableMargin") if k in row}
            for row in matches]

def main():
    key = os.getenv("BINGX_DEMO_API_KEY") or getpass.getpass("BingX API Key: ")
    secret = os.getenv("BINGX_DEMO_SECRET_KEY") or getpass.getpass("BingX Secret Key: ")
    if not key.strip() or not secret.strip():
        raise SystemExit("Missing credentials.")
    try:
        balances = query_balance(key.strip(), secret.strip())
    except HTTPError as exc:
        raise SystemExit("Connection rejected: HTTP " + str(exc.code))
    except (URLError, TimeoutError):
        raise SystemExit("Network connection failed.")
    except (RuntimeError, ValueError) as exc:
        raise SystemExit(str(exc))
    print(json.dumps({"mode": "VST_DEMO_READ_ONLY", "symbol": SYMBOL, "balances": balances}, indent=2))

if __name__ == "__main__":
    main()
