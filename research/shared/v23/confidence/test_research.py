"""Small, offline protocol tests. No live evidence or account connections."""
import unittest
from c1_model import *
from outcome import simulate,fee_bp
from walk import recent, run_block,base,older
from review import resample,check_g2


class TestC1(unittest.TestCase):
    def setUp(self):
        self.b=recent("okx").iloc[:900].copy()

    def test_mirror_and_future(self):
        b=self.b
        x=features(b)
        mirror=b.copy()
        for new,old in (('high','low'),('low','high'),('open','open'),('close','close')):
            mirror[new]=1e9/b[old]
        np.testing.assert_allclose(x.iloc[D:],-features(mirror).iloc[D:],atol=1.1e-6,rtol=0)
        b.loc[461:,['open','high','low','close']] *= 1.05
        b.loc[461:,'volume'] *= .2
        np.testing.assert_array_equal(x.iloc[:461],features(b).iloc[:461])
        np.testing.assert_allclose(x.iloc[460],features(b.iloc[460-D:461].reset_index(drop=True)).iloc[-1],atol=1.01e-6,rtol=0)

    def test_integrity(self):
        for kind in ('time','volume','high'):
            b=self.b.copy()
            if kind=='time': b.iloc[3,0]+=1
            else: b.loc[305,kind]=0
            with self.assertRaises(ValueError): features(b)
        with self.assertRaises(ValueError): levels(np.array([1.,2.,np.nan]),np.ones((3,4)))

    def test_gates(self):
        n=D+15
        clock=np.arange(1,n+1)*STEP
        scores=np.ones((n,3))
        ranks=np.zeros((n,3))
        ranges=np.full(n,15.)
        ranks[[15,16,27,39,51,63,287,288,300],0]=4
        raw,spaced,used=entry_masks(scores,ranks,ranges,clock)['p98_range']
        np.testing.assert_array_equal(np.flatnonzero(spaced),[15,39,51,63,287,300])
        np.testing.assert_array_equal(np.flatnonzero(used),[15,39,51,300])
        ranges[15]=14.999
        scores[39,1]=-1.
        self.assertFalse(entry_masks(scores,ranks,ranges,clock)['p98_range'][0][15])
        self.assertFalse(entry_masks(scores,ranks,ranges,clock)['p98_range'][0][39])
        clock[-1]+=1
        with self.assertRaises(ValueError):entry_masks(scores,ranks,ranges,clock)

    def test_paths(self):
        for s in (1,-1):
            m=np.full((12,4),10000.)
            stop=10000-s*25
            bad,good=(2,1) if s==1 else (1,2)
            m[0,bad]=stop
            self.assertEqual(simulate(s,10000,stop,m)['status'],'wait_stop')
            m[0,bad]=10000
            m[1,:]=10000+s*16
            self.assertEqual(simulate(s,10000,stop,m)['status'],'deviation')
            m[1,:]=10000+s*15
            self.assertEqual(simulate(s,10000,stop,m)['status'],'filled')
            m[1,:]=10000
            m[1,good]=10000+s*45
            p=simulate(s,10000,stop,m)
            self.assertEqual(p['reason'],'target')
            self.assertAlmostEqual(p['net'],45-14-s*.0315,6)
            m[1,bad]=stop
            self.assertEqual(simulate(s,10000,stop,m)['reason'],'stop')
            m[1,:]=10000
            m[9,:]=10000-s*80
            self.assertEqual(simulate(s,10000,stop,m)['exit'],10000-s*80)
            m[9,:]=10000+s*80
            self.assertAlmostEqual(simulate(s,10000,stop,m)['exit'],10000+s*45)
            m[:,:]=10000
            self.assertEqual(simulate(s,10000,stop,m)['net'],-14)
        with self.assertRaises(ValueError): simulate(1,10000,9900,m)
        with self.assertRaises(ValueError): simulate(1,10000,9980,m[:10])

    def test_bootstrap(self):
        for n in (90,365):
            w=resample(n,53)
            np.testing.assert_array_equal(w,resample(n,53))
            np.testing.assert_array_equal(w.sum(axis=1),[n]*53)

    def test_archives(self):
        self.assertEqual(len(older()),730*D)
        self.assertEqual(len(base("okx")),365*D)
        self.assertEqual(len(base("bn")),365*D)


if __name__=='__main__':
    unittest.main()
