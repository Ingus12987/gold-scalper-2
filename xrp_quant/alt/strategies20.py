"""20 structurally different signal generators. Each uses only bars closed at close_ts.
Returns (long_mask, short_mask). Entry is always the NEXT 1m open (see strategy.run)."""
import numpy as np
import pandas as pd
from strategy import features

ema = lambda s, n: s.ewm(span=n, adjust=False).mean()

def rsi(c, n):
    d = c.diff()
    up, dn = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean(), (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))

def features20(df, tf):
    b = features(df, tf)
    c, h, l, o = b.close, b.high, b.low, b.open
    b["atr"] = b.atrp * c
    for n in (9, 20, 21, 50, 100):
        b[f"e{n}"] = ema(c, n)
    b["rsi7"] = rsi(c, 7)
    m, sd = c.rolling(20).mean(), c.rolling(20).std()
    b["bbu"], b["bbl"] = m + 2 * sd, m - 2 * sd
    b["dh48"], b["dl48"] = h.rolling(48).max().shift(), l.rolling(48).min().shift()
    b["dh288"], b["dl288"] = h.rolling(288).max().shift(), l.rolling(288).min().shift()
    macd = ema(c, 12) - ema(c, 26)
    b["mh"] = macd - ema(macd, 9)
    lo14, hi14 = l.rolling(14).min(), h.rolling(14).max()
    b["stk"] = 100 * (c - lo14) / (hi14 - lo14).replace(0, np.nan)
    rng = (h - l).replace(0, np.nan)
    b["lw"], b["uw"] = (np.minimum(o, c) - l) / rng, (h - np.maximum(o, c)) / rng
    return b

def S(b):
    c, o, h, l, sh = b.close, b.open, b.high, b.low, lambda s, k=1: s.shift(k)
    up, dn = c > o, c < o
    x = {}
    x["01_sweep_reclaim"] = ((l < b.lo_n) & (c > b.lo_n) & (b.clv > .6) & (b.vr > 1.2),
                             (h > b.hi_n) & (c < b.hi_n) & (b.clv < .4) & (b.vr > 1.2))
    x["02_vwap_exhaust"] = ((sh(b.z) < -2) & up & (c > sh(c)), (sh(b.z) > 2) & dn & (c < sh(c)))
    x["03_squeeze_break"] = ((sh(b.sqz) < .8) & (c > b.hi_n) & (b.vr > 1.5), (sh(b.sqz) < .8) & (c < b.lo_n) & (b.vr > 1.5))
    x["04_rsi7_reversal"] = ((sh(b.rsi7) < 15) & (b.rsi7 > sh(b.rsi7)), (sh(b.rsi7) > 85) & (b.rsi7 < sh(b.rsi7)))
    x["05_bollinger_reclaim"] = ((sh(c) < sh(b.bbl)) & (c > b.bbl), (sh(c) > sh(b.bbu)) & (c < b.bbu))
    x["06_donchian48_break"] = (c > b.dh48, c < b.dl48)
    x["07_ema_cross_trend"] = ((b.e9 > b.e21) & (sh(b.e9) <= sh(b.e21)) & (b.e21 > b.e100),
                              (b.e9 < b.e21) & (sh(b.e9) >= sh(b.e21)) & (b.e21 < b.e100))
    x["08_ema21_pullback"] = ((b.e21 > b.e100) & (l <= b.e21) & (c > b.e21) & (b.clv > .5),
                              (b.e21 < b.e100) & (h >= b.e21) & (c < b.e21) & (b.clv < .5))
    x["09_daily_range_break"] = (c > b.dh288, c < b.dl288)
    x["10_volume_capitulation"] = ((b.vr > 3) & (b.clv < .2), (b.vr > 3) & (b.clv > .8))
    ib = (sh(h) < sh(h, 2)) & (sh(l) > sh(l, 2))
    x["11_inside_bar_break"] = (ib & (c > sh(h)), ib & (c < sh(l)))
    x["12_engulf_at_extreme"] = (up & (sh(c) < sh(o)) & (o <= sh(c)) & (c >= sh(o)) & (l <= b.lo_n * 1.001),
                                 dn & (sh(c) > sh(o)) & (o >= sh(c)) & (c <= sh(o)) & (h >= b.hi_n * .999))
    x["13_momentum3"] = ((c > sh(c)) & (sh(c) > sh(c, 2)) & (sh(c, 2) > sh(c, 3)) & (b.vr > sh(b.vr)) & (b.trend > 0),
                         (c < sh(c)) & (sh(c) < sh(c, 2)) & (sh(c, 2) < sh(c, 3)) & (b.vr > sh(b.vr)) & (b.trend < 0))
    zmin, zmax = b.z.rolling(12).min(), b.z.rolling(12).max()
    x["14_vwap_reclaim"] = ((sh(b.z) < 0) & (b.z >= 0) & (zmin < -1.5), (sh(b.z) > 0) & (b.z <= 0) & (zmax > 1.5))
    x["15_macd_zero_trend"] = ((b.mh > 0) & (sh(b.mh) <= 0) & (b.e50 > sh(b.e50)), (b.mh < 0) & (sh(b.mh) >= 0) & (b.e50 < sh(b.e50)))
    x["16_keltner_fade"] = ((sh(c) < sh(b.e20) - 2 * sh(b.atr)) & up, (sh(c) > sh(b.e20) + 2 * sh(b.atr)) & dn)
    x["17_wick_rejection"] = ((b.lw > .6) & (l <= b.lo_n), (b.uw > .6) & (h >= b.hi_n))
    big = (h - l) > 3 * sh(b.atr)
    x["18_bigbar_fade"] = (big & dn, big & up)
    x["19_stoch_cross"] = ((sh(b.stk) < 20) & (b.stk >= 20), (sh(b.stk) > 80) & (b.stk <= 80))
    x["20_ema50_cross_strength"] = ((c > b.e50) & (sh(c) <= sh(b.e50)) & (b.trend > .5),
                                    (c < b.e50) & (sh(c) >= sh(b.e50)) & (b.trend < -.5))
    return x

NAMES = sorted(S(pd.DataFrame({k: [1.0, 2.0, 3.0, 4.0] for k in
        "close open high low clv lo_n hi_n vr z sqz rsi7 bbl bbu e9 e21 e100 e20 e50 atr trend mh stk lw uw dh48 dl48 dh288 dl288".split()})))

def signals(b, name):
    ok = b[["atrp", "z", "vr", "trend", "sqz"]].notna().all(axis=1)
    out = []
    for side, mask in zip((1, -1), S(b)[name]):
        for i in np.flatnonzero((mask.fillna(False) & ok).values):
            r = b.iloc[i]
            hr = (r.close_ts / 3_600_000) % 24 * 2 * np.pi / 24
            x = np.array([1.0, side * r.z / 3, np.log1p(r.vr), r.atrp * 100, side * r.trend / 3,
                          min(r.sqz, 3), np.sin(hr), np.cos(hr)])
            out.append((int(r.close_ts), 0, side, float(r.atrp), x, name))
    out.sort(key=lambda s: s[0])
    return out
