"""Include late prints, overnight carry into an empty second and the single right endpoint."""
import unittest
import numpy as np
import pandas as pd

from .millis_cover import envelope,unresolved


class Envelope(unittest.TestCase):
    def test_late_tick(self):
        x=np.zeros((3,2220,14),dtype=np.int64)
        x[:,:,[1,2,3]]=100
        x[:,:,7]=1
        x[0,180,3]=94
        x[1,2159,2]=104
        x[2,2160,2]=120
        p=np.full((3,181),100)
        r=pd.DataFrame(envelope(x,p,p))
        self.assertEqual(r.cover_max.tolist(),[6,4,0])
        self.assertEqual(unresolved(r).tolist(),[True,True,False])

    def test_next_trade_and_final_point(self):
        x=np.zeros((1,2220,14),dtype=np.int64)
        p=np.full((1,181),100)
        q=p.copy()
        x[0,2159,1:4]=100
        x[0,2159,7]=1
        q[0,-1]=98
        r=pd.DataFrame(envelope(x,p,q))
        self.assertEqual(r.grid_min.tolist(),[-2])
        self.assertEqual(r.cover_min.tolist(),[-2])
        self.assertFalse(unresolved(r).any())
