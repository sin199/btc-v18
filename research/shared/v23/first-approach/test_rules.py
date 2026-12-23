"""Unit tests only, synthetic prices never enter the research sample."""
import unittest
from decide import classify, replay, np, pd, STEP, D


class Direction(unittest.TestCase):
    def test_symmetric(self):
        for bar,sign,reason in [((9968,9980,9965,9978),1,'follow'),
                                ((9972,9985,9965,9968),-1,'reject'),
                                ((9971,9985,9965,9971),0,'mixed'),
                                ((9969,10000,9965,9975),0,'touched'),
                                ((9964,9975,9950,9959),0,'range')]:
            for u in [1,-1]:
                def reflect(price):
                    return 10000+u*(price-10000)
                o,h,l,c = map(reflect,bar)
                observed = classify(u,20000,(o,max(h,l),min(h,l),c),reflect(9968),reflect(9940),reflect(9910))
                self.assertEqual(observed,(u*sign,reason))

    def test_limits(self):
        self.assertEqual(classify(1,20000,(9965,9975,9960,9970),9965,9940,9900),(1,'follow'))
        self.assertEqual(classify(1,20000,(9965,9975,9960,9970),9965,9960,9900),(0,'weak'))
        self.assertEqual(classify(1,20000,(9965,9975,9960,9970),9965,9940,9980),(0,'mixed'))

    def test_first_only(self):
        n = 276*D
        b = pd.DataFrame(dict(t=STEP*np.arange(1,n+1),open=9940,high=9950,low=9930,close=9940,volume=1))
        b.loc[n-2*D,['high','low']] = [10000,9800]
        i = n-D+20
        b.loc[i-1,['high','close']] = [9968,9968]
        b.loc[i,['open','high','low','close']] = [9968,9980,9965,9978]
        def call():
            return replay('test',2025,b,pd.DataFrame({'ok':np.ones(n)}),'prior').iloc[0]
        self.assertEqual(call().state,'sent')
        b.loc[i+1:,'high'] = 10100
        self.assertEqual(call().state,'sent')
        b.loc[i-2,'high'] = 10000
        self.assertEqual(call().reason,'touched')
        b.loc[i-2,'volume'] = 0
        self.assertEqual(call().reason,'gap')


if __name__=='__main__':
    unittest.main()
