"""XRP 5m TRAIN only. Compare the same entry opportunities with and without AI.
The archive prefix is pinned. No validation, holdout, exchange keys or orders.
"""
import argparse
from collections import Counter, defaultdict, deque
import hashlib
import io
import itertools
import json
import math
from pathlib import Path
import urllib.request

import numpy as np
import pandas as pd

from ai_controller import Sample, fit_predict, allow_entry, exit_signal
from engine import Costs, MIN_MS, metrics, simulate
from settled_funding import Settlements
from strategy import sl_tp
from strategies20 import features20, signals

NOTIONAL = 400.
P = dict(k_sl=2., k_tp=1.5, max_hold=240, cooldown=15)
NAME = "09_daily_range_break"
TF = 5
N_TRAIN = 316483
TRAIN_SHA = "d3c60cf093db282b1ced49e3e2fafd6b3e60dcd62cef833e359c4a9a26418356"
FUNDING = "https://open-api.bingx.com/openApi/swap/v2/quote/fundingRate"


def load_train(path):
    # The pinned 60% prefix is identical for a full archive or a TRAIN-only copy.
    with open(path, "rb") as f:
        data = b"".join(itertools.islice(f, N_TRAIN + 1))
    if hashlib.sha256(data).hexdigest() != TRAIN_SHA:
        raise ValueError("Wrong historical TRAIN prefix")
    return pd.read_csv(io.BytesIO(data)).rename(columns={"time": "ts"})


def funding(df, path):
    first, last = int(df.ts.iloc[0]), int(df.ts.iloc[-1])
    if path:
        raw = Path(path).read_bytes()
    else:
        with urllib.request.urlopen(f"{FUNDING}?symbol=XRP-USDT&startTime={first}&endTime={last}&limit=1000",
                                    timeout=25) as response:
            raw = response.read()
    payload = json.loads(raw)
    if str(payload.get("code")) != "0":
        raise ValueError("No funding data. No fallback to estimated funding.")
    return Settlements(payload["data"], first, last), hashlib.sha256(raw).hexdigest()


def risk_loss(sl, c):
    # Pre-set 3 bp reserve for one settlement in <=4h. No future rates in risk decisions.
    return NOTIONAL * (sl + 2 * (c.fee + c.slip) + c.funding * P["max_hold"] / 480)


def settle(t, m1, c, book, stress):
    if t is None or book is None:
        return t
    entry = m1[1][t["entry_i"]] * (1 + t["side"] * c.slip)
    amount = book.cost(t["entry_ts"], t["exit_ts"], t["side"], NOTIONAL / entry, stress)
    old = c.funding * (t["exit_ts"] - t["entry_ts"]) / (480 * MIN_MS)
    # Replace the engine proxy. Funding credits cannot hide intratrade drawdown.
    t["ret"] += old - amount / NOTIONAL
    t["mae"] = min(0., t["ret"], t["mae"] + old - max(0., amount) / NOTIONAL)
    t["funding_usdt"] = amount
    return t


class ExitMemory:
    """One vote per completed shadow trade per state, not one vote per tick."""
    def __init__(self):
        self.by_state = defaultdict(lambda: deque(maxlen=80))

    def observe(self, trade, states):
        for state, net_now in states.items():
            self.by_state[state].append(trade["ret"] * NOTIONAL - net_now)

    def estimate(self, state):
        history = self.by_state.get(state, ())
        if len(history) < 20:
            return None
        return float(np.mean(history) - np.std(history, ddof=1) / math.sqrt(len(history)))


def mark(m1, i, b, side, entry, sl, c, book, stress):
    ts, _, _, _, closes = m1
    price = closes[b]
    move = side * (price / entry - 1.)
    momentum = side * (price / closes[max(i, b - 3)] - 1.)
    state = (side, int(move >= 0), int(momentum < 0), int(b-i >= 10))
    # Approximation at the decision close. Fills still occur at next open.
    ratio = price * (1 - side * c.slip) / entry
    net = NOTIONAL * (side * (ratio - 1) - c.fee * (1 + ratio))
    if book is not None:
        net -= book.cost(int(ts[i]), int(ts[b]), side, NOTIONAL / entry, stress)
    else:
        net -= NOTIONAL * c.funding * (b-i) / 480
    weak = b-i >= 3 and momentum < -0.5 * sl and move < 0
    return state, net, move, weak

