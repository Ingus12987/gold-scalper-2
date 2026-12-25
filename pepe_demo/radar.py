"""BingX public feed + local 1000PEPE paper account. XRP is observe-only.
No exchange credentials, account access, or order endpoints in this module.
"""
import argparse
from collections import Counter, deque
import gzip
import json
import math
import os
from pathlib import Path
import tempfile
import time
import urllib.request
import uuid

PEPE, XRP = "1000PEPE-USDT", "XRP-USDT"
WS = "wss://open-api-swap.bingx.com/swap-market"
REST = "https://open-api.bingx.com/openApi/swap/v3/quote/klines"
MINUTE = 60000
SIZE = 20 * 10
FEE, SLIP, FUND = .0005, .0003, .0001
STATE = Path.home() / "pepe_paper_v2.json"


def ema(prices, n):
    value = prices[0]
    for x in prices[1:]:
        value += (x - value) * 2 / (n + 1)
    return value


def context(prices):
    p = prices[-35:]
    if len(p) != 35 or not all(math.isfinite(x) and x > 0 for x in p):
        raise ValueError("35 valid close prices required")
    gap = ema(p, 9) / ema(p, 21) - 1
    vol = sum(abs(b/a - 1) for a,b in zip(p[-15:-1],p[-14:])) / 14
    side = 1 if gap > .0005 and p[-1] > p[-4] else -1 if gap < -.0005 and p[-1] < p[-4] else 0
    return side, abs(gap), vol


def forecast(history, direction, strength, volatility):
    """Recency-weighted local regression on closed net outcomes, separate by side."""
    samples = [r for r in history if r["side"] == direction][-80:]
    if len(samples) < 8:
        return None
    weights = []
    for age,r in enumerate(reversed(samples)):
        distance = math.hypot(math.log((strength+.0001)/(r["strength"]+.0001)),
                              math.log((volatility+.0001)/(r["volatility"]+.0001)))
        weights.append((.96**age / (1 + distance**2), r["net"]))
    total = sum(w for w,_ in weights)
    if total < 3:
        return None
    return sum(w*n for w,n in weights) / total


def account():
    return dict(version=2, symbol=PEPE, history=[], opened=None, last=0, net=0.,
                peak=0., drawdown=0., count=0, wins=0, cooldown=0, gaps=0)


def save(path, state):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
        json.dump(state, out, allow_nan=False)
        out.flush()
        os.fsync(out.fileno())
    os.replace(out.name, path)


def emit(event, **fields):
    if event=="PAPER":
        print(f"PEPE {fields['prices'].get(PEPE,'–')} | XRP {fields['prices'].get(XRP,'–')} (novēro) | "
              f"PEPE simulācija: {fields['processed']}/20 slēgti, neto {fields['net']:+.3f} USDT, "
              f"piemēri {fields['memory']} | plūsma {fields['received']}",flush=True)
        return
    labels = {"SHADOW":"Mācību piemērs", "ENTRY":"Simulēta ieeja", "CLOSE":"Simulēta izeja",
              "LEARN_ONLY":"Mācību iznākums", "RECONNECT":"Atjaunoju savienojumu",
              "SUBSCRIBED":"Pieslēdzos", "NO_ENTRY":"Nav svaigu datu, gaidu"}
    print(labels.get(event,event),json.dumps(fields,ensure_ascii=False,allow_nan=False),flush=True)


def pnl(order, price, when, stress):
    side = order["side"]
    ratio = price * (1-side*SLIP*stress) / order["entry"]
    return SIZE * (side*(ratio-1) - stress*(FEE*(1+ratio) +
                   FUND*max(0,when-order["ts"])/(480*MINUTE)))

