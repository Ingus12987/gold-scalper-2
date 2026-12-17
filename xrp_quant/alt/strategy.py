"""Alternative signals (not Deep Pullback), adaptive SL/TP, walk-forward loss filter."""
import numpy as np
import pandas as pd
from engine import MIN_MS, Costs, simulate

def bars(df, minutes):
    k = df.ts // (minutes * MIN_MS)
    g = df.groupby(k).agg(open=("open", "first"), high=("high", "max"), low=("low", "min"),
                          close=("close", "last"), volume=("volume", "sum"), n=("ts", "size"))
    g["close_ts"] = (g.index + 1) * minutes * MIN_MS
    return g[g.n == minutes].reset_index(drop=True)

def features(df, tf):
    b = bars(df, tf)
    prev = b.close.shift()
    tr = pd.concat([b.high - b.low, (b.high - prev).abs(), (b.low - prev).abs()], axis=1).max(axis=1)
    b["atrp"] = tr.rolling(14).mean() / b.close
    vwap = (b.close * b.volume).rolling(48).sum() / b.volume.rolling(48).sum()
    b["z"] = (b.close - vwap) / b.close.rolling(48).std()
    b["vr"] = b.volume / b.volume.rolling(48).median()
    rng = (b.high - b.low).replace(0, np.nan)
    b["clv"] = (b.close - b.low) / rng
    b["lo_n"] = b.low.rolling(24).min().shift()
    b["hi_n"] = b.high.rolling(24).max().shift()
    b["trend"] = b.close.pct_change(96) / (b.atrp * 96 ** 0.5)
    b["sqz"] = b.atrp / b.atrp.rolling(288).median()
    return b

def candidates(b, p):
    """Three independent families. Every column uses only bars closed at close_ts."""
    out = []
    z, vr = p["z"], p["vr"]
    fam = {
        "sweep": ((b.low < b.lo_n) & (b.close > b.lo_n) & (b.clv > 0.6) & (b.vr > vr),
                  (b.high > b.hi_n) & (b.close < b.hi_n) & (b.clv < 0.4) & (b.vr > vr)),
        "exhaust": ((b.z.shift() < -z) & (b.close > b.open) & (b.close > b.close.shift()),
                    (b.z.shift() > z) & (b.close < b.open) & (b.close < b.close.shift())),
        "squeeze": ((b.sqz.shift() < 0.8) & (b.close > b.hi_n) & (b.vr > vr + 0.5),
                    (b.sqz.shift() < 0.8) & (b.close < b.lo_n) & (b.vr > vr + 0.5)),
    }
    ok = b[["atrp", "z", "vr", "trend", "sqz"]].notna().all(axis=1)
    for fi, name in enumerate(p["families"]):
        for side, mask in zip((1, -1), fam[name]):
            for i in np.flatnonzero((mask & ok).values):
                r = b.iloc[i]
                hour = (r.close_ts / 3_600_000) % 24 * 2 * np.pi / 24
                x = [1.0, side * r.z / 3, np.log1p(r.vr), r.atrp * 100, side * r.trend / 3,
                     min(r.sqz, 3), np.sin(hour), np.cos(hour),
                     float(name == "sweep"), float(name == "exhaust")]
                out.append((int(r.close_ts), fi, side, float(r.atrp), np.array(x, float), name))
    out.sort(key=lambda s: (s[0], s[1]))
    return out

def sl_tp(atrp, p, c):
    """Adaptive exits from volatility known at entry. TP floor covers doubled costs."""
    sl = float(np.clip(p["k_sl"] * atrp, 0.004, 0.018))
    cost = 2 * (c.fee + c.slip)
    floor = 2 * cost + 0.25 * (sl + 2 * cost)     # positive at 80% WR with 2x costs
    tp = float(np.clip(p["k_tp"] * atrp, floor, max(floor, 0.015)))
    return sl, tp

