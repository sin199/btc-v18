import unittest
from lock_reaction import minute,np,ADDED


class ReactionTest(unittest.TestCase):
    def test_mirror_and_gap(self):
        data = np.array([[100,105,99,104],[100,101,95,96],[100,100,100,100],[100,102,0,101]])
        a = minute(np.array([103,102,100,101]),np.array([98,97,100,99]),np.full(4,100),
                   data,np.array([1,-1,1,-1]))
        np.testing.assert_allclose(a[ADDED].values[0],a[ADDED].values[1])
        np.testing.assert_allclose(a[ADDED].values[0],[400,.8,.2,.4,.2,2/3])
        self.assertTrue(a[ADDED].iloc[2].eq(0).all())
        self.assertEqual(a.valid1.tolist(),[True,True,True,False])

    def test_return_inside(self):
        a = minute(np.array([105]),np.array([95]),np.array([100]),np.array([[100,106,99,102]]),np.array([1]))
        self.assertAlmostEqual(a.overshoot.iat[0],.1)
        self.assertAlmostEqual(a.break_close.iat[0],-.3)


if __name__=='__main__':
    unittest.main()
