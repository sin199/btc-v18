"""Fixed calendar, direction disagreements and block ratio boundary checks."""
import unittest
import numpy as np
import pandas as pd
from .timing_waves import lookup
from .timing_grade import disagreements,turnover
from .compare import ratios


class OutcomeChecks(unittest.TestCase):
    def test_boundaries(self):
        times=np.array([0,3_600_000,7_200_000])
        pos,keep=lookup(times,180,np.array([479999,480000,1980000,1980001,4080000,10000000]))
        self.assertEqual(keep.tolist(),[False,True,True,False,True,False])
        self.assertEqual(pos[keep].tolist(),[0,0,1])

    def test_reason_categories(self):
        v=pd.DataFrame(dict(t=[1,2],window="primary",lag=180,method="X",d=1,
                            untied=[1,0],no_hit=[0,1],tie=0,first=[1,0],right=[0,1],
                            first_lost=[1,0],recovered=0,joint=0,lead=0,flat=0))
        o=v.assign(method="old",d=[-1,1],first=0,right=1,first_lost=0,recovered=[1,0])
        r=disagreements(pd.concat([v,o])).set_index("group")
        self.assertEqual(r.loc["all","net_right"],-1)
        self.assertEqual(r.loc["all","net_first"],1)
        self.assertEqual(r.loc["touch","n"],1)
        self.assertEqual(r.loc["none","n"],0)

    def test_membership_partition(self):
        u=pd.DataFrame(dict(window="primary",lag=180,t=[0,1,2,3],method="U",up=1,
                            down=0,right=1,first=0,lead=0,joint=0,untied=0))
        z=u.iloc[:2].assign(method="Z")
        f=u.iloc[1:3].assign(method="F")
        r=turnover(pd.concat([u,z,f]))
        self.assertEqual(r[r.reference=="F"].n.tolist(),[1,1,1,1])

    def test_empty_month_can_fail_a_draw(self):
        result=ratios(np.eye(2),np.array([0,3]),np.array([0,5]))
        self.assertTrue(np.isnan(result[0]))
        self.assertEqual(result[1],.6)
