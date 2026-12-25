"""PEPE VST beta: sequential exchange demo entries, with attached SL/TP."""
import argparse, getpass, hashlib, hmac, json, math, os, time, uuid
from decimal import Decimal, ROUND_DOWN
from pathlib import Path
import urllib.parse, urllib.request
from urllib.error import HTTPError, URLError
from check_connection import HOST, SYMBOL, NoRedirect, query_balance

MARGIN = Decimal("20")
LEVERAGE = 10
SL = Decimal("0.003")
TP = Decimal("0.006")
JOURNAL = Path.home() / "pepe_demo_journal.jsonl"
ORDER = "/openApi/swap/v2/trade/order"

def log(event, **details):
    row = {"time": int(time.time()), "event": event, **details}
    with JOURNAL.open("a") as f:
        f.write(json.dumps(row) + "\n")
        f.flush()
        os.fsync(f.fileno())
    print(json.dumps(row), flush=True)

class Client:
    def __init__(self, key, secret, enabled=False):
        self.key, self.secret, self.enabled = key, secret, enabled

    def request(self, path, params=None, signed=False, method="GET"):
        if HOST != "https://open-api-vst.bingx.com":
            raise RuntimeError("Not VST host")
        if method != "GET" and not (self.enabled and signed and method == "POST" and path in (ORDER, ORDER+"/test")):
            raise RuntimeError("Write request blocked")
        p = {k:str(v) for k,v in (params or {}).items()}
        headers = {}
        if signed:
            p.update(timestamp=str(int(time.time()*1000)), recvWindow="5000")
            canonical = "&".join(k+"="+p[k] for k in sorted(p))
            p["signature"] = hmac.new(self.secret.encode(), canonical.encode(), hashlib.sha256).hexdigest()
            headers["X-BX-APIKEY"] = self.key
        query = urllib.parse.urlencode(sorted(p.items()))
        req = urllib.request.Request(HOST+path+"?"+query, headers=headers, method=method)
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=15) as r:
            response = json.load(r)
        if str(response.get("code")) != "0":
            raise RuntimeError("BingX code="+str(response.get("code")))
        return response["data"]

def ema(xs, n):
    value = xs[0]
    for x in xs[1:]:
        value += (x-value)*2/(n+1)
    return value

def signal(rows, now):
    bars = sorted((int(r["time"]),float(r["close"])) for r in rows if int(r["time"])+60000<=now)
    if len(bars)<35 or now-bars[-1][0]-60000>120000 or any(t%60000 or not math.isfinite(p) or p<=0 for t,p in bars):
        raise RuntimeError("Missing or stale completed candles")
    bars=bars[-35:]
    if any(b[0]-a[0]!=60000 for a,b in zip(bars,bars[1:])):
        raise RuntimeError("Gap or duplicate in candles")
    prices=[p for _,p in bars]
    fast,slow=ema(prices,9),ema(prices,21)
    # Trend plus direction of the last three completed candles.
    side="LONG" if fast>slow*1.0005 and prices[-1]>prices[-4] else "SHORT" if fast<slow*0.9995 and prices[-1]<prices[-4] else None
    return bars[-1][0],side,prices[-1]

def learning_history():
    """Only attributed VST outcomes. Older account-wide equity changes are not labels."""
    records = {}
    if JOURNAL.exists():
        with JOURNAL.open() as f:
            for line in f:
                try:
                    row = json.loads(line)
                    if (isinstance(row, dict) and row.get("event") == "LEARN_RESULT" and
                            row.get("version") == 2 and row.get("symbol") == SYMBOL and
                            row.get("side") in ("LONG", "SHORT") and row.get("leverage") == LEVERAGE and
                            all(math.isfinite(float(row[k])) for k in ("net", "peak", "strength", "volatility"))):
                        records[str(row["position_id"])] = row
                except (ValueError, KeyError, TypeError):
                    continue
    return list(records.values())[-100:]


def position_result(client, side, quantity, started, ended):
    """Match the closed historical position, not a balance change or live one-way ID."""
    history = client.request("/openApi/swap/v2/trade/positionHistory",
                             dict(symbol=SYMBOL, startTime=started, endTime=ended,
                                  pageIndex=0, pageSize=100), True)
    if not isinstance(history,list) or len(history)>=100:
        return None
    matches = [r for r in history if r["symbol"]==SYMBOL and r["positionSide"]==side
               and r["closeAllPositions"] is True and r["isolated"] is True
               and int(r["leverage"])==LEVERAGE
               and started <= int(r["openTime"]) <= int(r["updateTime"]) <= ended
               and abs(Decimal(str(r["closePositionAmt"])))==Decimal(quantity)]
    if len(matches) != 1 or not matches[0].get("positionId"):
        return None
    r = matches[0]
    net = Decimal(str(r["netProfit"]))
    if not net.is_finite():
        return None
    # Position aggregates can still be revised after closure. Keep their source.
    return dict(position_id=str(r["positionId"]), net=str(net), source="positionHistory_snapshot",
                symbol=SYMBOL, booked_at=int(r["updateTime"]))


