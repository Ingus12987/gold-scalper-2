import math
import numpy as np
import pytest
from ai_research import ExitMemory, compare, settle
from engine import Costs, MIN_MS, simulate
from settled_funding import Settlements, PERIOD
from test_engine import synth


def book(rate):
    return Settlements([dict(symbol="XRP-USDT", fundingTime=PERIOD, fundingRate=rate,
                             markPrice=100.)], 0, PERIOD + 4*MIN_MS)


def test_net_replaces_proxy_and_stress_never_doubles_income():
    ts = np.arange(479,485) * MIN_MS
    a = np.full(6,100.)
    m = ts,a,a,a,a
    c = Costs(0,0,.001)
    def trade(direction, stress):
        return settle(simulate(m,0,direction,.01,.01,3,c),m,c,book(.001),stress)
    assert math.isclose(trade(1,False)["ret"],-.001)
    assert math.isclose(trade(-1,False)["ret"],.001)
    assert math.isclose(trade(1,True)["ret"],-.002)
    assert trade(-1,True)["ret"] == 0.
    assert book(.001).cost(PERIOD,PERIOD+1,1,1) == 0.
    with pytest.raises(ValueError):
        Settlements([], 0, PERIOD)
    with pytest.raises(ValueError):
        Settlements(book(.001).rows * 2, 0, PERIOD)


def test_exit_memory_uses_completed_outcomes_by_side():
    mem = ExitMemory()
    for _ in range(19):
        mem.observe({"ret":-.002}, {(1,1,0,0):.2})
    assert mem.estimate((1,1,0,0)) is None
    mem.observe({"ret":-.002}, {(1,1,0,0):.2})
    assert mem.estimate((1,1,0,0)) == pytest.approx(-1)
    assert mem.estimate((-1,1,0,0)) is None


def test_future_funding_cannot_change_past_forecasts():
    df = synth(11000)
    df.ts = np.arange(len(df))*MIN_MS
    sig = [(int(t), 0, 1, .003, np.array([1.,k%3]), "test")
           for k,t in enumerate(df.ts.iloc[1::30])]
    cut = 15*PERIOD
    def trace(rate):
        rows = [dict(symbol="XRP-USDT", fundingTime=t, fundingRate=rate if t>=cut else 0,
                     markPrice=.5) for t in range(PERIOD,int(df.ts.iloc[-1]),PERIOD)]
        history = Settlements(rows,0,int(df.ts.iloc[-1]))
        _, decisions = compare(df,sig,Costs(),True,history)
        return [r for r in decisions if r[0]<cut]
    original = trace(.001)
    assert any(math.isfinite(x[2]) for x in original)
    assert original == trace(-.001)
