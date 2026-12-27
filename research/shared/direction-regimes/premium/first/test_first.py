import unittest
import numpy as np
import pandas as pd
from .measure import path_grade,stats,paired
from .check import compare


class Opening(unittest.TestCase):
    def test_first_can_disagree(self):
        g=pd.DataFrame(dict(t=[0,0,1,1],lag=[180,360]*2,direction=[1,1,-1,-1],
                            pre_sec=[-1,0,-1,-1],hit_sec=[300,500,25,900],first_side=[1,-1,-1,1],
                            entry=100000,end=[99990,100010,99990,100010]))
        x=path_grade(g)
        a=stats(x)
        self.assertEqual((a['n'],a['same'],a['waiting_ok'],a['lost_direction'],a['recovered']),
                         (4,2,1,1,1))
        self.assertEqual((a['opposite'],a['strict']),(2,0))
        self.assertTrue(paired(x).one_flip.all())

    def test_all_unresolved(self):
        g=pd.DataFrame(dict(t=[0,1,2],lag=180,direction=[-1,1,1],pre_sec=-1,hit_sec=[-1,700,-1],
                            first_side=0,entry=[100,100,0],end=105))
        a=stats(path_grade(g))
        self.assertEqual((a['none'],a['tie'],a['unknown'],a['of_all']),(1,1,1,0))
        self.assertTrue(np.isnan(a['of_resolved']))

    def test_minute_ambiguity(self):
        k=np.ones((31,2),int)*100000
        k[13]=[100200,99800]
        self.assertEqual(compare(k,1,100000,727,-1)[0],'minute_ambiguous')
        self.assertEqual(compare(k,1,100000,727,0)[0],'both_ambiguous')
        self.assertEqual(compare(k,1,100000,800,1)[0],'different_minute')
        k[13,0]=100199
        self.assertEqual(compare(k,1,100000,727,-1)[0],'same_first')

    def test_first_direction_respects_receipt(self):
        g=pd.DataFrame(dict(t=[0,0],lag=[180,360],direction=1,pre_sec=[-1,-1],hit_sec=[299,300],
                            first_side=1,entry=100000,end=100001))
        a=path_grade(g)
        self.assertEqual(a.waiting_ok.tolist(),[False,True])
        self.assertTrue(paired(a).both_first.iat[0])
