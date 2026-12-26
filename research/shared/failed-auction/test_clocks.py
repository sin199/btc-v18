"""Small deterministic clock, unit, funding and missing-data regression tests. No real test outcomes."""
import unittest

import numpy as np
import pandas as pd

from clock_prices import CLOCKS, ledger
from clock_study import calendar_rows, ci, persistence, summaries, timing
from market import MIN, START
from receipt import locate
from received import classify


def trade(number, stamp, cents=1000000):
    return [number,stamp,cents,1,1]


class PriceTests(unittest.TestCase):
    def test_earliest_id_at_same_millisecond(self):
        due=START+15000
        z=np.array([trade(4,due-1),trade(5,due),trade(6,due,1000010)])
        row=locate(z,due,1000010,999000)
        self.assertEqual((row['trade_id'],row['reason']),(5,'ok'))

    def test_inclusion_limits(self):
        due=START+29000
        for number,wait,cents,cause in [(3,0,1000000,'gap'),(2,5000,1000000,'ok'),
                                       (2,5001,1000000,'late'),(2,0,999999,'outside')]:
            z=np.array([trade(1,due-1),trade(number,due+wait,cents)])
            self.assertEqual(locate(z,due,1000000,1000000)['reason'],cause)
        self.assertEqual(locate(np.array([trade(2,due)]),due,1000000,1000000)['reason'],'unbracketed')
        self.assertEqual(locate(np.empty((0,5)),due,1000000,1000000)['reason'],'unbracketed')

    def test_timing_and_conservative_unknowns(self):
        stamp=START+470*MIN
        calls=pd.DataFrame(dict(t=[stamp,stamp+60*MIN],side=[1,-1]))
        proof=[]
        for r in calls.itertuples():
            for d in CLOCKS:
                for h in [0,30]:
                    due=r.t+d*1000+h*MIN
                    issue='gap' if d==89 and r.side<0 and h else 'ok'
                    px=1000000+(r.side*500 if h else 0)
                    proof.append(dict(due=due,ms=due,reason=issue,cents=px))
        fees=np.array([[START,.0002],[START+480*MIN,.0001],[START+960*MIN,-.0003]])
        marks=np.array([[START+i*MIN,10000] for i in range(960)])
        z=ledger(calls,pd.DataFrame(proof).set_index('due'),marks,fees)
        self.assertEqual(len(z),8)
        self.assertEqual(z.known.sum(),7)
        self.assertEqual(z.five.sum(),7)
        self.assertEqual(z.right.sum(),7)
        self.assertTrue((z[z.side==1].fund==1).all())
        self.assertTrue((z[z.side==1].paid==1).all())
        self.assertTrue(z.loc[z.known==0,'net'].isna().all())
        self.assertAlmostEqual(z.net.iloc[0],5-1-7*2.0005)
        self.assertAlmostEqual(z.net.iloc[1],5-7*1.9995)
        z['month']='2024-01'
        z['s']=-z.side
        z['F_side']=z.side
        z['keep']=(z.side>0).astype(int)
        z['decided']=z.t+MIN
        old=z[z.clock==15].reset_index(drop=True)
        recent=z[z.clock==89].reset_index(drop=True)
        first=summaries(recent,1)
        self.assertEqual((first['known_only'],first['accuracy'],first['upper']),(1,.5,1))
        p=persistence(z)
        self.assertEqual((p['all_five'],p['all_right'],p['priced']),(1,1,1))
        receipt=calendar_rows(recent,['2024-01','2024-02'])
        self.assertEqual(receipt.kept.sum(),1)
        self.assertEqual(receipt.expected.sum(),1)
        result=timing(old,recent,['2024-01'],np.ones((8,1),int))
        self.assertEqual((result['n'],result['paired'],result['delta']),(2,1,0))

    def test_missing_month_replicate(self):
        w=np.array([[2,0],[1,1],[0,2]])
        r=ci(np.array([-1,0]),np.array([2,0]),w)
        self.assertEqual((r['draws'],r['delta'],r['low'],r['high']),(2,-.5,-.5,-.5))

    def test_no_chase_is_side_symmetric(self):
        for s in (-1,1):
            self.assertEqual(classify(s,1000000,1000000+s*499,True),'inside')
            self.assertEqual(classify(s,1000000,1000000+s*500,True),'ahead')
            self.assertEqual(classify(s,1000000,1000000-s*500,True),'against')
            self.assertEqual(classify(s,1000000,-1,False),'missing')


if __name__=='__main__':
    assert __debug__
    unittest.main()
