"""TRAIN-only parallel search.  python research.py --data xrp_1m.csv --shard 0 --shards 8"""
import argparse, glob, itertools, json, os
import pandas as pd
from engine import Costs, load, metrics
from strategy import candidates, features, funnel, run

GRID = dict(tf=[3, 5, 15], families=[["sweep"], ["exhaust"], ["squeeze"], ["sweep", "exhaust"],
            ["sweep", "exhaust", "squeeze"]], z=[1.5, 2.0, 2.5], vr=[1.0, 1.5],
            k_sl=[2.0, 3.0, 4.0], k_tp=[1.0, 1.5, 2.5], max_hold=[240, 720],
            cooldown=[15], p_min=[0.0, 0.6, 0.72])

def configs():
    keys = list(GRID)
    return [dict(zip(keys, v)) for v in itertools.product(*GRID.values())]

def evaluate(df, sig, p, c):
    base, hard = run(df, sig, p, c), run(df, sig, p, c.stressed())
    m, s = metrics(base), metrics(hard)
    edges = [df.ts.iloc[0] + (df.ts.iloc[-1] - df.ts.iloc[0]) * k / 4 for k in range(5)]
    folds = [metrics([t for t in base if edges[k] <= t["entry_ts"] < edges[k+1] + (k == 3)])["net"]
             for k in range(4)]
    for nm, sd in (("long", 1), ("short", -1)):
        sub = metrics([t for t in base if t["side"] == sd])
        m.update({f"{nm}_n": sub["trades"], f"{nm}_wr": sub["win_rate"], f"{nm}_net": sub["net"], f"{nm}_pf": sub["pf"]})
    st = {}
    run(df, sig, p, c, st)
    m["funnel"] = json.dumps({f"{k[0]}|{'L' if k[1] == 1 else 'S'}|{k[2]}": v for k, v in st.items()})
    m.update(stress_net=s["net"], stress_pf=s["pf"], folds_positive=sum(f > 0 for f in folds),
             long=sum(t["side"] == 1 for t in base), short=sum(t["side"] == -1 for t in base))
    m["passed"] = bool(m["trades"] >= 200 and m["win_rate"] >= .80 and m["pf"] >= 1.5
                       and m["max_dd"] <= .10 and m["net"] > 0 and s["net"] > 0
                       and m["folds_positive"] >= 3)
    return m

def search(data, shard, shards, limit, out):
    df = load(data, "train")
    todo = configs()[shard::shards]
    if limit:
        todo = todo[::max(1, len(todo) // limit)][:limit]
    fc, sc, rows = {}, {}, []
    for p in todo:
        key = (p["tf"], tuple(p["families"]), p["z"], p["vr"])
        if p["tf"] not in fc:
            fc[p["tf"]] = features(df, p["tf"])
        if key not in sc:
            sc[key] = candidates(fc[p["tf"]], p)
        rows.append({"config": json.dumps(p), **evaluate(df, sc[key], p, Costs())})
    os.makedirs(out, exist_ok=True)
    pd.DataFrame(rows).to_csv(f"{out}/train_{shard:02d}.csv", index=False)

def merge(out):
    r = pd.concat(map(pd.read_csv, glob.glob(f"{out}/**/train_*.csv", recursive=True)))
    r["score"] = (r.passed * 1000 + r.folds_positive * 10 + r.trades.clip(upper=200) / 20
                  + r.wr_ci_low * 20 + r.stress_net.clip(-50, 50) / 5 - r.max_dd * 50)
    r = r.sort_values("score", ascending=False)
    r.to_csv(f"{out}/train_all.csv", index=False)
    print(f"tested={len(r)} passed={int(r.passed.sum())} max_trades={r.trades.max()}")
    print(r.head(10).drop(columns=["config", "funnel"]).to_string(index=False))
    print("BEST CONFIG:", r.config.iloc[0])

if __name__ == "__main__":
    a = argparse.ArgumentParser()
    a.add_argument("--data"); a.add_argument("--shard", type=int, default=0)
    a.add_argument("--shards", type=int, default=1); a.add_argument("--limit", type=int, default=0)
    a.add_argument("--out", default="results"); a.add_argument("--merge", action="store_true")
    x = a.parse_args()
    merge(x.out) if x.merge else search(x.data, x.shard, x.shards, x.limit, x.out)
