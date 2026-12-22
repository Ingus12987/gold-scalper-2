"""TRAIN-only comparison of a fixed strategy with the net-USDT AI entry gate.
No order APIs. Shadow outcomes are nonoverlapping and released only after close.
Funding and execution spread/slippage remain engine.Costs assumptions.
"""
import argparse
import json
import math
import numpy as np
from ai_controller import Sample, fit_predict, allow_entry, exit_signal
from engine import Costs, MIN_MS, load, metrics, simulate
from strategy import sl_tp
from strategies20 import features20, signals

NOTIONAL = 400.
P = dict(k_sl=2., k_tp=1.5, max_hold=240, cooldown=15)
NAME = "09_daily_range_break"
TF = 5

def risk_loss(sl, c):
    # Planned risk, with room for stressed execution costs; gaps can exceed it.
    return NOTIONAL * (sl + 2 * (c.fee + c.slip) + c.funding * P["max_hold"] / 480)

def compare(df, sig, c, gated):
    m1 = tuple(df[k].to_numpy() for k in ("ts", "open", "high", "low", "close"))
    if len(df) < 2 or not np.all(np.diff(m1[0]) == MIN_MS):
        raise ValueError("TRAIN timestamps must be continuous 1m UTC")
    if np.any(m1[0] % MIN_MS):
        raise ValueError("Unaligned timestamps")
    rows, trades, pending = [], [], None
    shadow_free = free = 0
    equity = peak = 100.
    halted = False
    rejected = 0
    predictions = 0
    trace = []
    for ts, _, side, atrp, x, _ in sig:
        if pending is not None and pending.closed_ts < ts:
            rows.append(pending); pending = None
        i = int(np.searchsorted(m1[0], ts))
        if i >= len(df) or m1[0][i] != ts or ts < shadow_free:
            continue
        if not np.isfinite(x).all():
            continue
        sl, tp = sl_tp(atrp, P, Costs())
        # Estimate BEFORE simulation; no future outcome enters the entry decision.
        pred = fit_predict(rows[-1500:], ts, side, tuple(x))
        predictions += int(math.isfinite(pred))
        risk = risk_loss(sl, c.stressed())
        ready = not halted and ts >= free
        take = ready and allow_entry(pred if gated else 1., equity, peak, False, risk)
        trace.append((ts, side, pred, take))
        if ready and not take:
            rejected += 1
        t = simulate(m1, i, side, sl, tp, P["max_hold"], c)
        if t is None:
            continue
        # The shadow stream is shared by baseline and AI and never overlaps.
        closed = t["exit_ts"] + MIN_MS
        pending = Sample(ts, closed, side, tuple(x), NOTIONAL * t["ret"])
        shadow_free = closed + P["cooldown"] * MIN_MS
        if not take:
            continue
        # Keep shadow labels identical for both models; enforce account risk on actual trades.
        budget = equity - max(20., .9 * peak)
        # Research-only close-based trailing exit; no intrabar lookahead.
        # Arm after one initial risk unit of favorable movement; trail by one unit.
        best = 0.
        def trailing(b, direction, entry):
            nonlocal best
            move = direction * (m1[4][b] / entry - 1.)
            best = max(best, move)
            hit = best >= sl and best - move >= sl
            # Remaining forecast is not yet trained: do not substitute entry forecast.
            return exit_signal(1., False, hit, False)
        actual = simulate(m1, i, side, sl, tp, P["max_hold"], c,
                          loss_budget=budget, notional=NOTIONAL,
                          exit_on_close=trailing if gated else None)
        if actual is None:
            rejected += 1
            continue
        t = actual
        trades.append(t)
        free = max(shadow_free, t["exit_ts"] + (P["cooldown"] + 1) * MIN_MS)
        low = equity + NOTIONAL * min(0., t["ret"], t["mae"])
        halted = (peak - low) / peak >= .10
        equity += NOTIONAL * t["ret"]
        peak = max(peak, equity)
        halted = halted or equity < 20. or (peak-equity)/peak >= .10
    result = metrics(trades)
    result.update(shadow_closed=len(rows), finite_predictions=predictions,
                  rejected=rejected, halted=halted,
                  long_count=sum(t["side"] == 1 for t in trades),
                  long_net=sum(NOTIONAL*t["ret"] for t in trades if t["side"] == 1),
                  short_count=sum(t["side"] == -1 for t in trades),
                  short_net=sum(NOTIONAL*t["ret"] for t in trades if t["side"] == -1))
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

def main(path):
    df = load(path, "train")
    sig = signals(features20(df, TF), NAME)
    report = dict(stage="TRAIN only", strategy=NAME, tf=TF, config=P,
                  candles=len(df), candidate_count=len(sig),
                  cost_note="engine.Costs: fixed funding assumption; combined half-spread/slippage",
                  ai_exit_note="experimental close-based trailing; remaining-net model not integrated")
    for tag,c in (("normal",Costs()),("stress",Costs().stressed())):
        for gate in (False,True):
            result = compare(df,sig,c,gate)[0]
            if not math.isfinite(result["pf"]):
                result["pf"] = None  # undefined/infinite when there are no losing trades
            report[tag+("_ai" if gate else "_baseline")] = result
    print(json.dumps(report,indent=2,allow_nan=False))

if __name__ == "__main__":
    a=argparse.ArgumentParser()
    a.add_argument("--data")
    a.add_argument("--self-test",action="store_true")
    args=a.parse_args()
    if args.self_test:
        self_test()
    if args.data:
        main(args.data)

