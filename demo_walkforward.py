"""DEMO-only chronological walk-forward audit. Never places orders.

Usage: python demo_walkforward.py candles.csv
CSV: time,open,high,low,close in chronological order.
The last third is deliberately excluded: no holdout peeking.
"""
import argparse
import csv
import json
from backtest_gold_profit_auto import candle_quality, direction, datetime, timezone, START_BALANCE, BASE_NOTIONAL, MAX_NOTIONAL, GROWTH_STEP, TAKE_PROFIT_NET, STOP_LOSS_NET, DAILY_LOSS_LIMIT, FEE_RATE

# Isolated copy of baseline execution; only candle-close equity tracking added.
def backtest(bars, take_profit=TAKE_PROFIT_NET, stop_loss=STOP_LOSS_NET, return_trades=False, min_ema_gap_pct=0.0, extra_cost_rate=0.0, allowed_side=None, min_range_pct=0.0, rsi_band=20, cooldown_minutes=0.5, max_hold_minutes=None, fresh_signal_only=False):
    if max_hold_minutes is not None and max_hold_minutes <= 0:
        raise ValueError("max_hold_minutes must be positive or None")
    if cooldown_minutes < 0:
        raise ValueError("cooldown_minutes must be nonnegative")
    if not 0 < rsi_band <= 50:
        raise ValueError("rsi_band must be between 0 (exclusive) and 50")
    if min_range_pct < 0 or min_range_pct >= 100:
        raise ValueError("min_range_pct must be between 0 and 100")
    if allowed_side not in (None, 'LONG', 'SHORT'):
        raise ValueError('allowed_side must be LONG, SHORT or None')
    if extra_cost_rate < 0 or extra_cost_rate >= 0.5:
        raise ValueError("extra_cost_rate must be between 0 and 0.5")
    balance = START_BALANCE
    position = None
    trades = []
    pending = None
    previous_signal = None
    last_exit_time = -10**15
    loss_by_day = {}
    equity_peak = balance
    equity_drawdown = 0.0
    peak = balance
    max_drawdown = 0.0
    for i, bar in enumerate(bars):
        ts = int(bar["time"])
        day = datetime.fromtimestamp(ts / 1000, timezone.utc).date().isoformat()
        o, h, l, c = (float(bar[k]) for k in ("open", "high", "low", "close"))
        if min(o, h, l, c) <= 0 or l > min(o, c) or h < max(o, c):
            raise ValueError(f"Invalid OHLC bar at index {i}")
        # Pending signal from the PREVIOUS closed candle.
        if (position is None and pending and (allowed_side is None or pending == allowed_side) and ts - last_exit_time >= cooldown_minutes * 60000
                and loss_by_day.get(day, 0) < DAILY_LOSS_LIMIT):
            steps = max(0, int((balance - START_BALANCE) // GROWTH_STEP))
            notional = min(MAX_NOTIONAL, BASE_NOTIONAL * (1 + 0.1 * steps))
            position = {"side": pending, "entry": o, "qty": notional / o, "entry_time": ts}
        pending = None
        if position is not None:
            sign = 1 if position["side"] == "LONG" else -1
            qty = position["qty"]
            entry = position["entry"]
            # Extra cost models adverse spread/slippage on both sides.
            effective_fee = FEE_RATE + extra_cost_rate
            def pnl(p):
                return (p - entry) * qty * sign - (entry + p) * qty * effective_fee
            # For both TP and SL hit in one candle, prioritize SL.
            stop_hit = pnl(l if sign == 1 else h) <= stop_loss
            target_hit = pnl(h if sign == 1 else l) >= take_profit
            time_exit = (max_hold_minutes is not None and ts - position["entry_time"] >= max_hold_minutes * 60000)
            if stop_hit or target_hit or time_exit:
                threshold = stop_loss if stop_hit else take_profit
                # Solve net PnL = threshold for price.
                exit_price = (threshold + entry * qty * (sign + effective_fee)) / (qty * (sign - effective_fee)) if (stop_hit or target_hit) else c
                # Gap at open is filled at open, not the more favorable threshold.
                if stop_hit and pnl(o) < threshold:
                    exit_price = o
                net = pnl(exit_price)
                balance += net
                gross = (exit_price - entry) * qty * sign
                execution_cost = (entry + exit_price) * qty * effective_fee
                trades.append({"time": ts, "side": position["side"],
                               "entry_time": position["entry_time"],
                               "holding_minutes": round((ts - position["entry_time"]) / 60000, 2),
                               "gross_usdt": round(gross, 4),
                               "cost_usdt": round(execution_cost, 4),
                               "entry": entry, "exit": exit_price,
                               "net": round(net, 4),
                               "reason": "SL" if stop_hit else ("TP" if target_hit else "TIME")})
                if net < 0:
                    loss_by_day[day] = loss_by_day.get(day, 0) - net
                position = None
                last_exit_time = ts
                peak = max(peak, balance)
                max_drawdown = max(max_drawdown, peak - balance)
        equity = balance if position is None else balance + pnl(c)
        equity_peak = max(equity_peak, equity)
        equity_drawdown = max(equity_drawdown, equity_peak - equity)
        # Evaluate every completed candle, including while a position is open.
        window = bars[max(0, i-13):i+1]
        range_pct = 100 * (max(float(x["high"]) for x in window) - min(float(x["low"]) for x in window)) / c
        signal = direction([float(x["close"]) for x in bars[max(0, i-99):i+1]], min_ema_gap_pct=min_ema_gap_pct, rsi_band=rsi_band)
        eligible_signal = signal if range_pct >= min_range_pct else None
        if position is None and (not fresh_signal_only or (eligible_signal is not None and eligible_signal != previous_signal)):
            pending = eligible_signal
        previous_signal = eligible_signal
    unrealized = 0.0
    if position is not None:
        final_close = float(bars[-1]["close"])
        sign = 1 if position["side"] == "LONG" else -1
        qty = position["qty"]
        entry = position["entry"]
        unrealized = (final_close - entry) * qty * sign - (entry + final_close) * qty * (FEE_RATE + extra_cost_rate)
    winners = sum(t["net"] > 0 for t in trades)
    summary = {"trades": len(trades), "wins": winners,
            "win_rate_pct": round(100 * winners / len(trades), 2) if trades else 0,
            "net_usdt": round(balance - START_BALANCE, 2),
            "ending_balance_usdt": round(balance, 2),
            "max_closed_trade_drawdown_usdt": round(max_drawdown, 2),
            "max_close_equity_drawdown_usdt": round(equity_drawdown, 2),
            "open_position_at_end": position is not None,
            "unrealized_pnl_usdt": round(unrealized, 2),
            "equity_including_open_usdt": round(balance + unrealized, 2)}
    return (summary, trades) if return_trades else summary



CANDIDATES = {
    "baseline": {},
    "short_only": {"allowed_side": "SHORT"},
    "long_only": {"allowed_side": "LONG"},
    "fresh_short": {"allowed_side": "SHORT", "fresh_signal_only": True},
}

def run(bars):
    if len(bars) < 300:
        raise ValueError("Need at least 300 candles")
    quality = candle_quality(bars)
    if quality["gaps"] or quality["irregular_intervals"]:
        raise ValueError("Missing or irregular candles: " + str(quality))
    # Use two disjoint training blocks; reserve final third untouched.
    cut1, cut2 = len(bars) // 3, 2 * len(bars) // 3
    output = {"candles": len(bars), "train_a": cut1,
              "train_b": cut2-cut1, "holdout_reserved": len(bars)-cut2,
              "candidates": {}}
    for name, kw in CANDIDATES.items():
        results = []
        for segment in (bars[:cut1], bars[cut1:cut2]):
            stress = []
            for cost in (0.0002, 0.0005):
                s = backtest(segment, take_profit=2.5, stop_loss=-3.0,
                             extra_cost_rate=cost, **kw)
                stress.append({"extra_cost_per_side": cost,
                               "trades": s["trades"],
                               "win_rate_pct": s["win_rate_pct"],
                               "net_including_open_usdt": round(
                                   s["net_usdt"]+s["unrealized_pnl_usdt"], 2),
                               "drawdown_usdt": s["max_closed_trade_drawdown_usdt"],
                               "close_equity_drawdown_usdt": s["max_close_equity_drawdown_usdt"]})
            results.append(stress)
        output["candidates"][name] = results
    output["positive_all_train_stress"] = [
        name for name, blocks in output["candidates"].items()
        if all(test["trades"] >= 10 and test["net_including_open_usdt"] > 0
               for block in blocks for test in block)]
    return output

def main():
    p = argparse.ArgumentParser()
    p.add_argument("csv_path")
    args = p.parse_args()
    with open(args.csv_path, newline="") as f:
        bars = list(csv.DictReader(f))
    print(json.dumps(run(bars), indent=2))

if __name__ == "__main__":
    main()
