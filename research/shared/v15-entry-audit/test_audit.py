"""Small deterministic edge cases plus causal prefix and reporting checks."""
import unittest
import numpy as np
import pandas as pd
from execution import fill, price, execute
from signals import inputs, context, build, ORIGIN, STEP, SLOT, START, D
from screen import key_order, window
from evaluate import details


class Audit(unittest.TestCase):
    def test_double_touch_and_gap(self):
        for s in (-1,1):
            with self.subTest(side=s):
                self.assertEqual(fill([[0,100,103,97,100]],100,s,.01,'bracket'),
                                 (0,100-s,'stop'))
                gap = 100-2*s
                self.assertEqual(fill([[0,gap,104,96,100]],100,s,.01,'bracket'),
                                 (0,gap,'stop'))
                a = [0,103,104,103,104] if s==1 else [0,97,97,96,96]
                self.assertEqual(fill([a],100,s,.01,'bracket'),(0,100+2*s,'target'))

    def test_trail_activates_on_next_candle_only(self):
        for s in (-1,1):
            first = [0,100,102,100,102] if s==1 else [0,100,100,98,98]
            self.assertEqual(fill(np.array([first]),100,s,.01,'trail'),(1,100+2*s,'expiry'))
            second = [0,100+2*s,102,98,100]
            self.assertEqual(fill([first,second],100,s,.01,'trail'),(1,100+s,'moving'))

    def test_account_occupation(self):
        x = pd.DataFrame(dict(i=[10,13,14,18],free=[15,17,20,22]))
        np.testing.assert_array_equal(execute(x,[True]*4),[True,False,True,False])
        np.testing.assert_array_equal(execute(x,[False,True,True,True]),[False,True,False,True])

    def test_funding_at_exit_not_at_entry(self):
        tape = np.full((110,10),100.)
        tape[:,0] = ORIGIN+np.arange(110)*STEP
        fees = pd.DataFrame(dict(mark=[100.],rate=[.001]),index=[ORIGIN+SLOT])
        ev = pd.DataFrame(dict(i=[88,89,94],side=[1,-1,1]))
        p = price(ev,tape,fees,[.01]*3,'m30')
        np.testing.assert_allclose(p.funding,[0.,10.,0.])
        np.testing.assert_allclose(p.net,[-14.,-4.,-14.])

    def test_ranking_uses_the_weaker_fold_and_both_counts(self):
        x = pd.DataFrame([
            ('bracket','a',7,20,5,30), ('m60','b',9,17,1,35),
            ('h4','c',12,12,2,5), ('m30','d',8,15,10,40)],
            columns=['mode','rule','n1','n2','weaker','total'])
        self.assertEqual(key_order(x),(('h4','c'),True))
        self.assertEqual(key_order(x.iloc[:1]),(('m30','all_signals'),False))

    def test_no_future_rows_and_boundary_purge(self):
        ev,b,_,r,_ = inputs(60)
        z = context(b,r)
        end = START+30*D+7
        cut = context(b[:end],r)
        pd.testing.assert_frame_equal(cut.iloc[START:],z.iloc[START:end])
        data = build(ev,z)
        first,_ = window(ev,data,0,30)
        self.assertTrue((first.i+49<=START+30*D).all())
        self.assertEqual(len(first),334)

    def test_display_volume_is_a_multiple(self):
        t = pd.DataFrame(dict(t=[ORIGIN],entry=[100],side=[1],risk=[.01]))
        x = pd.DataFrame(dict(volume=[np.log(1.5)],flow=[.2],atr=[.01],short21=[0]))
        out = details(t,[True],[True],x,pd.DataFrame({'volume':[True]}))
        self.assertAlmostEqual(out.volume_ratio.iloc[0],1.5)


if __name__=='__main__':
    unittest.main()