def adaptive_plan(rows, stamp, side, history):
    prices = [float(r["close"]) for r in sorted(rows, key=lambda r:int(r["time"])) if int(r["time"]) <= stamp][-35:]
    strength = abs(ema(prices,9)/ema(prices,21)-1)
    volatility = sum(abs(b/a-1) for a,b in zip(prices[-15:-1],prices[-14:]))/14
    similar = [r for r in history if r["side"] == side][-20:]
    losses = [r for r in similar if float(r["net"]) < 0]
    # Conservative, bounded adaptation; no increase in position size or stop distance.
    cautious = len(similar)>=5 and len(losses)/len(similar)>=0.6
    threshold = max(0.0005, volatility*0.5) * (1.5 if cautious else 1)
    # Earlier fixed exchange TP only when repeated profitable excursions reversed into losses.
    reversals = [float(r["peak"]) for r in losses if float(r["peak"])>=0.65]
    target = TP
    if len(reversals)>=3:
        median = sorted(reversals)[len(reversals)//2]
        target = min(TP, max(Decimal("0.0035"), Decimal(str(median*0.85))/ (MARGIN*LEVERAGE)))
    return strength>=threshold, strength, volatility, target, len(similar), len(losses)

def list_response(data, key):
    if isinstance(data, dict): data=data.get(key)
    if not isinstance(data,list): raise RuntimeError("Unexpected "+key+" response")
    return data

def account_state(c):
    p=list_response(c.request("/openApi/swap/v2/user/positions", {"symbol":SYMBOL,"currency":"VST"},True),"positions")
    o=list_response(c.request("/openApi/swap/v2/trade/openOrders", {"symbol":SYMBOL,"currency":"VST"},True),"orders")
    return [x for x in p if Decimal(str(x["positionAmt"]))!=0],o

def startup(c):
    balances=query_balance(c.key,c.secret)
    if not any(Decimal(str(x.get("availableMargin","0")))>=MARGIN+1 for x in balances):
        raise RuntimeError("Insufficient VST margin")
    margin=c.request("/openApi/swap/v2/trade/marginType",{"symbol":SYMBOL},True)
    if margin.get("marginType")!="ISOLATED": raise RuntimeError("Set ISOLATED in BingX demo first")
    lev=c.request("/openApi/swap/v2/trade/leverage",{"symbol":SYMBOL},True)
    if any(int(lev.get(k,0))!=LEVERAGE for k in ("longLeverage","shortLeverage")):
        raise RuntimeError("Set both leverages to 10x in BingX demo first")
    mode=c.request("/openApi/swap/v1/positionSide/dual",{},True).get("dualSidePosition")
    if mode not in (True,False,"true","false"): raise RuntimeError("Unknown position mode")
    return mode in (True,"true")

def order_params(side, price, hedge, contract, target=TP):
    if side not in ("LONG","SHORT"): raise RuntimeError("Bad signal")
    qty=(MARGIN*LEVERAGE/price).quantize(Decimal(1).scaleb(-int(contract["quantityPrecision"])),rounding=ROUND_DOWN)
    if qty<Decimal(str(contract["tradeMinQuantity"])) or qty*price<Decimal(str(contract["tradeMinUSDT"])):
        raise RuntimeError("Order below minimum")
    tick=Decimal(1).scaleb(-int(contract["pricePrecision"]))
    direction=Decimal(1 if side=="LONG" else -1)
    stop=(price*(1-direction*SL)).quantize(tick)
    take=(price*(1+direction*target)).quantize(tick)
    if not (stop<price<take if side=="LONG" else take<price<stop):
        raise RuntimeError("Invalid protective triggers")
    return {"symbol":SYMBOL,"type":"MARKET","side":"BUY" if side=="LONG" else "SELL","positionSide":side if hedge else "BOTH",
        "quantity":format(qty,"f"),"clientOrderId":"pep"+uuid.uuid4().hex,
        "stopLoss":json.dumps({"type":"STOP_MARKET","stopPrice":float(stop),"workingType":"MARK_PRICE"},separators=(",",":")),
        "takeProfit":json.dumps({"type":"TAKE_PROFIT_MARKET","stopPrice":float(take),"workingType":"MARK_PRICE"},separators=(",",":"))}

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--trade",action="store_true",help="Allow VST demo entries; no live orders")
    parser.add_argument("--max-trades",type=int,choices=range(1,21),default=10)
    args=parser.parse_args()
    key=getpass.getpass("BingX API Key: ").strip()
    secret=getpass.getpass("BingX Secret Key: ").strip()
    if not key or not secret: raise RuntimeError("Missing credentials")
    c=Client(key,secret,args.trade)
    hedge=startup(c)
    positions,orders=account_state(c)
    if positions or orders: raise RuntimeError("Existing PEPE position/order; inspect app before restart")
    contracts=c.request("/openApi/swap/v2/quote/contracts",{"symbol":SYMBOL})
    contract=next(x for x in contracts if x["symbol"]==SYMBOL)
    if int(contract["status"])!=1 or str(contract["apiStateOpen"]).lower()!="true" or str(contract["apiStateClose"]).lower()!="true":
        raise RuntimeError("PEPE API unavailable")
    log("READY",mode="VST_DEMO" if args.trade else "SIGNALS_ONLY",symbol=SYMBOL,margin=20,leverage=LEVERAGE,max_entries=args.max_trades)
    start_equity=Decimal(str(query_balance(key,secret)[0]["equity"]))
    history=learning_history()
    log("LEARN_READY",samples=len(history),method="bounded_adaptive_rules",account_equity_proxy=False)
    completed=0
    cooldown_until=0
    last=None
    while True:
        rows=c.request("/openApi/swap/v3/quote/klines",{"symbol":SYMBOL,"interval":"1m","limit":80})
        stamp,side,close=signal(rows,int(time.time()*1000))
        if stamp!=last:
            last=stamp
            log("SIGNAL" if side else "WAIT",side=side,close=close,candle=stamp)
            if args.trade and side and time.time()>=cooldown_until:
                allowed,strength,volatility,target,samples,losses=adaptive_plan(rows,stamp,side,history)
                log("AI_DECISION",side=side,allowed=allowed,strength=strength,volatility=volatility,tp=str(target),samples=samples,losses=losses)
                if not allowed:
                    time.sleep(15)
                    continue
                positions,orders=account_state(c)
                if positions or orders: raise RuntimeError("Account no longer flat")
                quote=c.request("/openApi/swap/v2/quote/ticker",{"symbol":SYMBOL})
                price=Decimal(str(quote["lastPrice"]))
                if abs(price/Decimal(str(close))-1)>Decimal("0.002"):
                    log("SKIP_PRICE_MOVED")
                else:
                    p=order_params(side,price,hedge,contract,target)
                    started=int(time.time()*1000)
                    peak=Decimal("0")
                    trough=Decimal("0")
                    log("ORDER_INTENT",side=side,client_id=p["clientOrderId"],qty=p["quantity"],stop=p["stopLoss"],take=p["takeProfit"])
                    # Never retry a write: if outcome ambiguous, inspect exchange manually.
                    result=c.request(ORDER,p,True,"POST")
                    log("ORDER_RESPONSE",response=result)
                    for _ in range(5):
                        time.sleep(2)
                        pos,opened=account_state(c)
                        if pos:
                            types={x.get("type") for x in opened}
                            if not {"STOP_MARKET","TAKE_PROFIT_MARKET"}.issubset(types):
                                log("WARNING_PROTECTION_NOT_CONFIRMED")
                                raise RuntimeError("Check protection in BingX demo app immediately; no more orders")
                            log("DEMO_POSITION_CONFIRMED",positions=pos)
                            break
                    else:
                        raise RuntimeError("Order outcome not confirmed; inspect BingX demo")
                    while True:
                        time.sleep(15)
                        pos,opened=account_state(c)
                        if not pos:
                            completed+=1
                            current_equity=Decimal(str(query_balance(key,secret)[0]["equity"]))
                            change=current_equity-start_equity
                            snapshot=position_result(c,side,p["quantity"],started,int(time.time()*1000))
                            if snapshot and not any(r["position_id"]==snapshot["position_id"] for r in history):
                                net=Decimal(snapshot["net"])
                                record=dict(version=2,leverage=LEVERAGE,side=side,peak=str(peak),trough=str(trough),
                                            strength=strength,volatility=volatility,tp=str(target),**snapshot,
                                            result="WIN" if net>0 else "LOSS" if net<0 else "FLAT")
                                log("LEARN_RESULT",**record)
                                history=(history+[record])[-100:]
                            else:
                                log("LEARN_SKIPPED",reason="missing_ambiguous_or_duplicate_position")
                                log("SESSION_STOP",reason="unverified_result",completed=completed)
                                return
                            log("DEMO_POSITION_CLOSED",completed=completed,remaining_orders=len(opened),account_equity_change=str(change))
                            if opened or completed>=args.max_trades or change<=Decimal("-10"):
                                log("SESSION_STOP",reason="remaining_orders" if opened else "trade_limit" if completed>=args.max_trades else "equity_loss_limit")
                                return
                            cooldown_until=time.time()+180
                            break
                        pnl=sum((Decimal(str(x["unrealizedProfit"])) for x in pos),Decimal("0"))
                        peak=max(peak,pnl)
                        trough=min(trough,pnl)
                        log("OPEN_POSITION",pnl=[x.get("unrealizedProfit") for x in pos],peak=str(peak),trough=str(trough))
        time.sleep(15)

if __name__=="__main__":
    try: main()
    except KeyboardInterrupt: print("Stopped; check any open demo positions in BingX.")
    except (RuntimeError, ValueError, KeyError, StopIteration, HTTPError, URLError, TimeoutError) as e:
        print("STOP:",str(e).split("?")[0])
