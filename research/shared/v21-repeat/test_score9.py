import unittest

import numpy as np
import pandas as pd

from score9 import basic, matched, samples


class Tests(unittest.TestCase):
    def setUp(self):
        self.g = pd.DataFrame(dict(t=[1,2,3,4,5],episode=[1,1,3,4,5],chosen=[True,True,False,False,True],
            prior=[1,2,1,1,1],funded=[40.,10.,8.,20.,-20.],status="fill",stress_funded=0.,gross=0.,funding=0.))
        self.p = pd.DataFrame(dict(t=[1,1,2],control_t=[3,4,3]))

    def test_shared_control_with_an_unmatched_target(self):
        x,detail = matched(self.g,self.p)
        self.assertEqual(x["controls"],2)
        self.assertEqual(x["max_reuse"],2)
        self.assertEqual(x["gap"],14.)
        self.assertEqual(x["effective_controls"],1.6)
        np.testing.assert_allclose(detail.delta,[26,2])

    def test_resampling_reweights_both_legs(self):
        draws = np.array([[1,1,1,1],[2,1,0,1],[1,0,3,0],[1,0,0,3]])
        sample = samples(self.g.set_index("t"),self.p,draws)
        np.testing.assert_allclose(sample,[[10,14,10],[16,17,20],[25,20,40],[-2,np.nan,-5]])

    def test_concentration_uses_whole_episode(self):
        a = basic(self.g)
        self.assertEqual(a["ex_two"],-6.)
        self.assertEqual(a["ex_top3"],-6.)
        self.assertEqual(a["segments"],4)
        self.assertAlmostEqual(a["equal_episodes"],8.25)


if __name__=="__main__":
    unittest.main()
