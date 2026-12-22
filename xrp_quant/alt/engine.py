"""Data loading, TRAIN split, execution simulator, metrics. DEMO research only."""
from dataclasses import dataclass
import numpy as np
import pandas as pd

MIN_MS = 60_000
SPLITS = {"train": (0.0, 0.6), "validation": (0.6, 0.8), "holdout": (0.8, 1.0)}

@dataclass(frozen=True)
class Costs:
    fee: float = 0.0005        # taker, per side
    slip: float = 0.0003       # slippage + half spread, per side
    funding: float = 0.0001    # per 8h, always treated as a cost
    def stressed(self):
        return Costs(self.fee * 2, self.slip * 2, self.funding * 2)

def load(path, stage="train"):
    """Returns ONLY the requested time segment; later data never reaches the caller."""
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    t = next(c for c in ("timestamp", "open_time", "time", "datetime", "date") if c in df.columns)
    if np.issubdtype(df[t].dtype, np.number):
        ts = df[t].astype("int64")
        if ts.iloc[0] < 10**11:
            ts = ts * 1000
    else:
        ts = (pd.to_datetime(df[t], utc=True) - pd.Timestamp(0, tz="UTC")) // pd.Timedelta("1ms")
    df = df.assign(ts=ts)[["ts", "open", "high", "low", "close", "volume"]]
    df = df.sort_values("ts").reset_index(drop=True)
    a, b = SPLITS[stage]
    segment = df.iloc[int(len(df) * a):int(len(df) * b)].reset_index(drop=True)
    # Validate prices only inside the selected partition; no later OHLCV inspection.
    bad = (segment.high < segment[["open", "close", "low"]].max(axis=1)) | (segment.low > segment[["open", "close"]].min(axis=1))
    if bad.any() or segment.isna().any().any():
        raise ValueError("Broken OHLCV in requested segment")
    # Fail closed: bar-count horizons require contiguous UTC minute opens.
    if segment.empty or (segment.ts % MIN_MS != 0).any():
        raise ValueError("Empty segment or unaligned UTC minute timestamps")
    if (segment.ts.diff().iloc[1:] != MIN_MS).any():
        raise ValueError("Non-contiguous 1m candles in requested segment")
    if not np.isfinite(segment[["open", "high", "low", "close", "volume"]].to_numpy()).all():
        raise ValueError("Non-finite OHLCV in requested segment")
    if (segment[["open", "high", "low", "close"]] <= 0).any().any() or (segment.volume < 0).any():
        raise ValueError("Invalid price or volume in requested segment")
    return segment

