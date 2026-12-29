"""Boundary, subgroup, matched raw pairs and unequal coverage tests."""
import unittest
import numpy as np
import pandas as pd
from .chronology_grade import draws,link,lookup,dates,M


class ChronologyGrade(unittest.TestCase):
    def test_two_monthly_denominators(self):
        p=np.array([[0,0],[1,2],[1,1]])
        q=np.array([[1,1],[1,2],[0,0]])
        ids=np.array([[0,0,0],[1,0,2],[2,2,2]])
        c=draws(p,q,ids)
        self.assertEqual(c,dict(lo=0,hi=0,usable=1,empty=2))
        q[0]=[0,3]
        c=draws(p,q,ids)
        self.assertAlmostEqual(c["hi"],1/5-2/3)
        self.assertEqual(len(dates()),36)

    def test_early_and_late_limits(self):
        at=np.array([60*M,120*M])
        receipt=at[0]+180000
        index,ok=lookup(at,180,receipt+np.array([5*M-1,5*M,30*M,30*M+1,65*M]))
        self.assertEqual(ok.tolist(),[False,True,True,False,True])
        self.assertEqual(index[ok].tolist(),[0,0,1])

    def test_transitions_before_cooldown(self):
        j=np.arange(2192)
        e=pd.DataFrame(dict(window="primary",lag=180,side=2*(j%2)-1,t=100+j,
                            clocks="V",block=0,arm="P",anchor=0,right=j%2,kept=0,age=0))
        b=e.assign(t=10000+j,arm="Q",anchor=e.t,right=1-e.right,age=120,kept=1)
        one=pd.concat([e,b],ignore_index=True)
        table=link(pd.concat([one,one.assign(lag=360)],ignore_index=True))
        self.assertEqual(table.loc[table.side=="all","kept_both"].sum(),0)
        self.assertEqual(table.loc[table.side=="long","delta"].tolist(),[-1,-1])
        self.assertEqual(table.loc[table.side=="short","delta"].tolist(),[1,1])
