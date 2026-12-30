import unittest
from evaluate import boundary, coverage, CUTS, M, np, pd


class TestLedger(unittest.TestCase):
    def test_exact_five(self):
        b = np.full((60,7),10000)
        delay = np.full(60,100)
        row = dict(t=CUTS[0], lag=2, first=5, entry=10000, entry_ms=100)
        self.assertEqual(boundary(row,b,delay),'confirmed')
        delay[7] -= 1
        self.assertEqual(boundary(row,b,delay),'uncertain')
        for price in (10020,9980):
            b[7,0] = price
            self.assertEqual(boundary(row,b,delay),'early')

    def test_wave_window(self):
        z = pd.DataFrame(dict(t=[0,60*M],side=[1,-1]))
        w = pd.DataFrame(dict(touch=np.array([6,7,31,32,72])*M,
                              side=[1,1,-1,1,-1],anchor=np.array([0,1,25,22,64])*M))
        self.assertEqual(coverage(z,w,2,0),dict(waves=5,caught=2,wrong=1,silent=2,late=1))
        self.assertEqual(coverage(z,w,2,-1),dict(waves=2,caught=1,wrong=1,silent=0,late=0))


if __name__=='__main__':
    unittest.main()
