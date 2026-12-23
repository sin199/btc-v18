"""Artificial fixtures test time boundaries only. No toy observations are counted."""
import unittest
from dual import first,MIN,DAY,pd,np
from lead import classify
from types import SimpleNamespace


class Timing(unittest.TestCase):
    def setUp(self):
        self.days = np.arange(92)

    def run_stream(self,rows):
        warm = [(i,0,1,.65) for i in range(33)]+[(i,1,-1,.65) for i in range(33)]
        f = pd.DataFrame(sorted(warm+rows),columns=['day','minute','side','score'])
        f['t'] = f.day*DAY + f.minute*MIN
        cuts,selected = first(f,self.days,f.score>0)
        self.assertFalse(selected[:66].any())
        return f[selected].minute.tolist(),cuts[66:]

    def test_uses_first_instead_of_best(self):
        mins,cuts = self.run_stream([(90,5,1,.65),(90,50,1,.95),(90,90,1,.70)])
        self.assertEqual(mins,[5])
        self.assertTrue((cuts==.65).all())

    def test_opposite_at_thirty(self):
        mins,_ = self.run_stream([(90,5,1,.70),(90,30,-1,.72),(90,35,-1,.70)])
        self.assertEqual(mins,[5,35])

    def test_cross_day_stale(self):
        mins,cuts = self.run_stream([(90,1435,1,.69),(91,5,1,.79),(91,35,1,.77),(91,80,-1,.99)])
        self.assertEqual(mins,[1435,35])
        self.assertTrue(np.isinf(cuts[-1]))

    def test_lead_floor(self):
        a = SimpleNamespace(j=0,t=5*MIN,side=1)
        m = np.full((40,4),10000,dtype='int64')
        args = m,[True],0,a,89
        m[11,1] = 10020
        self.assertFalse(classify(*args)[7])
        m[11,1],m[12,1] = 10000,10020
        self.assertTrue(classify(*args)[8])
        m[5,2] = 9980
        self.assertFalse(classify(*args)[8])
        m[12,2] = 9980
        self.assertTrue(classify(*args)[5])


if __name__=='__main__':
    unittest.main()
