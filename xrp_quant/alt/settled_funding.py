"""DEMO research: signed settled funding, separate from entry features."""
from math import isfinite

def settled_cost(records, entry_ts, exit_ts, side, quantity):
    """USDT cost; entry boundary excluded, exit boundary included conservatively.
    Caller must verify history coverage. Never use future settlements as features.
    """
    if side not in (-1, 1) or not isfinite(quantity) or quantity <= 0 or exit_ts < entry_ts:
        raise ValueError("Invalid position")
    seen = set()
    cost = 0.0
    for row in records:
        if row["symbol"] != "XRP-USDT":
            raise ValueError("Wrong funding symbol")
        t = int(row["fundingTime"])
        if t in seen:
            raise ValueError("Duplicate settlement")
        seen.add(t)
        if entry_ts < t <= exit_ts:
            rate, mark = float(row["fundingRate"]), float(row["markPrice"])
            if not isfinite(rate) or not isfinite(mark) or mark <= 0:
                raise ValueError("Invalid settlement")
            cost += side * quantity * mark * rate
    return cost

if __name__ == "__main__":
    import unittest
    class FundingTests(unittest.TestCase):
        def setUp(self):
            self.rows = [dict(symbol="XRP-USDT", fundingTime=100, fundingRate=".001", markPrice="2")]
        def test_long(self):
            self.assertAlmostEqual(settled_cost(self.rows, 0, 100, 1, 200), .4)
        def test_short(self):
            self.assertAlmostEqual(settled_cost(self.rows, 0, 100, -1, 200), -.4)
        def test_boundary(self):
            self.assertEqual(settled_cost(self.rows, 100, 200, 1, 200), 0)
        def test_duplicate(self):
            with self.assertRaises(ValueError):
                settled_cost(self.rows * 2, 0, 100, 1, 200)
    unittest.main()
