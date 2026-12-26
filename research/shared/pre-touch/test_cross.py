import numpy as np
import pandas as pd
import unittest
from cross import target


class Passage(unittest.TestCase):
    def test_time_edges_and_reversal(self):
        line=np.arange(6)*36
        p=np.ones((240,9))
        p[:,1:5]=99.5
        b=pd.DataFrame({'i':line,'a':[1,1,-1,1,1,1],'H':10000,'L':9900})
        p[line+32,1]=[100,100,99,100,99,100]
        p[line+[6,7,31,32,8,7],2]=100
        p[line[2]+31,3]=99
        p[line[5]+10,5]=0
        ok,y=target(b,p)
        self.assertEqual(ok.tolist(),[True]*5+[False])
        self.assertEqual(y['D'][ok].tolist(),[True]*4+[False])
        self.assertEqual(y['C'][ok].tolist(),[False,True,True,False,False])


if __name__=='__main__':
    unittest.main()
