"""Online logistic learner with simulated orders only."""
import json
import math
import os
import time

from market_monitor import snapshot

STATE = "xrp_learning_state.json"
FEE = 0.0005
SLIP = 0.0002
NOTIONAL = 400
INITIAL_EQUITY = 100
MARGIN = 20
# Research model is not validated against the historical simulator.
ENTRY_ENABLED = False
POLL_SECONDS = 30
LABEL_DELAY_SECONDS = 300


def sigmoid(value):
    return 1 / (1 + math.exp(-max(-35, min(35, value))))


def initial_state():
    return {
        "w": [0] * 3, "pending": None, "last": None, "position": None,
        "net": 0, "trades": 0, "wins": 0, "samples": 0,
    }


def update_signal(state, quote, price, now):
    old = state["pending"]
    if old and now - old["t"] >= LABEL_DELAY_SECONDS:
        label = float(price > old["p"])
        prediction = sigmoid(sum(w * x for w, x in zip(state["w"], old["x"])))
        state["w"] = [
            w + 0.03 * (label - prediction) * x
            for w, x in zip(state["w"], old["x"])
        ]
        state["samples"] += 1
        state["pending"] = None

    momentum = 1000 * (price / state["last"] - 1) if state["last"] else 0
    features = [1, max(-3, min(3, quote["bingx_basis_bps"] / 10)),
                max(-3, min(3, momentum))]
    probability = sigmoid(sum(w * x for w, x in zip(state["w"], features)))
    if state["pending"] is None:
        state["pending"] = {"p": price, "x": features, "t": now}
    state["last"] = price
    return probability


def paper_tick(state, quote, now):
    price = quote["quotes"]["BingX"].get("price")
    if price is None or not math.isfinite(price) or price <= 0:
        state["pending"] = state["last"] = None
        return "bingx_unavailable", None

    probability = None
    if quote["usable"]:
        probability = update_signal(state, quote, price, now)
    else:
        # A partial snapshot must not create samples or model-based signals.
        state["pending"] = state["last"] = None

    position = state["position"]
    if position:
        gross = NOTIONAL * position["side"] * (price / position["p"] - 1)
        signal_exit = probability is not None and (probability - 0.5) * position["side"] < -0.1
        if gross >= 2.5 or gross <= -2 or now - position["t"] >= 1800 or signal_exit:
            net = gross - 2 * NOTIONAL * (FEE + SLIP)
            state["net"] += net
            state["trades"] += 1
            state["wins"] += int(net > 0)
            state["position"] = None
    elif ENTRY_ENABLED and INITIAL_EQUITY + state["net"] >= MARGIN and probability is not None and state["samples"] >= 200 and abs(probability - 0.5) >= 0.2:
        state["position"] = {"p": price, "side": 1 if probability > 0.5 else -1, "t": now}
    return ("full_coverage" if quote["usable"] else "bingx_only"), probability


def main():
    state = initial_state()
    if os.path.exists(STATE):
        with open(STATE) as file:
            state = json.load(file)

    while True:
        status, probability = paper_tick(state, snapshot(), time.time())
        with open(STATE + ".tmp", "w") as file:
            json.dump(state, file)
        os.replace(STATE + ".tmp", STATE)
        print(json.dumps({
            "status": status, "prob_up": probability, "samples": state["samples"],
            "trades": state["trades"], "net": state["net"], "wins": state["wins"],
        }), flush=True)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
