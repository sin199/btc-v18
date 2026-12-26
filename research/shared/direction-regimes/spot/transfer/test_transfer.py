"""Checks with synthetic labels and amounts. No transfer outcomes read."""
import unittest
from unittest.mock import patch

import pandas as pd
import numpy as np

from spot.source import STEP
from spot.judgment import MONTHS
from spot.transfer.archive import clocks, slots, LENGTH
from spot.transfer.checkpoints import settle
from spot.transfer.evaluate import arms, intervals, decide, wilson


class Confirm(unittest.TestCase):
    def test_slots(self):
        a = clocks()
        all_seconds = np.concatenate([t+np.arange(start,start+v-u)*1000
                                      for group in slots().values() for t,u,v,start in group])
        self.assertEqual(len(a),631)
        np.testing.assert_array_equal(all_seconds.reshape(631,LENGTH),a.t.to_numpy()[:,None]+np.arange(LENGTH)*1000)

    def test_different_crossings(self):
        at = 480*STEP
        clock = np.array([at-45*STEP,at-15*STEP,at+15*STEP])
        items = [('a',dict(fee=np.array([[at,-.001]]),mark=np.array([[at-STEP,15000.]])))]
        with patch('spot.transfer.checkpoints.minute_sources',return_value=items):
            incident, charge = settle(clock,None)
        np.testing.assert_array_equal(incident,[False,True,False])
        np.testing.assert_array_equal(charge,[0,-15,0])
        with patch('spot.transfer.checkpoints.minute_sources',return_value=items*2):
            with self.assertRaises(ValueError):
                settle(clock,None)

    def test_fixed_sign(self):
        f = pd.DataFrame(dict(G=[-2,-1,4],A=[1,1,-1],B=[1,-1,-1],prior15=[0,1,-1],
                              prior90=[1,-1,0],F=[1,0,0],short_rest=[0,1,0],
                              A_conflict=[1,1,0],long_conflict=[0,0,1]))
        t = arms(f)
        a,m = t['F']
        self.assertEqual(a[m].tolist(),[-1])
        self.assertEqual(t['B_on_F'][0][m].tolist(),[1])
        self.assertEqual(t['always_down_on_F'][0][m].tolist(),[-1])
        self.assertFalse((t['short_rest'][1]&m).any())

    def test_no_samples(self):
        self.assertTrue(np.isnan(wilson(0,0)).all())
        low,high = wilson(19,24)
        self.assertTrue(.59<low<.60 and .90<high<.92)
        f = pd.DataFrame([dict(sample=s,lag=d,reference='any',month=m,model=k,
                          sent=int(k=='short_rest'),n=int(k=='short_rest'),right=0)
                          for s in ['all','far'] for d in [180,360] for k in ['F','short_rest'] for m in MONTHS])
        ci = intervals(f)
        self.assertTrue((ci['empty']==20000).all())
        self.assertFalse(decide(ci,f)['eligible_for_followup'])
        f.loc[f.model=='F',['n','sent','right']] = 1
        g = decide(intervals(f),f)
        self.assertTrue(g['eligible_for_followup'])
        self.assertFalse(g['joint_goal'])
        f.loc[f.model=='F',['n','sent','right']] = [20,20,14]
        self.assertTrue(decide(intervals(f),f)['joint_goal'])
        f.loc[(f.model=='F') & (f['sample']=='far'),'right'] = 0
        self.assertFalse(decide(intervals(f),f)['eligible_for_followup'])
