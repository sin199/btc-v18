import unittest
import numpy as np
from spot.delay.attribution import alternate, groups


class Attribution(unittest.TestCase):
    def test_joint_effect(self):
        a = np.full((5,181),100)
        b = np.full((5,181),104)
        a[[0,2],90] = 104
        b[[1,2],90] = 100
        a[3,90],b[3,90] = 103,101
        x = alternate(a,b,np.ones(5),np.zeros((5,1)),180)
        outcome = groups(x)
        self.assertEqual([outcome[k] for k in ['entry_only','finish_only','either','combined_only','robust']],
                         [1,1,1,1,1])
        self.assertEqual(outcome['joint_lost'],4)
        self.assertEqual(outcome['joint_gained'],0)
        z = alternate(b,a,-np.ones(5),np.zeros((5,1)),360)
        self.assertTrue(x.robust.equals(z.robust))
        self.assertTrue(x.entry_change.equals(z.finish_change))

    def test_missing_stop(self):
        a = np.ones((1,181))
        b = a.copy()
        b[0,1] = 0
        with self.assertRaises(ValueError):
            alternate(a,b,np.ones(1),np.zeros((1,1)),180)
