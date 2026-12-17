"""Where do signals die?  python funnel.py --data xrp_1m.csv   (TRAIN only)"""
import argparse, json
import pandas as pd
from engine import load
from research import GRID
from strategy import features, funnel

a = argparse.ArgumentParser(); a.add_argument("--data", required=True)
x = a.parse_args()
df = load(x.data, "train")
for tf in GRID["tf"]:
    b = features(df, tf)
    p = dict(families=["sweep", "exhaust", "squeeze"], z=2.0, vr=1.0)
    print(f"\n=== {tf} min bars ===")
    print(pd.DataFrame(funnel(b, p)).to_string(index=False))
