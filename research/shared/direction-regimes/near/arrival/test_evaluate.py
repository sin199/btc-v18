import unittest
import numpy as np
import pandas as pd
from near.arrival.evaluate import confusion,split


class Freshness(unittest.TestCase):
    def test_unknown_and_known_are_outside_the_forecast(self):
        f=pd.DataFrame({'state':['unknown','moved','inside','near','near','inside']})
        sub=confusion(f,np.array([False,True,True,True,False,False]))
        self.assertEqual(sub['pending'],4)
        self.assertEqual(sub['actual'],3)
        self.assertEqual([sub[k] for k in ('tp','fp','fn','tn')],[1]*4)
        self.assertEqual(sub['base_rate'],.5)
        self.assertEqual(dict(split(f))['not_moved'].sum(),4)

    def test_no_near_is_undefined(self):
        f=pd.DataFrame({'state':['inside','moved']})
        row=confusion(f,np.array([False,True]))
        self.assertTrue(np.isnan(row['near_rate']) and np.isnan(row['recall']))
