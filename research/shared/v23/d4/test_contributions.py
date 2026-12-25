import unittest
from copy import deepcopy
import math
import numpy as np
import study as s
from test_d4 import fixture
import test_d4
from contributions import split


class Decomposition(unittest.TestCase):
    def test_arithmetic(self):
        c=test_d4.Signals()
        c.setUp()
        self.addCleanup(c.doCleanups)
        r=c.issue()
        result=list(split(r,c.models[3]))
        self.assertEqual([row['horizon'] for row in result],list(s.H))
        for row in result:
            self.assertAlmostEqual(row['total'],math.fsum(row[k] for k in
                ('long','short','taker','basis','intercept','trees')),places=10)
        bad=deepcopy(r)
        bad['d4']['tree'][1]+=.01
        with self.assertRaises(ValueError):
            list(split(bad,c.models[3]))

    def test_price_mirror(self):
        b,_,bars,raw=fixture()
        other=b.copy()
        for col in ('open','close','vwap','mark_px','index_px','low','high'):
            src=dict(low='high',high='low').get(col,col)
            other[col]=10000.**2/b[src]
        buy=s.parse_flow(raw,bars,s.START)
        model=s.model.load()
        q=s.model.predict(b,buy,model)
        z=s.model.predict(other,[10.-n for n in buy],model)
        self.assertEqual(q['reference'],-z['reference'])
        self.assertEqual(q['directions'],[-x for x in z['directions']])
        np.testing.assert_allclose(q['continuation_logits'],z['continuation_logits'],rtol=0,atol=1e-7)


if __name__=='__main__':
    unittest.main()
