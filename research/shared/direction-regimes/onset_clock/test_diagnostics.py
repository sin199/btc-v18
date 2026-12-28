"""Regression tests for the additional diagnostic adapters. No historical observations are modified."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
import pandas as pd

from .audit_frontier import repairs
from .frontier import raw,best,perfect_added
from .receipt import strip


class Diagnostics(TestCase):
    def test_ledger_direction_in_join_key(self):
        # Short with opposite move at 180, a flat at 360. The other row is long.
        records = []
        for t,d,x,y in [(100,-1,1,0),(200,1,1,-1)]:
            for lag,v in [(180,x),(360,y)]:
                records.append(dict(window="primary",method="K",used=1,lag=lag,t=t,flag=0,
                                    direction=d,right=d*v>0,return_side=v))
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"ledger.csv"
            pd.DataFrame(records).to_csv(path,index=False)
            actual = raw(path)
            self.assertEqual(actual.direction.tolist(),[-1,1])
            self.assertEqual(actual.fast_opp.tolist(),[True,False])
            self.assertEqual(actual.slow_opp.tolist(),[False,True])
            self.assertEqual(actual.fast.tolist(),[False,True])
            self.assertEqual(actual.slow.tolist(),[False,False])
            pd.DataFrame(records[:-1]).to_csv(path,index=False)
            with self.assertRaises(ValueError):
                raw(path)

    def test_integer_frontier(self):
        for a in range(5):
            for b in range(5):
                for c in range(5):
                    for d in range(5):
                        size = a+b+c+d
                        perfect = np.zeros(size+1,int)
                        for shared in range(a+1):
                            for quick in range(b+1):
                                for slow in range(c+1):
                                    start = shared+quick+slow
                                    perfect[start:start+d+1] = np.maximum(perfect[start:start+d+1],
                                                                          shared+min(quick,slow))
                        for k,score in enumerate(perfect):
                            self.assertEqual(best(a,b,c,k),score)
                        for n in range(1,size+3):
                            self.assertEqual(perfect_added(a,b,c,size,n),repairs(perfect,n))

    def test_forward_wait_never_backfills(self):
        x = np.zeros((1,2220,14),np.int64)
        for j in [59,70,399,2200]:
            x[0,j,0:2] = 100000+j*1000+999,j
        a,_ = strip(x,0)
        self.assertEqual(a[0,:2].tolist(),[0,70])
        self.assertEqual(a[0,-1],399)
        b,_ = strip(x,1800)
        self.assertEqual(b[0,-1],0)
