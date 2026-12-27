"""Small synthetic boundary cases, outside all prediction folders."""
import csv
from decimal import Decimal
import gzip
from pathlib import Path
import tempfile
import unittest

import case_1227 as c


class Volumes(unittest.TestCase):
    def test_each_signed_horizon_is_independent(self):
        r={k:dict(directions=[-1,1,1]) for k in ('d1','d2','d3','d4')}
        self.assertEqual(c.direction_fields(r,0,1)['D3方向'],'跌')
        self.assertEqual(c.direction_fields(r,0,1)['D3正确'],0)
        self.assertEqual(c.direction_fields(r,1,1)['D3正确'],1)
        self.assertEqual(c.direction_fields(r,2,0)['D4正确'],0)

    def extract(self,rows):
        with tempfile.TemporaryDirectory() as work:
            p=Path(work)/'ticks.csv.gz'
            with gzip.open(p,'wt',encoding='utf-8',newline='') as f:
                w=csv.writer(f)
                w.writerow(['instId','tradeId','ts','side','sz','px'])
                for row in rows:
                    w.writerow(['BTC-USDT-SWAP',*row,100])
            return c.aggregate(p,c.STEP,c.STEP*3)

    def test_exact_boundaries(self):
        d=c.STEP
        data=[[8,d-1,'sell',4],[9,d,'buy','1.23'],[10,d*2-1,'sell','0.88'],
              [11,d*2,'sell','0.33'],[12,d*3,'buy',7]]
        z=self.extract(data)
        self.assertEqual(z[d]['buy'],Decimal('1.23'))
        self.assertEqual(z[d]['sell'],Decimal('0.88'))
        self.assertEqual(z[2*d]['buy'],0)
        self.assertEqual(z[2*d]['sell'],Decimal('0.33'))
        with self.assertRaisesRegex(ValueError,'trade gap'):
            self.extract(data[:2]+data[3:])
        with self.assertRaisesRegex(ValueError,'boundary'):
            self.extract(data[1:])

    def test_signed_side_order_and_lag(self):
        t=40*c.STEP
        times=range(t-25*c.STEP,t-c.STEP,c.STEP)
        raw={k:dict(sell=Decimal(8),buy=Decimal(2)) if i<12 else
             dict(sell=Decimal(2),buy=Decimal(8)) for i,k in enumerate(times)}
        for z in raw.values():
            z.update(open=100,high=102,low=99,close=101)
        r=dict(bar=t,taker=[[str(k),str(z['sell']),str(z['buy'])] for k,z in raw.items()],
               bars=[[k+c.STEP,100,102,99,101] for k in times]+[[t]])
        self.assertEqual(c.signed_flows(r,raw),Decimal('.8'))
        r['taker'][0][1:]=['2','8']
        with self.assertRaisesRegex(ValueError,'side or size'):
            c.signed_flows(r,raw)
        r['taker'][0][0]=str(t)
        with self.assertRaisesRegex(ValueError,'offset'):
            c.signed_flows(r,raw)


if __name__=='__main__':
    unittest.main()