def simulate(m1, i, side, sl, tp, max_hold, c, *, loss_budget=None, notional=400.0, exit_on_close=None):
    """Entry at open of 1m bar i. SL wins if both touched in one bar. Returns dict or None."""
    ts, o, h, l, cl = m1
    end = i + max_hold
    if end >= len(o):
        return None                      # no truncated trades at the end of a segment
    if side not in (-1, 1) or i < 0 or max_hold < 1:
        raise ValueError("Invalid simulation direction or horizon")
    if not np.isfinite([sl, tp, c.fee, c.slip, c.funding]).all() or min(sl, tp) <= 0 or max(sl, tp) >= 1 or min(c.fee, c.slip, c.funding) < 0 or c.slip >= 1 or c.fee >= 1:
        raise ValueError("Invalid simulation risk or cost parameters")
    entry = o[i] * (1 + side * c.slip)
    stop, take = entry * (1 - side * sl), entry * (1 + side * tp)
    # Optional remaining account risk budget, including estimated exit costs.
    # Gap losses can exceed this budget; never claim a guaranteed cap.
    if loss_budget is not None:
        if not np.isfinite([loss_budget, notional]).all() or loss_budget <= 0 or notional <= 0:
            raise ValueError("Invalid account risk budget")
        funding_bound = c.funding * max_hold / 480
        ratio = (side + c.fee + funding_bound - loss_budget / notional) / (side - c.fee)
        risk_stop = entry * ratio / (1 - side * c.slip)
        if side * (o[i] - risk_stop) <= 0:
            return None
        stop = max(stop, risk_stop) if side == 1 else min(stop, risk_stop)
    adverse = l[i:end] if side == 1 else h[i:end]
    favour = h[i:end] if side == 1 else l[i:end]
    hit_s = np.flatnonzero(side * (adverse - stop) <= 0)
    hit_t = np.flatnonzero(side * (favour - take) >= 0)
    ks = hit_s[0] if hit_s.size else max_hold
    kt = hit_t[0] if hit_t.size else max_hold
    if ks == max_hold and kt == max_hold:
        j, raw, why = end, o[end], "time"
        k = max_hold - 1
    elif ks <= kt:
        k, why = ks, "sl"
        j = i + k
        raw = min(stop, o[j]) if side == 1 else max(stop, o[j])   # gap through stop
    else:
        k, why = kt, "tp"
        j, raw = i + k, take             # conservative: no positive gap bonus
    # A close-based decision can execute only at the following open.
    # At the next open, a pending signal precedes intrabar price moves.
    # A stop already crossed at that open retains its stop classification.
    if exit_on_close is not None:
        for b in range(i, j):
            if exit_on_close(b, side, entry):
                nxt = b + 1
                if nxt <= j and not (nxt == j and why == "sl" and side * (o[nxt] - stop) <= 0):
                    j, raw, why, k = nxt, o[nxt], "signal", b - i
                break
    exit_px = raw * (1 - side * c.slip)
    hours = (ts[j] - ts[i]) / 3_600_000
    ret = side * (exit_px - entry) / entry - c.fee * (1 + exit_px / entry) - c.funding * hours / 8
    worst_price = adverse[:k + 1].min() if side == 1 else adverse[:k + 1].max()
    # Stop exits at the open must not include subsequent intrabar extremes.
    if why == "sl" and side * (o[j] - stop) <= 0:
        prior = adverse[:k]
        worst_price = min(raw, prior.min()) if side == 1 and prior.size else max(raw, prior.max()) if side == -1 and prior.size else raw
    # Time exit occurs at next open; include adverse gap at that open.
    if why in ("time", "signal"):
        worst_price = min(worst_price, raw) if side == 1 else max(worst_price, raw)
    worst = min(side * (worst_price - entry), 0) / entry
    # Conservative liquidation-equivalent mark, including both execution legs.
    adverse_mark = entry * (1 + side * worst)
    adverse_exit = adverse_mark * (1 - side * c.slip)
    mae_net = side * (adverse_exit - entry) / entry - c.fee * (1 + adverse_exit / entry) - c.funding * hours / 8
    # Do not clip adverse gaps to the intended stop.
    return {"entry_i": i, "exit_i": j, "entry_ts": int(ts[i]), "exit_ts": int(ts[j]),
            "side": side, "sl": sl, "tp": tp, "ret": float(ret),
            "mae": float(min(0.0, mae_net, ret)), "why": why}

def metrics(trades, capital=100.0, margin=20.0, lev=20.0):
    notional = margin * lev
    eq = peak = capital
    dd = 0.0
    pnl = []
    for t in trades:
        if eq < margin or dd >= .10:
            break
        low = eq + notional * min(0., t["mae"], t["ret"])
        dd = max(dd, (peak - low) / peak)
        p = notional * t["ret"]
        eq += p
        peak = max(peak, eq)
        dd = max(dd, (peak - eq) / peak)
        pnl.append(p)
    n = len(pnl)
    gp = sum(p for p in pnl if p > 0)
    gl = -sum(p for p in pnl if p < 0)
    w = sum(p > 0 for p in pnl)
    z, ph = 1.96, w / n if n else 0.0
    lb = (ph + z*z/(2*n) - z*((ph*(1-ph) + z*z/(4*n))/n) ** 0.5) / (1 + z*z/n) if n else 0.0
    return {"trades": n, "win_rate": ph, "wr_ci_low": lb, "net": eq - capital,
            "pf": gp / gl if gl else (float("inf") if gp else 0.0), "max_dd": dd}
