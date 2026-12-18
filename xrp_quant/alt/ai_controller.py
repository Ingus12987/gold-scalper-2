"""DEMO research only. Labels are realized net USDT, never gross returns."""
from dataclasses import dataclass
import math
import numpy as np

@dataclass(frozen=True)
class Sample:
    signal_ts: int
    closed_ts: int
    side: int
    features: tuple
    net_usdt: float

def fit_predict(samples, ts, side, features, min_samples=50):
    """Expanding window ridge; conservative residual haircut, not a calibrated CI."""
    rows = [s for s in samples if s.signal_ts < s.closed_ts < ts and s.side == side]
    if len(rows) < min_samples:
        return -math.inf
    x = np.asarray([s.features for s in rows], dtype=float)
    y = np.asarray([s.net_usdt for s in rows], dtype=float)
    q = np.asarray(features, dtype=float)
    if not (np.isfinite(x).all() and np.isfinite(y).all() and np.isfinite(q).all()):
        return -math.inf
    mu, sd = x.mean(axis=0), np.maximum(x.std(axis=0), 1e-8)
    a = np.column_stack((np.ones(len(x)), (x-mu)/sd))
    penalty = np.eye(a.shape[1])*10
    penalty[0,0] = 0
    beta = np.linalg.solve(a.T@a+penalty, a.T@y)
    return float(np.r_[1., (q-mu)/sd]@beta - np.std(y-a@beta))

def allow_entry(prediction, equity, peak, position_open, worst_loss):
    return (math.isfinite(prediction) and prediction >= 1 and
            not position_open and peak > 0 and equity >= 20 and
            math.isfinite(worst_loss) and worst_loss >= 0 and
            equity-worst_loss >= max(20, .9*peak))

def exit_signal(remaining_net, trend_weak, trailing_hit, hard_limit):
    return bool(hard_limit or trailing_hit or
                not math.isfinite(remaining_net) or remaining_net <= 0 or trend_weak)

def test_future_labels_excluded():
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(60)]
    p = fit_predict(rows, 100, 1, (20.,))
    assert p == fit_predict(rows+[Sample(1,101,1,(20.,),-1000.)],100,1,(20.,))
    assert p > 1

def test_risk_and_exit():
    assert allow_entry(1.1,100,100,False,2)
    assert not allow_entry(1.1,91,100,False,2)
    assert not allow_entry(.99,100,100,False,2)
    assert exit_signal(-.1,False,False,False)
    assert exit_signal(5,False,False,True)
    assert not exit_signal(5,False,False,False)
