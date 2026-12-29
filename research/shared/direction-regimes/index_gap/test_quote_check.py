"""A missing first print, a real flip, a flat, an unaffected price and a flagged count."""
import unittest
import numpy as np
import pandas as pd

from .quote_check import pointwise,summarize,ORIGIN,START,M
from .audit_quotes import check_point


class Counterpart(unittest.TestCase):
    def test_endpoints(self):
        h=(ORIGIN-START)//M
        grid=dict(delay=np.zeros(100,dtype="u2"),price=np.full(100,5000,dtype="u4"),
                  suspect=np.zeros(100,dtype="u1"))
        grid["delay"][3]=11000
        grid["price"][33:38]=[5100,4900,5000,2000,5100]
        grid["suspect"][[34,37]]=1
        bars=np.zeros((h+100,7),dtype=np.int64)
        bars[h:,0]=grid["price"]
        bars[h:,6]=1
        bars[h+34,0]=5070
        bars[h+37,6]=2
        df=pd.DataFrame(dict(t=ORIGIN+np.arange(5)*M,side=[1,-1,-1,-1,1]))
        results=pointwise(df,180,bars,grid,np.array([True]))
        s=summarize(results,{})
        self.assertEqual((s["right"],s["candle_right"],s["changed"],s["added"],s["removed"]),(3,3,2,1,1))
        self.assertEqual((s["narrow_min"],s["narrow_max"],s["broad_min"],s["broad_max"]),(1,4,0,5))
        for i,r in enumerate(results.itertuples(index=False)):
            independent=check_point((r.entry,r.end),(r.entry_open,r.end_open),r.side,i in (1,4),True)
            for k,v in independent.items():
                self.assertEqual(getattr(r,k),v)
