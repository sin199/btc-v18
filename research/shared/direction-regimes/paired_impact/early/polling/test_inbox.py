"""Boundary and missing-quote fixtures for queue delivery."""
import unittest
import numpy as np

from .inbox import schedule
from .marks import first, direction


class Calendar(unittest.TestCase):
    def test_one_second(self):
        T = np.array([240000,300000,360000,420000,480000])
        prompt,e = schedule(T,0,0)
        late,h = schedule(T,0,1)
        self.assertEqual(prompt.tolist(),[300000,600000,600000,600000,600000])
        self.assertEqual(late.tolist(),[600000]*5)
        self.assertEqual(e.tolist(),[1,5,4,3,2])
        self.assertEqual(h.tolist(),[5,4,3,2,1])

    def test_repeated_boundaries_across_midnight(self):
        t = np.array([86340000,86400000,86460000])
        self.assertEqual(schedule(t,0,1)[0].tolist(),[86700000]*3)
        self.assertEqual(schedule(t,2,0)[0].tolist(),[86520000]*3)
        all_states = [schedule(t,p,0)[1] for p in range(5)]
        self.assertTrue((np.sum(np.array(all_states)==1,axis=0)==1).all())

    def test_no_crossing_on_empty_bar_or_exactly_ten_seconds(self):
        paths = np.zeros((2,11,5),dtype=int)
        paths[0,9] = [9900,1000,1002,999,1]
        paths[1,10] = [10000,800,802,798,1]
        self.assertEqual(first(paths,0).tolist(),[[9900,1000],[0,0]])
        when,d = direction(paths,np.array([1000,800]))
        self.assertEqual(when.tolist(),[9,10])
        self.assertEqual(d.tolist(),[1,0])
        self.assertEqual(direction(paths,np.zeros(2,dtype=int))[0].tolist(),[-1,-1])


if __name__=="__main__":
    unittest.main()
