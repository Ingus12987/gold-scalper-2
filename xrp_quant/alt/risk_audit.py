"""Independent conservative risk audit; DEMO only."""
import math

def audit(trades, capital=100., margin=20., leverage=20., limit=.10):
    equity = peak = capital
    dd = 0.
    count = 0
    for t in trades:
        if equity < margin or dd >= limit:
            break
        ret, mae = float(t["ret"]), float(t["mae"])
        if not all(map(math.isfinite, (ret, mae))):
            raise ValueError("Nonfinite return")
        low = equity + margin * leverage * min(0., ret, mae)
        dd = max(dd, (peak-low)/peak)
        equity += margin * leverage * ret
        peak = max(peak, equity)
        count += 1
    return dict(net=equity-capital, max_dd=dd, trades=count,
                halted=dd >= limit or equity < margin)

def self_test():
    r = audit([dict(ret=-.06, mae=-.07), dict(ret=.1, mae=0)])
    assert abs(r["net"]+24) < 1e-9
    assert abs(r["max_dd"]-.28) < 1e-9
    assert r["halted"] and r["trades"] == 1
    r = audit([dict(ret=.01, mae=-.005)])
    assert abs(r["net"]-4) < 1e-9
    assert abs(r["max_dd"]-.02) < 1e-9

if __name__ == "__main__":
    self_test()
    print("risk audit regression checks passed")
