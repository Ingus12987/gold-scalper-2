"""20 strategies x small grid, TRAIN only, one shard per strategy.
python research20.py --data f.csv --idx 0..19 | python research20.py --merge --out results20"""
import argparse, glob, itertools, json, os
import numpy as np, pandas as pd
from engine import Costs, load, metrics, simulate
from research import evaluate
from strategies20 import NAMES, features20, signals
from strategy import run

GRID = dict(tf=[3, 5, 15], k_sl=[2.0, 3.0], k_tp=[1.0, 1.5, 2.5], p_min=[0.0, 0.65],
            max_hold=[240], cooldown=[15], z=[2.0], vr=[1.0], families=[["x"]])
KEYS = list(GRID)
CONFIGS = [dict(zip(KEYS, v)) for v in itertools.product(*GRID.values())]
SCALE = lambda m: Costs(0.0005 * m, 0.0003 * m, 0.0001 * m)

def score(m):
    return (m["passed"] * 1000 + m["folds_positive"] * 10 + min(m["trades"], 200) / 20
            + m["wr_ci_low"] * 20 + np.clip(m["stress_net"], -50, 50) / 5 - m["max_dd"] * 50)

def null_test(df, trades, p, reps=100, seed=0):
    """Random side/time entries with the same SL/TP/hold: is the net better than chance?"""
    m1 = tuple(df[c].to_numpy() for c in ("ts", "open", "high", "low", "close"))
    rng, n = np.random.default_rng(seed), len(trades)
    sl, tp = np.median([t["sl"] for t in trades]), np.median([t["tp"] for t in trades])
    actual, nets = metrics(trades)["net"], []
    for _ in range(reps):
        tr = [simulate(m1, int(i), int(rng.choice((1, -1))), sl, tp, p["max_hold"], Costs())
              for i in np.sort(rng.integers(300, len(df) - p["max_hold"] - 2, n))]
        nets.append(metrics([t for t in tr if t])["net"])
    return float(np.mean(np.array(nets) >= actual)), float(np.mean(nets))

def shard(data, idx, out):
    name, df = NAMES[idx], load(data, "train")
    cache, rows = {}, []
    for p in CONFIGS:
        if p["tf"] not in cache:
            b = features20(df, p["tf"]); cache[p["tf"]] = (b, signals(b, name))
        rows.append((p, evaluate(df, cache[p["tf"]][1], p, Costs())))
    N = len(CONFIGS) * len(NAMES)
    best_p, best_m = max(rows, key=lambda r: score(r[1]))
    sig = cache[best_p["tf"]][1]
    tr = run(df, sig, best_p, Costs())
    ret = np.array([t["ret"] for t in tr])
    tstat = float(ret.mean() / (ret.std(ddof=1) / len(ret) ** .5)) if len(ret) > 2 and ret.std() > 0 else 0.0
    extra = dict(tstat=tstat, tstat_needed=float((2 * np.log(N)) ** .5))
    if len(tr) >= 10:
        extra["null_p"], extra["null_mean_net"] = null_test(df, tr, best_p)
    extra.update({f"net_cost_x{m}": metrics(run(df, sig, best_p, SCALE(m)))["net"] for m in (0.5, 1, 2, 3)})
    out_rows = [{"strategy": name, "config": json.dumps(p), "is_best": p is best_p, **m,
                 **(extra if p is best_p else {})} for p, m in rows]
    os.makedirs(out, exist_ok=True)
    pd.DataFrame(out_rows).to_csv(f"{out}/s20_{idx:02d}.csv", index=False)

def merge(out):
    r = pd.concat(map(pd.read_csv, glob.glob(f"{out}/**/s20_*.csv", recursive=True)))
    r["score"] = r.apply(score, axis=1)
    r.to_csv(f"{out}/s20_all.csv", index=False)
    b = r[r.is_best].sort_values("score", ascending=False)
    cols = ["strategy", "trades", "win_rate", "pf", "net", "max_dd", "long_net", "short_net",
            "stress_net", "tstat", "tstat_needed", "null_p", "net_cost_x2", "passed"]
    print(f"configs={len(r)} passed={int(r.passed.sum())}")
    print(b.reindex(columns=cols).to_string(index=False))

if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--data"); a.add_argument("--idx", type=int); a.add_argument("--out", default="results20")
    a.add_argument("--merge", action="store_true")
    x = a.parse_args()
    merge(x.out) if x.merge else shard(x.data, x.idx, x.out)
