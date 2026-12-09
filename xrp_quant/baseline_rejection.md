# Baseline rejection — 2026-12-09
Source: https://github.com/Ingus12987/gold-scalper-2/actions/runs/48233247322
527472 rows; final 20% not evaluated.
Validation LONG: 214 trades, win rate 45.3271%, net -81.0167 USDT, PF 0.84553, DD 93.3146%; stress net -200.8567.
Validation SHORT: 207 trades, win rate 39.1304%, net -254.3793 USDT, PF 0.54716, DD 254.3793%; stress net -370.2993.
Both rejected. These are exploratory unconstrained fixed-notional simulations, not executable account returns: the engine continues after equity falls below margin and even below zero. Funding is assumed, not historical. Do not reuse validation to tune parameters or open holdout.
Next: enforce capital/margin and mark-to-market risk, use training-only hypothesis selection, test distinct mean-reversion hypothesis rather than optimizing rejected momentum thresholds. Require actual funding and liquidation model before acceptance.
Live coverage run https://github.com/Ingus12987/gold-scalper-2/actions/runs/48233243993 : BingX works; Binance 451, Bybit and OKX 403. Fail closed; do not treat single-source quote as cross-exchange signal.
