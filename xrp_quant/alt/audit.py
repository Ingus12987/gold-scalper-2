"""Recheck an existing trade log. CSV columns: side(LONG/SHORT), entry, exit, pnl(net USDT)."""
import sys
import pandas as pd

FEE, NOTIONAL = 0.0005, 400.0
t = pd.read_csv(sys.argv[1])
s = t.side.str.upper().map({"LONG": 1, "SHORT": -1})
calc = NOTIONAL * (s * (t.exit - t.entry) / t.entry - FEE * (1 + t.exit / t.entry))
eq = 100 + t.pnl.cumsum()
peak = eq.cummax().clip(lower=100)
gl = -t.pnl[t.pnl < 0].sum()
print("trades", len(t), "win_rate", (t.pnl > 0).mean(), "net", t.pnl.sum())
print("PF", t.pnl[t.pnl > 0].sum() / gl if gl else "inf", "closed_DD", ((peak - eq) / peak).max())
print("max |logged - recalculated (fees only)| USDT:", (t.pnl - calc).abs().max())
