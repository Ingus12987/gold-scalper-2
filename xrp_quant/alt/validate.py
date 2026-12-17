"""One frozen config, one look. python validate.py --data f.csv --config frozen.json --stage validation"""
import argparse, json, os, sys
from engine import Costs, load
from research import evaluate
from strategy import candidates, features

a = argparse.ArgumentParser()
a.add_argument("--data", required=True); a.add_argument("--config", required=True)
a.add_argument("--stage", choices=["validation", "holdout"], required=True)
x = a.parse_args()
mark = f"USED_{x.stage}.json"
if os.path.exists(mark):
    sys.exit(f"{x.stage} already used, see {mark}")
p = json.load(open(x.config))
df = load(x.data, x.stage)
res = evaluate(df, candidates(features(df, p["tf"]), p), p, Costs())
res["passed"] = "not applied: 200-trade target refers to the research sample"
json.dump({"config": p, "result": res}, open(mark, "w"), indent=2)
print(json.dumps(res, indent=2))
