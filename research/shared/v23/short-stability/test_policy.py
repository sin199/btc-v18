"""Small boundary checks supplementing the two-venue replication."""
import unittest
import numpy as np
import pandas as pd
from freeze_policy import admit,past_losses,rank


class Policy(unittest.TestCase):
    def test_reject_tie_or_sparse(self):
        good = (100,-np.ones(4),0)
        self.assertEqual(admit(good,(100,np.array([-1.,0,2,-1]),0)),9)
        self.assertEqual(admit((99,-np.ones(4),0),good),0)
        self.assertEqual(admit(good,(99,-np.ones(4),0)),0)

    def test_unmatured_does_not_consult_market(self):
        q = pd.DataFrame({'ix':[0,0,1],'year':[2022]*3,'bar':[276,287,288]})
        n,err,stamp = past_losses(q,None,0,1,{})
        self.assertEqual((n,stamp),(0,0))
        np.testing.assert_array_equal(err,np.zeros(4))

    def test_first_equal_crossing_and_past_only(self):
        ix = [*range(90),90,90,90,91]
        q = pd.DataFrame({'ix':ix,'t':np.arange(len(ix))})
        for later in [0.1,0.999]:
            s = np.array([*range(90),56,57,100*later,58],float)[:,None]/100
            chosen,cuts = rank(q,s,90,92)
            np.testing.assert_array_equal(cuts[90:93,0],[.57]*3)
            np.testing.assert_array_equal(chosen[90:93,0],[False,True,False])
            self.assertEqual(cuts[-1,0],.58 if later>.57 else .57)

    def test_insufficient_completed_days(self):
        # 32 previous maxima. Today cannot provide its own 33rd observation.
        q = pd.DataFrame({'ix':[*range(58,90),90],'t':np.arange(33)})
        chosen,cuts = rank(q,np.ones((33,1)),90,91)
        self.assertTrue(np.isinf(cuts).all())
        self.assertFalse(chosen.any())


if __name__=='__main__':
    unittest.main()