def compare(df, sig, c, gated, book=None, stress=False):
    m1 = tuple(df[k].to_numpy() for k in ("ts", "open", "high", "low", "close"))
    if len(df) < 2 or not np.all(np.diff(m1[0]) == MIN_MS) or np.any(m1[0] % MIN_MS):
        raise ValueError("TRAIN timestamps must be continuous 1m UTC")
    rows, trades, pending = [], [], None
    shadow_free = free = 0
    equity = peak = 100.
    halted = False
    reasons, exits = Counter(), Counter()
    trace, memory = [], ExitMemory()
    forecasts = predictions = probes = 0
    changes = static_net = 0.
    for ts, _, side, atrp, x, _ in sig:
        if pending is not None and pending[0].closed_ts < ts:
            rows.append(pending[0])
            memory.observe(*pending[1:])
            pending = None
        i = int(np.searchsorted(m1[0], ts))
        if i >= len(df) or m1[0][i] != ts or ts < shadow_free:
            continue
        if not np.isfinite(x).all():
            continue
        sl, tp = sl_tp(atrp, P, Costs())
        pred = fit_predict(rows[-1500:], ts, side, tuple(x)) if gated else 1.
        predictions += int(gated and math.isfinite(pred))
        risk = risk_loss(sl, c.stressed())
        ready = not halted and ts >= free
        take = ready and allow_entry(pred, equity, peak, False, risk)
        trace.append((ts, side, pred, take))
        if not take:
            reasons["halt_or_cooldown" if not ready else
                    "warmup" if not math.isfinite(pred) else
                    "forecast_below_1" if pred < 1 else "risk"] += 1
        shadow = settle(simulate(m1, i, side, sl, tp, P["max_hold"], c),
                        m1, c, book, stress)
        if shadow is None:
            continue
        closed = shadow["exit_ts"] + MIN_MS
        shadow_free = closed + P["cooldown"] * MIN_MS

        # No current-trade labels in memory. Compare exits even on skipped
        # opportunities in a separate diagnostic that cannot affect the account.
        states = {}
        entry = m1[1][i] * (1 + side * c.slip)
        if gated:
            for b in range(i, shadow["exit_i"]):
                state, net_now, _, _ = mark(m1, i, b, side, entry, sl, c, book, stress)
                states.setdefault(state, net_now)
        best = 0.
        cause = None
        def decide(b, direction, price):
            nonlocal best, cause, forecasts
            state, _, move, weak = mark(m1, i, b, direction, price, sl, c, book, stress)
            best = max(best, move)
            trail = best >= sl and best - move >= sl
            remaining = memory.estimate(state)
            forecasts += int(remaining is not None)
            if remaining is None:
                close = trail or weak
            else:
                close = exit_signal(remaining, weak, trail, False)
            if close:
                cause = "trail" if trail else "weak_trend" if weak else "remaining_net"
            return close

        outcome = shadow
        if gated:
            probe = settle(simulate(m1, i, side, sl, tp, P["max_hold"], c,
                                    exit_on_close=decide), m1, c, book, stress)
            changes += NOTIONAL * (probe["ret"] - shadow["ret"])
            static_net += NOTIONAL * shadow["ret"]
            probes += int(probe["why"] == "signal")
            outcome = probe
        # Entry labels reflect the policy's own exits. For exit learning use
        # the counterfactual of holding to the original SL, TP or time limit.
        # Release both labels only once that later outcome is observable.
        pending = (Sample(ts, closed, side, tuple(x), NOTIONAL * outcome["ret"]), shadow, states)
        if not take:
            continue
        best, cause = 0., None
        budget = equity - max(20., .9 * peak)
        t = settle(simulate(m1, i, side, sl, tp, P["max_hold"], c,
                            loss_budget=budget, notional=NOTIONAL,
                            exit_on_close=decide if gated else None), m1, c, book, stress)
        if t is None:
            reasons["risk_stop"] += 1
            continue
        pending = (Sample(ts, closed, side, tuple(x), NOTIONAL * t["ret"]), shadow, states)
        exits[cause if t["why"] == "signal" else t["why"]] += 1
        trades.append(t)
        free = max(shadow_free, t["exit_ts"] + (P["cooldown"] + 1) * MIN_MS)
        low = equity + NOTIONAL * min(0., t["ret"], t["mae"])
        halted = (peak - low) / peak >= .10
        equity += NOTIONAL * t["ret"]
        peak = max(peak, equity)
        halted = halted or equity < 20. or (peak-equity)/peak >= .10
    result = metrics(trades)
    result.update(shadow_closed=len(rows), finite_predictions=predictions,
                  best_forecast_usdt=max((p for _,_,p,_ in trace if gated and math.isfinite(p)),default=None),
                  rejections=dict(reasons), halted=halted, exits=dict(exits),
                  funding_cost_usdt=sum(t.get("funding_usdt",0.) for t in trades),
                  long_count=sum(t["side"] == 1 for t in trades),
                  long_net=sum(NOTIONAL*t["ret"] for t in trades if t["side"] == 1),
                  short_count=sum(t["side"] == -1 for t in trades),
                  short_net=sum(NOTIONAL*t["ret"] for t in trades if t["side"] == -1))
    if gated:
        result["shadow_exit_diagnostic_only"] = dict(early_exits=probes, forecast_calls=forecasts,
                                                     static_net_usdt=static_net, dynamic_net_usdt=static_net+changes,
                                                     difference_vs_static_usdt=changes)
    return result, trace

