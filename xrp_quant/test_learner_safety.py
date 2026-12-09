import unittest
from learn import initial_state, paper_tick, ENTRY_ENABLED

def quote(price=1.0, usable=True):
    return {"quotes":{"BingX":{"price":price}}, "usable":usable,
            "bingx_basis_bps":20.0}

class SafetyTests(unittest.TestCase):
    def test_unvalidated_model_cannot_enter(self):
        self.assertFalse(ENTRY_ENABLED)
        s=initial_state()
        s.update(w=[10,0,0],samples=1000)
        status,p=paper_tick(s,quote(),1000)
        self.assertGreater(p,.9)
        self.assertIsNone(s["position"])

    def test_partial_coverage_clears_pending(self):
        s=initial_state()
        paper_tick(s,quote(),1000)
        status,p=paper_tick(s,quote(1.01,False),1300)
        self.assertEqual(status,"bingx_only")
        self.assertIsNone(p)
        self.assertIsNone(s["pending"])
        self.assertEqual(s["samples"],0)

    def test_existing_position_can_exit_without_other_exchanges(self):
        s=initial_state()
        s["position"]={"p":1.0,"side":1,"t":1000}
        paper_tick(s,quote(.99,False),1030)
        self.assertIsNone(s["position"])
        self.assertEqual(s["trades"],1)
        self.assertAlmostEqual(s["net"],-4.56)

if __name__=="__main__":
    unittest.main()
