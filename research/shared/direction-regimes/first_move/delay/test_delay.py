import unittest
import numpy as np
import pandas as pd
from .scan import outcomes,stability
from .check import labels


class Robust(unittest.TestCase):
    def test_interior(self):
        truth=np.array([[1,1,1],[1,-1,1],[1,0,1],[0,1,1],[-1,-1,-1],[-1,-1,-1]])
        sign=np.array([1,1,1,1,0,1])
        self.assertEqual(stability(truth,sign),dict(both=3,interior_loss=2,robust=1,oracle=3))

    def test_each_criterion(self):
        rows=[(100,100,-1,0),(0,100,-1,0),(100,0,13,-1),(100,98,0,0),
              (100,120,1799,1),(100,101,1800,-1)]
        f=pd.DataFrame(rows,columns=['entry','end','hit_sec','side'])
        result=outcomes(f)
        v=list(zip(result['end'],result['first'],strict=True))
        self.assertEqual(v,[(0,0),(0,0),(0,-1),(-1,0),(1,1),(1,0)])
        self.assertEqual(v,[labels(q) for q in f.to_dict('records')])
