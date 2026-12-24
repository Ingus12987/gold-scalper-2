# GOLD research log

## 2026-12-24 08:35 EET
- Official standard TradFi maker 0.02%, taker 0.05%, funding every 4–8 hours; actual contract/account rate may vary. Source: https://bingxservice.zendesk.com/hc/en-001/articles/15673640571919-BingX-TradFi-Fee-Overview-Trading-Fees-and-Funding-Rates
- Config confirms paper-only, 20 USDT margin, 20x, one position, real orders disabled. Maker parameter missing. History collector can save partial coverage. engine.py, backtest.py and test_backtest.py returned 404.
- At 400 USDT unchanged notional, round-trip fee 0.16/0.28/0.40 USDT for maker/maker, mixed, taker/taker respectively; excludes spread, slippage and funding. No verified historical execution-cost dataset or limit queue evidence. Candle touch alone must not count as a fill.
- No verified net result; no strategy test executed. No real orders or XRP changes. No user notification warranted.
