# XRP FACT AI alt research (DEMO only, TRAIN only)

Place this folder at `xrp_quant/alt/` in the repo.
The installed `xrp_alt_20.yml` workflow downloads the existing BingX `xrp-history` artifact from run 48200360452 and uses the first 60% for research. The alternative research script remains available locally; its separate workflow is not enabled. For local runs, supply your own 1m OHLCV CSV.

    pip install -r requirements.txt
    python -m pytest -q test_engine.py
    python funnel.py --data ../data/xrp_1m.csv
    python research.py --data ../data/xrp_1m.csv --limit 50
    python research20.py --data ../data/xrp_1m.csv --idx 0
    python research20.py --merge --out results20

Only the first 60% of data (TRAIN) is loaded during research.
`validate.py` uses one frozen config, once per stage. No real orders, no API keys. Gold bot untouched.
