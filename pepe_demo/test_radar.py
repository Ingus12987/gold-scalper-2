import gzip
import json
from pathlib import Path
import tempfile
import unittest

from radar import PEPE, MINUTE, Paper, account, candles, decode, forecast, replay, save


def prices():
    return [100*(1+.00035*i) for i in range(35)]


class PaperTests(unittest.TestCase):
    def test_decoding_heartbeat_batch_and_unique_large_ids(self):
        self.assertIsNone(decode(gzip.compress(b"Ping")))
        data = [dict(t=str(10**19+i),s=PEPE,T=120000+i,p="1.25") for i in [3,0]]
        msg = dict(code=0,dataType=PEPE+"@trade",data=data)
        self.assertEqual(decode(gzip.compress(json.dumps(msg).encode())),
                         [(PEPE,120000+i,str(10**19+i),1.25) for i in [0,3]])
        data[0]["p"]="nan"
        with self.assertRaises(ValueError):
            decode(json.dumps(msg))

    def test_shadow_then_restart_and_no_duplicate(self):
        p = prices()[-1]
        s = account()
        paper = Paper(s,lambda *a,**k:None)
        for i in range(1,9):
            ts = i*5*MINUTE
            paper.enter(prices(),ts,p,ts)
            self.assertFalse(s["opened"]["active"])
            self.assertEqual(len(s["history"]),i-1)
            paper.quote(ts+1,p*1.007)
            paper.quote(ts+2,p*1.007)
        self.assertEqual(len(s["history"]),8)
        self.assertIsNone(forecast(s["history"],-1,.001,.001))
        self.assertEqual(s["count"],0)
        with tempfile.TemporaryDirectory() as root:
            file = Path(root)/"state"
            save(file,s)
            restored = json.loads(file.read_text())
        paper = Paper(restored,lambda *a,**k:None)
        ts = 50*MINUTE
        paper.enter(prices(),ts,p,ts)
        self.assertTrue(restored["opened"]["active"])
        paper.gap(ts+60000,p*1.03)
        self.assertLess(restored["net"],-.6)
        self.assertEqual(len(restored["history"]),8)
        self.assertEqual(restored["count"],1)

    def test_future_candle_does_not_change_prefix(self):
        rows = [dict(time=i*MINUTE,open=p,high=p,low=p,close=p) for i,p in enumerate(prices())]
        p = prices()[-1]
        rows.append(dict(time=35*MINUTE,open=p,high=p*1.02,low=p*.98,close=p))
        events=[]
        result = replay(rows,False,report=lambda e,**kw:events.append((e,kw)))
        self.assertLess(result["net"],-.6)
        self.assertEqual(events[1][1]["reason"],"stop")
        rows[-1]["low"]=p
        later=[]
        replay(rows,False,report=lambda e,**kw:later.append((e,kw)))
        self.assertEqual(events[0],later[0])
        self.assertGreater(later[1][1]["net"],0)
        with self.assertRaises(ValueError):
            candles(rows[:2]+rows[3:])

    def test_limits_block_paper_but_leave_observation_on(self):
        for key,value in (("drawdown",10),("count",20),("net",-10)):
            s=account()
            s[key]=value
            paper=Paper(s,lambda *a,**k:None,False)
            paper.enter(prices(),MINUTE,prices()[-1],MINUTE)
            self.assertFalse(s["opened"]["active"])

    def test_only_unique_matching_demo_positions_supply_labels(self):
        import bot
        from unittest.mock import Mock
        client=Mock()
        pos=dict(positionId="demo",symbol=PEPE,positionSide="LONG",closeAllPositions=True,
                 isolated=True,leverage=10,openTime=101,updateTime=160,
                 closePositionAmt="12000",netProfit="-0.812")
        def result(*items):
            client.request.return_value=list(items)
            return bot.position_result(client,"LONG","12000",100,170)
        self.assertIsNone(result(pos,pos))
        self.assertIsNone(result(dict(pos,openTime=99)))
        self.assertIsNone(result(dict(pos,netProfit="NaN")))
        self.assertIsNone(result(dict(pos,closeAllPositions=False)))
        self.assertEqual(result(pos,dict(pos,symbol="XRP-USDT"))["net"],"-0.812")
