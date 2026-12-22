import numpy as np, pandas as pd
from engine import Costs, metrics, simulate
from strategy import candidates, features, run

def synth(n=60_000, seed=1):
    r = np.random.default_rng(seed)
    c = 0.5 * np.exp(np.cumsum(r.normal(0, 0.0015, n)))
    o = np.r_[c[0], c[:-1]]
    h = np.maximum(o, c) * (1 + np.abs(r.normal(0, 0.0007, n)))
    l = np.minimum(o, c) * (1 - np.abs(r.normal(0, 0.0007, n)))
    return pd.DataFrame(dict(ts=1_700_000_100_000 // 900_000 * 900_000 + np.arange(n) * 60_000,
                             open=o, high=h, low=l, close=c, volume=r.lognormal(8, 1, n)))

P = dict(tf=5, families=["sweep", "exhaust", "squeeze"], z=1.5, vr=1.0, k_sl=3.0,
         k_tp=1.5, max_hold=240, cooldown=15, p_min=0.6)

def test_stop_first_and_costs():
    n = 10
    ts = np.arange(n) * 60_000
    o = np.full(n, 100.0); h = o.copy(); l = o.copy()
    h[1], l[1] = 102, 98
    t = simulate((ts, o, h, l, o), 0, 1, .01, .01, 5, Costs(0, 0, 0))
    assert t["why"] == "sl" and abs(t["ret"] + .01) < 1e-12
    assert abs(metrics([t])["net"] + 4.0) < 1e-9

def test_no_lookahead():
    df = synth()
    full = run(df, candidates(features(df, 5), P), P, Costs())
    cut = df.iloc[:40_000]
    part = run(cut, candidates(features(cut, 5), P), P, Costs())
    limit = cut.ts.iloc[-1] - 300 * 60_000
    key = lambda tr: [(t["entry_ts"], t["side"], round(t["ret"], 10)) for t in tr if t["entry_ts"] < limit]
    assert key(full) == key(part) and len(part) > 20

def test_20_strategies_no_lookahead():
    from strategies20 import NAMES, features20, signals
    df = synth(50_000, 3)
    cut = df.iloc[:30_000]
    lim = cut.ts.iloc[-1] - 3 * 3_600_000
    bf, bc = features20(df, 5), features20(cut, 5)
    for n in NAMES:
        a = [(s[0], s[2]) for s in signals(bf, n) if s[0] < lim]
        c = [(s[0], s[2]) for s in signals(bc, n) if s[0] < lim]
        assert a == c, n


def test_pending_exit_precedes_next_bar_intrabar_stop():
    for side in (1, -1):
        ts = np.arange(6) * 60_000
        o = np.full(6, 100.0)
        h, l = o.copy(), o.copy()
        h[1], l[1] = 103., 97.
        t = simulate((ts, o, h, l, o), 0, side, .02, .02, 4,
                     Costs(0, 0, 0), exit_on_close=lambda b, s, e: b == 0)
        assert t["why"] == "signal" and t["exit_i"] == 1
        assert abs(t["ret"]) < 1e-12 and abs(t["mae"]) < 1e-12


def test_pending_exit_preserves_gap_stop():
    for side in (1, -1):
        ts = np.arange(6) * 60_000
        o = np.full(6, 100.0)
        o[1] = 100. - side * 3.
        t = simulate((ts, o, o.copy(), o.copy(), o), 0, side, .02, .02, 4,
                     Costs(0, 0, 0), exit_on_close=lambda b, s, e: b == 0)
        assert t["why"] == "sl" and t["exit_i"] == 1
        assert abs(t["ret"] + .03) < 1e-12
