"""DEMO research only. Labels are realized net USDT, never gross returns."""
from dataclasses import dataclass
import math
from functools import lru_cache
import numpy as np

@dataclass(frozen=True)
class Sample:
    signal_ts: int
    closed_ts: int
    side: int
    features: tuple
    net_usdt: float


def walk_forward_haircut(rows, min_samples):
    """TRAIN-only prequential overprediction errors; no in-sample calibration."""
    rows = sorted(rows, key=lambda s: s.signal_ts)
    errors = []
    for block in np.array_split(np.arange(len(rows)), 5)[1:]:
        if not len(block):
            continue
        start = rows[int(block[0])].signal_ts
        past = [s for s in rows if s.signal_ts < s.closed_ts < start]
        if len(past) < min_samples:
            continue
        x = np.asarray([s.features for s in past], dtype=float)
        y = np.asarray([s.net_usdt for s in past], dtype=float)
        mu, sd = x.mean(axis=0), np.maximum(x.std(axis=0), 1e-8)
        a = np.column_stack((np.ones(len(x)), (x-mu)/sd))
        penalty = np.eye(a.shape[1])*10
        penalty[0,0] = 0
        beta = np.linalg.solve(a.T@a+penalty, a.T@y)
        for i in block:
            s = rows[int(i)]
            errors.append(float(np.r_[1., (np.asarray(s.features)-mu)/sd]@beta - s.net_usdt))
    if len(errors) < 20:
        return math.inf
    return max(0., float(np.quantile(errors, .9)))

def fit_predict(samples, ts, side, features, min_samples=50):
    """Expanding window ridge; conservative residual haircut, not a calibrated CI."""
    rows = [s for s in samples if s.signal_ts < s.closed_ts < ts and s.side == side]
    if len(rows) < min_samples:
        return -math.inf
    try:
        model = _cached_train(tuple(rows), side, min_samples)
        return model.predict(ts, features)
    except (ValueError, TypeError, np.linalg.LinAlgError):
        return -math.inf


def allow_entry(prediction, equity, peak, position_open, worst_loss):
    return (all(math.isfinite(v) for v in (prediction, equity, peak, worst_loss)) and
            prediction >= 1 and equity <= peak and equity > .9*peak and
            not position_open and peak > 0 and equity >= 20 and
            math.isfinite(worst_loss) and worst_loss >= 0 and
            equity-worst_loss >= max(20, .9*peak))

def exit_signal(remaining_net, trend_weak, trailing_hit, hard_limit):
    return bool(hard_limit or trailing_hit or
                not math.isfinite(remaining_net) or remaining_net <= 0 or trend_weak)

def test_future_labels_excluded():
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(150)]
    p = fit_predict(rows, 200, 1, (20.,))
    assert p == fit_predict(rows+[Sample(1,201,1,(20.,),-1000.)],200,1,(20.,))
    assert p > 1

def test_risk_and_exit():
    assert allow_entry(1.1,100,100,False,2)
    assert not allow_entry(1.1,91,100,False,2)
    assert not allow_entry(.99,100,100,False,2)
    assert not allow_entry(2, float('inf'), 100, False, 2)
    assert not allow_entry(2, 90, 100, False, 0)
    assert not allow_entry(2, 101, 100, False, 0)
    assert allow_entry(2, 92, 100, False, 2)
    assert exit_signal(-.1,False,False,False)
    assert exit_signal(5,False,False,True)
    assert not exit_signal(5,False,False,False)

@dataclass(frozen=True)
class FrozenModel:
    cutoff: int
    side: int
    mean: tuple
    scale: tuple
    beta: tuple
    haircut: float

    def predict(self, ts, features):
        if ts < self.cutoff:
            return -math.inf
        q = np.asarray(features, dtype=float)
        if q.shape != (len(self.mean),) or not np.isfinite(q).all():
            return -math.inf
        value = float(np.r_[1., (q-self.mean)/self.scale] @ self.beta - self.haircut)
        return value if math.isfinite(value) else -math.inf

def freeze_train(samples, cutoff, side, min_samples=50):
    """Fit once using only labels closed strictly before TRAIN cutoff."""
    rows = [s for s in samples if s.signal_ts < s.closed_ts < cutoff and s.side == side]
    if len(rows) < min_samples:
        raise ValueError("Insufficient closed TRAIN samples")
    x = np.asarray([s.features for s in rows], dtype=float)
    y = np.asarray([s.net_usdt for s in rows], dtype=float)
    if x.ndim != 2 or not np.isfinite(x).all() or not np.isfinite(y).all():
        raise ValueError("Invalid TRAIN data")
    mu, sd = x.mean(axis=0), np.maximum(x.std(axis=0), 1e-8)
    a = np.column_stack((np.ones(len(x)), (x-mu)/sd))
    penalty = np.eye(a.shape[1])*10
    penalty[0,0] = 0
    beta = np.linalg.solve(a.T@a+penalty, a.T@y)
    return FrozenModel(cutoff, side, tuple(mu), tuple(sd), tuple(beta),
                       walk_forward_haircut(rows, min_samples))

def test_frozen_model():
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(150)]
    model = freeze_train(rows, 200, 1)
    assert model.predict(200, (20.,)) > 1
    assert model.predict(199, (20.,)) == -math.inf
    rows.append(Sample(90,201,1,(20.,),-1000.))
    assert model == freeze_train(rows, 200, 1)
    assert model.predict(200, (20.,)) == model.predict(201, (20.,))


def test_calibration_requires_out_of_sample_errors():
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(60)]
    assert fit_predict(rows, 100, 1, (20.,)) == -math.inf


def test_invalid_feature_shape_rejected():
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(150)]
    assert fit_predict(rows, 200, 1, (20., 21.)) == -math.inf
    assert fit_predict(rows, 200, 1, 20.) == -math.inf


def test_frozen_invalid_features_rejected():
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(150)]
    model = freeze_train(rows, 200, 1)
    assert model.predict(200, (float('nan'),)) == -math.inf
    assert model.predict(200, (20., 21.)) == -math.inf


@lru_cache(maxsize=2)
def _cached_train(rows, side, min_samples):
    # The key includes every eligible closed label, not the signal timestamp.
    # A newly closed or corrected label invalidates the cached fit.
    return freeze_train(rows, max(s.closed_ts for s in rows)+1, side, min_samples)


def test_cache_reuses_only_identical_closed_labels():
    _cached_train.cache_clear()
    rows = [Sample(i,i+1,1,(float(i),),2.) for i in range(150)]
    p = fit_predict(rows, 200, 1, (20.,))
    assert p == fit_predict(rows, 201, 1, (20.,))
    assert _cached_train.cache_info().hits == 1
    rows.append(Sample(200,201,1,(20.,),-10.))
    assert p == fit_predict(rows, 201, 1, (20.,))
    fit_predict(rows, 202, 1, (20.,))
    assert _cached_train.cache_info().misses == 2


def test_nonfinite_prediction_fails_closed():
    model = FrozenModel(100, 1, (0.,), (1.,), (0., 1e308), 0.)
    assert model.predict(100, (10.,)) == -math.inf
    assert not allow_entry(model.predict(100, (10.,)), 100, 100, False, 2)
