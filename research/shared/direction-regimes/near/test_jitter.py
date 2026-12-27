from unittest import TestCase
import numpy as np
from near.jitter import measure


class TestArrival(TestCase):
    def test_missing_is_not_known_wrong_or_variation(self):
        a=np.full((3,181),100)
        b=a+1
        b[0,40]=0
        b[1,50]=98
        a[2,70]=130
        results=list(measure(np.arange(3),a,b,np.array([1,1,1])))
        rolling=results[0][1]
        fixed=results[1][1]
        self.assertEqual(rolling.mixed.tolist(),[0,1,1])
        self.assertEqual(rolling.hidden.tolist(),[0,1,1])
        self.assertEqual(rolling.always.tolist(),[0,0,0])
        self.assertEqual(rolling.missing.tolist(),[1,0,0])
        self.assertEqual(fixed.always.tolist(),[1,1,0])
        self.assertEqual(fixed.mixed.tolist(),[0,0,1])
