import unittest

import numpy as np

from .forecast import basis, labels, select
from .audit_forecast import deviations, outcomes


class Timing(unittest.TestCase):
    def setUp(self):
        self.p=np.ones((80,7),dtype=np.int64)
        self.p[:,:4]=50000

    def signal(self,d=1):
        self.p[17,1 if d==1 else 2]+=d*100
        self.p[[33,36],0]+=d*10
        a,y=labels(self.p,np.array([0]))
        self.assertTrue(a.item())
        return y.item()

    def test_directions(self):
        self.assertEqual(self.signal(),1)
        self.setUp()
        self.assertEqual(self.signal(-1),-1)

    def test_wrong_or_flat_endpoint(self):
        self.signal()
        for v in [49999,50000]:
            self.p[33,0]=v
            self.assertEqual(labels(self.p,np.array([0]))[1].item(),0)

    def test_one_early_touch(self):
        self.p[4,2]=49900
        self.assertEqual(self.signal(),0)

    def test_unresolved(self):
        self.p[17,2]=49900
        self.assertEqual(self.signal(),0)

    def test_no_touch(self):
        self.p[[33,36],0]=50500
        self.assertEqual(labels(self.p,np.array([0]))[1].item(),0)

    def test_volume_and_purge(self):
        self.p[36,4]=0
        self.assertFalse(labels(self.p[:37],np.array([0]))[0].item())
        with self.assertRaises(ValueError):
            labels(self.p[:36],np.array([0]))

    def test_targets_exhaustive_mini(self):
        r=np.random.default_rng(2201)
        p=r.integers(49900,50101,size=(4100,7))
        p[:,1]+=50
        p[:,2]-=50
        p[::201,4]=0
        i=np.arange(len(p)-36)
        a,y=labels(p,i)
        b,z=outcomes(p,i)
        self.assertTrue(np.array_equal(a,b))
        self.assertTrue(np.array_equal(y[a],z[a]))

    def test_index_lookback(self):
        c=np.full(80,50000*10**6,dtype=np.int64)
        self.p[64,3]=50005
        i=np.array([66])
        g=basis(self.p,c,i,2,10**6)
        np.testing.assert_allclose(g,[[1,1,1]],atol=1e-9)
        c[65:]=0
        np.testing.assert_allclose(g,basis(self.p,c,i,2,10**6))
        c[4]=0
        self.assertFalse(np.isfinite(basis(self.p,c,i,2,10**6)).all())

    def test_lag_reference_independent(self):
        ref=np.arange(80)+50000
        i=np.arange(62,77)
        for delay in (2,5):
            x=basis(self.p,ref,i,delay,1)
            y=deviations(self.p[:,3],ref,i,delay,1)
            np.testing.assert_allclose(x,y,atol=1e-8,equal_nan=True)

    def test_equal_rank_is_rejected(self):
        s=select([12]*21+[13,-1,0],[True]*24)
        self.assertEqual(s.sent.tolist(),[1]*20+[0,1,-1,0])
        self.assertEqual(s.iloc[20]['ge'],20)
        self.assertEqual(s.iloc[21].prior,21)

    def test_separate_ranks(self):
        values=[1,-1]*10+[0,0,1,2]+[-4]*160
        s=select(values,[True]*len(values))
        self.assertEqual(s.iloc[22].prior,10)
        self.assertEqual(s.iloc[-1].prior,120)
        self.assertEqual(s.iloc[20].reason,"tie")

    def test_strict_half(self):
        values=[1]*10+[3]*10+[2,2,0]
        r=select(values,[True]*22+[False])
        self.assertEqual(r.sent.tolist()[-3:],[0,0,0])
        self.assertEqual(r.reason.iloc[-1],"missing")

    def test_irrelevant_suffix(self):
        past=[1,2,3,0,-3]*30
        ok=[x!=0 for x in past]
        x=select(past,ok)
        y=select(past+[1000],ok+[True])
        self.assertTrue(x.equals(y.iloc[:-1]))