def self_test():
    from test_engine import synth
    from ai_controller import test_future_labels_excluded, test_frozen_model, test_risk_and_exit
    test_future_labels_excluded(); test_frozen_model(); test_risk_and_exit()
    df = synth(20_000)
    def sig_for(d):
        return [(int(t), 0, 1 if k % 2 else -1, .003, np.array([1., k % 3]), NAME)
                for k, t in enumerate(d.ts.iloc[1::30])]
    cut = df.iloc[:15_000]
    _, full = compare(df, sig_for(df), Costs(), True)
    _, part = compare(cut, sig_for(cut), Costs(), True)
    # Exclude incomplete end-of-segment trades.
    limit = cut.ts.iloc[-1] - (P["max_hold"]+2)*MIN_MS
    assert [t for t in full if t[0]<limit] == [t for t in part if t[0]<limit]
    assert risk_loss(.01, Costs().stressed()) > risk_loss(.01, Costs())
    try:
        compare(df.drop(index=5), [], Costs(), True)
    except ValueError:
        pass
    else:
        raise AssertionError("Gap accepted")
    print("6 regression checks passed (including 3 controller tests)")

def main(path, funding_path=None):
    df = load_train(path)
    book, fund_hash = funding(df, funding_path)
    sig = signals(features20(df, TF), NAME)
    report = dict(stage="TRAIN only", strategy=NAME, tf=TF, config=P,
                  candles=len(df), candidate_count=len(sig), train_sha256=TRAIN_SHA,
                  utc=[str(pd.to_datetime(t, unit="ms", utc=True)) for t in (df.ts.iloc[0],df.ts.iloc[-1])],
                  funding_records=len(book.rows), funding_sha256=fund_hash,
                  cost_note="Estimated fee 5 bp and half-spread + slippage 3 bp per side. Signed BingX funding on (entry,exit]; stress doubles debits and trading costs, removes credits.",
                  risk_note="Fixed 3 bp funding reserve for max 4h; stop gaps can exceed limits.",
                  promotion="disabled: TRAIN research only")
    for tag,c in (("normal",Costs(funding=.0006)),("stress",Costs(funding=.0006).stressed())):
        for gate in (False,True):
            result = compare(df,sig,c,gate,book,tag=="stress")[0]
            if not math.isfinite(result["pf"]):
                result["pf"] = None
            report[tag+("_ai" if gate else "_baseline")] = result
    print(json.dumps(report,indent=2,allow_nan=False))

if __name__ == "__main__":
    a=argparse.ArgumentParser()
    a.add_argument("--data")
    a.add_argument("--funding")
    a.add_argument("--self-test",action="store_true")
    args=a.parse_args()
    if args.self_test:
        self_test()
    if args.data:
        main(args.data,args.funding)