class Paper:
    def __init__(self, state, report=emit, adaptive=True, stress=1):
        self.s = state
        self.report, self.adaptive, self.stress = report, adaptive, stress

    def enter(self, prices, stamp, price, when):
        s = self.s
        if s["opened"] or stamp <= s["last"] or when < stamp or when >= stamp+MINUTE:
            return
        s["last"] = stamp
        if when < s["cooldown"] or abs(price/prices[-1]-1) > .002:
            return
        side, strength, volatility = context(prices)
        if not side or strength < max(.0005, .5*volatility):
            return
        prediction = forecast(s["history"], side, strength, volatility)
        # Learning still runs on skipped examples after the session stops.
        allowed = not self.adaptive or (prediction is not None and prediction > 0)
        stopped = s["count"] >= 20 or s["drawdown"] >= 10 or s["net"] <= -10
        active = allowed and not stopped
        s["opened"] = dict(ts=when, side=side, entry=price*(1+side*SLIP*self.stress),
                           strength=strength, volatility=volatility, best=0., active=active)
        reason = "limits" if stopped else "paper" if active else "cold" if prediction is None else "negative"
        self.report("ENTRY" if active else "SHADOW", side=side, ts=when, reason=reason,
                    expected=prediction, n=len(s["history"]))

    def quote(self, when, price):
        s = self.s
        pos = s["opened"]
        if not pos or when < pos["ts"]:
            return
        move = pos["side"] * (price/pos["entry"]-1)
        pos["best"] = max(pos["best"],move)
        reason = None
        if move <= -.003:
            reason = "stop"
        elif move >= .006:
            reason = "target"
        elif self.adaptive and pos["best"] >= .0035 and pos["best"]-move >= .0015:
            reason = "trail"
        elif when-pos["ts"] >= 60*MINUTE:
            reason = "time"
        if reason:
            self.close(when, price, reason)

    def close(self, when, price, reason):
        s = self.s
        pos = s["opened"]
        net = pnl(pos,price,when,self.stress)
        if pos["active"]:
            s["count"] += 1
            s["wins"] += int(net>0)
            s["net"] += net
            s["peak"] = max(s["net"], s["peak"])
            s["drawdown"] = max(s["drawdown"], s["peak"]-s["net"])
        if reason != "gap":
            s["history"] = (s["history"] + [dict(pos,net=net,closed=when,reason=reason)])[-240:]
        s["opened"] = None
        s["cooldown"] = when + 3*MINUTE
        self.report("CLOSE" if pos["active"] else "LEARN_ONLY", ts=when,
                    reason=reason, net=round(net,5), paper_net=round(s["net"],5),
                    trades=s["count"], memory=len(s["history"]))

    def gap(self, when, price):
        s = self.s
        pos = s["opened"]
        if pos:
            # Unknown intervening path: charge at least a stop on active paper
            # trades, and never feed such an estimate back to the learner.
            s["gaps"] += 1
            stop = pos["entry"]*(1-pos["side"]*.003)
            self.close(when, min(stop,price) if pos["side"]==1 else max(stop,price), "gap")

def candles(rows):
    ordered = sorted(rows,key=lambda r:int(r["time"]))
    result = []
    for row in ordered:
        stamp = int(row["time"])
        o,h,l,c = [float(row[k]) for k in ("open","high","low","close")]
        if stamp % MINUTE or (result and stamp != result[-1][0]+MINUTE):
            raise ValueError("Missing or repeated candle")
        if not (0 < l <= min(o,c) <= max(o,c) <= h < math.inf):
            raise ValueError("Bad prices")
        result.append((stamp,o,h,l,c))
    return result


def replay(rows, adaptive=True, stress=1, report=None, warmup=False):
    """Fixed 1m replay. Pending exits filled before next entry; adverse touch first."""
    counts = Counter()
    def event(kind, **fields):
        counts[kind] += 1
        if report:
            report(kind,**fields)
    s = account()
    if warmup:
        s["count"] = 20  # disable paper allocations throughout pre-training
    paper = Paper(s,event,adaptive,stress)
    prices = []
    for stamp,o,h,l,c in candles(rows):
        paper.quote(stamp,o)
        if len(prices) >= 35:
            paper.enter(prices,stamp,o,stamp)
        pos = s["opened"]
        if pos:
            # Intrabar stop/target fills at their levels. A trail formed by a high
            # may trigger only on a subsequent observation (including the close).
            d = pos["side"]
            stop_move = -.003
            if adaptive and pos["best"] >= .0035:
                stop_move = pos["best"]-.0015
            adverse, favorable = (l,h) if d==1 else (h,l)
            if d*(adverse/pos["entry"]-1) <= stop_move:
                paper.close(stamp+MINUTE-1, pos["entry"]*(1+d*stop_move),
                            "stop" if stop_move<0 else "trail")
            elif d*(favorable/pos["entry"]-1) >= .006:
                paper.close(stamp+MINUTE-1, pos["entry"]*(1+d*.006), "target")
            else:
                paper.quote(stamp+MINUTE-2,favorable)
                paper.quote(stamp+MINUTE-1,c)
        prices.append(c)
    if warmup:
        return s["history"]
    return dict(trades=s["count"],wins=s["wins"],net=round(s["net"],6),
                closed_drawdown=round(s["drawdown"],6),events=dict(counts),
                unfinished=bool(s["opened"]),active_unfinished=bool(s["opened"] and s["opened"]["active"]))


def decode(frame):
    if isinstance(frame,bytes):
        frame = gzip.decompress(frame).decode()
    if frame.strip() == "Ping":
        return None
    payload = json.loads(frame)
    if str(payload.get("code")) != "0":
        raise ValueError("BingX subscription error")
    channel = payload.get("dataType")
    if channel not in (PEPE+"@trade",XRP+"@trade"):
        return []
    out = []
    for r in payload["data"]:
        symbol,price,ts = r["s"],float(r["p"]),int(r["T"])
        if symbol+"@trade" != channel or not 0 < price < math.inf or ts <= 0:
            raise ValueError("Bad market trade")
        out.append((symbol,ts,str(r["t"]),price))
    return sorted(out, key=lambda x:x[1])

def now_ms():
    return time.time_ns()//1_000_000