class LossFilter:
    """Ridge logistic regression, fitted only on outcomes already closed."""
    def __init__(self, min_n=150, every=25, window=1500, l2=5.0):
        self.min_n, self.every, self.window, self.l2 = min_n, every, window, l2
        self.X, self.y, self.w, self.seen = [], [], None, 0

    def add(self, x, win):
        self.X.append(x); self.y.append(win)

    def prob(self, x):
        if len(self.y) < self.min_n:
            return None
        if self.w is None or len(self.y) - self.seen >= self.every:
            X = np.array(self.X[-self.window:]); y = np.array(self.y[-self.window:], float)
            w = np.zeros(X.shape[1])
            for _ in range(12):                     # Newton steps
                q = 1 / (1 + np.exp(-np.clip(X @ w, -30, 30)))
                g = X.T @ (q - y) + self.l2 * w
                H = (X * (q * (1 - q))[:, None]).T @ X + self.l2 * np.eye(len(w))
                w -= np.linalg.solve(H, g)
            self.w, self.seen = w, len(self.y)
        return float(1 / (1 + np.exp(-np.clip(x @ self.w, -30, 30))))

def run(df, sig, p, costs, stats=None):
    """One position at a time. Every candidate is shadow-tracked for learning."""
    m1 = tuple(df[c].to_numpy() for c in ("ts", "open", "high", "low", "close"))
    model, pending, trades, free_at = LossFilter(), [], [], 0
    for close_ts, _, side, atrp, x, name in sig:
        i = int(np.searchsorted(m1[0], close_ts))          # next 1m open
        why = lambda k: stats is not None and stats.__setitem__((name, side, k), stats.get((name, side, k), 0) + 1)
        why("candidates")
        if i >= len(df) or m1[0][i] != close_ts:
            why("no_next_candle"); continue
        for item in [q for q in pending if q[0] < close_ts]:   # closed strictly before now
            model.add(item[1], item[2]); pending.remove(item)
        sl, tp = sl_tp(atrp, p, Costs())     # design costs stay fixed under stress
        t = simulate(m1, i, side, sl, tp, p["max_hold"], costs)
        if t is None:
            why("segment_end"); continue
        pending.append((t["exit_ts"] + 60_000, x, t["ret"] > 0))
        pr = model.prob(x) if p["p_min"] > 0 else None
        if close_ts < free_at:
            why("rejected_position_open_or_cooldown"); continue
        if pr is not None and pr < p["p_min"]:
            why("rejected_by_logistic_model"); continue
        why("traded")
        trades.append({**t, "family": name})
        free_at = t["exit_ts"] + p["cooldown"] * 60_000
    return trades


def funnel(b, p):
    """Cumulative condition counts per family/side: where signals die."""
    conds = {
        "sweep": [("break_extreme", (b.low < b.lo_n), (b.high > b.hi_n)),
                  ("close_back_inside", (b.close > b.lo_n), (b.close < b.hi_n)),
                  ("close_location", (b.clv > 0.6), (b.clv < 0.4)),
                  ("volume", (b.vr > p["vr"]), (b.vr > p["vr"]))],
        "exhaust": [("vwap_z_extreme", (b.z.shift() < -p["z"]), (b.z.shift() > p["z"])),
                    ("reversal_candle", (b.close > b.open), (b.close < b.open)),
                    ("follow_through", (b.close > b.close.shift()), (b.close < b.close.shift()))],
        "squeeze": [("compressed", (b.sqz.shift() < 0.8), (b.sqz.shift() < 0.8)),
                    ("breakout", (b.close > b.hi_n), (b.close < b.lo_n)),
                    ("volume", (b.vr > p["vr"] + 0.5), (b.vr > p["vr"] + 0.5))],
    }
    ok = b[["atrp", "z", "vr", "trend", "sqz"]].notna().all(axis=1)
    rows = []
    for fam in p["families"]:
        for si, side in enumerate(("LONG", "SHORT")):
            m, row = ok.copy(), {"family": fam, "side": side, "bars": int(ok.sum())}
            for c in conds[fam]:
                m = m & c[1 + si]
                row[c[0]] = int(m.sum())
            rows.append(row)
    return rows
