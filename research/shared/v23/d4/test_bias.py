import unittest
from bias_d4 import summarize
from verify_d4 import START,STEP


def sample(i,d4,y,t=-1):
    return dict(bar=str(START+i*STEP),issued=START+i*STEP+8000,trend=str(t),d4=str(d4),
                actual='' if y is None else str(y),state='pending' if y is None else 'verified')


class Diagnosis(unittest.TestCase):
    def test_breaks_and_ties(self):
        g=[sample(0,1,-1),sample(1,1,0),sample(3,1,1),sample(4,1,-1),
           sample(5,-1,1,1),sample(6,-1,None,1)]
        s=summarize(g)
        self.assertEqual(s['down']['n'],4)
        self.assertEqual((s['down']['wrong_up'],s['down']['flat'],s['down']['right']),(2,1,1))
        self.assertEqual(s['up']['wrong_down'],1)
        self.assertEqual((s['streak_up']['n'],s['streak_up']['correct']),(2,0))
        self.assertEqual((s['streak_down']['n'],s['streak_down']['verified']),(2,1))
        with self.assertRaises(ValueError):
            summarize(g+g[-1:])
        with self.assertRaises(ValueError):
            summarize(g[::-1])