def seed(warmup=False):
    limit = 1440 if warmup else 80
    with urllib.request.urlopen(REST+"?symbol="+PEPE+"&interval=1m&limit="+str(limit),timeout=15) as f:
        payload = json.load(f)
    if str(payload["code"]) != "0":
        raise ValueError("No price history")
    now = now_ms()
    rows = [r for r in payload["data"] if int(r["time"])+MINUTE <= now]
    bars = candles(rows)
    if len(bars) < 35 or bars[-1][0]+MINUTE != now//MINUTE*MINUTE:
        raise ValueError("Stale PEPE history")
    return bars[-1][0]+MINUTE, [b[-1] for b in bars[-35:]], replay(rows,warmup=True) if warmup else []


def run(seconds=0, path=STATE):
    from concurrent.futures import ThreadPoolExecutor
    from websockets.sync.client import connect
    from websockets.exceptions import WebSocketException
    import fcntl
    lock = path.with_suffix(".lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    state = json.loads(path.read_text()) if path.exists() else account()
    if state["version"] != 2 or state["symbol"] != PEPE:
        raise ValueError("Unknown paper memory")
    def record(event,**fields):
        save(path,state)
        with path.with_suffix(".jsonl").open("a") as out:
            out.write(json.dumps(dict(event=event,**fields),allow_nan=False)+"\n")
        emit(event,**fields)
    paper = Paper(state,record)
    start = time.monotonic()
    def running():
        return not seconds or time.monotonic()-start < seconds
    totals, last, recent, quotes = Counter(), {}, deque(maxlen=1500), {}
    attempts = 0
    def status():
        emit("PAPER", prices=quotes, received=dict(totals), processed=state["count"],
             open="paper" if state["opened"] and state["opened"]["active"] else "no",
             memory=len(state["history"]), net=round(state["net"],5), gaps=state["gaps"],
             XRP="observe only")
    with ThreadPoolExecutor(max_workers=1) as pool:
        while running():
            # Never keep an old price or signal across reconnects.
            first = True
            quotes.clear()
            stamp = 0
            next_fetch = 0
            pending = None
            try:
                with connect(WS,open_timeout=12,close_timeout=2,max_size=2**20) as ws:
                    for symbol in (PEPE,XRP):
                        ws.send(json.dumps(dict(id=str(uuid.uuid4()),reqType="sub",
                                                dataType=symbol+"@trade")))
                    emit("SUBSCRIBED", mode="PEPE paper / XRP watch", previous=len(state["history"]))
                    last_status = time.monotonic()
                    last_data = last_status
                    while running():
                        now = now_ms()
                        minute = now//MINUTE*MINUTE
                        if pending is None and stamp != minute and now >= next_fetch:
                            pending = pool.submit(seed, not state["history"] and not state["last"] and not state["opened"])
                        if pending is not None and pending.done():
                            try:
                                stamp, prices, initial = pending.result()
                                if initial:
                                    state["history"] = initial
                                    record("Mācības no iepriekšējām minūtēm", n=len(initial))
                            except (OSError,ValueError,KeyError,TypeError) as err:
                                emit("NO_ENTRY",error=type(err).__name__)
                                next_fetch = now+10000
                            pending = None
                        if time.monotonic()-last_status >= 20:
                            status()
                            last_status = time.monotonic()
                        if time.monotonic()-last_data > 45:
                            raise TimeoutError("no fresh trades")
                        try:
                            frame = ws.recv(timeout=2)
                        except TimeoutError:
                            continue
                        batch = decode(frame)
                        if batch is None:
                            ws.send("Pong")
                            continue
                        for sym,t,tid,p in batch:
                            if (sym,tid) in recent or not -3000 <= now_ms()-t <= 10000:
                                continue
                            if t < last.get(sym,0):
                                totals["late"] += 1
                                continue
                            recent.append((sym,tid))
                            previous = last.get(sym,t)
                            last[sym],quotes[sym] = t,p
                            totals[sym] += 1
                            attempts = 0
                            last_data = time.monotonic()
                            if sym != PEPE:
                                continue
                            if first or t-previous > 45000:
                                paper.gap(t,p)
                                first = False
                            prior = state["opened"]
                            old_best = prior["best"] if prior else None
                            paper.quote(t,p)
                            if stamp and 0 <= t-stamp <= 20000:
                                paper.enter(prices,stamp,p,t)
                            if prior and state["opened"] and old_best != prior["best"]:
                                save(path,state)
            except (OSError,EOFError,WebSocketException,ValueError,KeyError,TypeError) as exc:
                attempts += 1
                emit("RECONNECT", error=type(exc).__name__)
                if running():
                    time.sleep(min(2**min(attempts,5),30))
    save(path,state)
    status()
    return dict(totals)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds",type=int,default=0,help="stop after N seconds, default continuous")
    parser.add_argument("--replay",type=Path,help="JSON array of completed PEPE minutes")
    args = parser.parse_args()
    if args.replay:
        rows = json.loads(args.replay.read_text())
        for k in (1,2):
            for adaptive in (False,True):
                emit("REPLAY",adaptive=adaptive,cost_factor=k,**replay(rows,adaptive,k))
    else:
        run(args.seconds)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Simulācija apturēta. Biržas orderu nav.")
    except BlockingIOError:
        raise SystemExit("Bots jau darbojas.")
