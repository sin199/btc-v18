import random
import unittest
from itertools import product
from .test_count import brute
from .verify import exact, ceiling


class VerifyBounds(unittest.TestCase):
    def test_all_signs(self):
        rng=random.Random(912271)
        choices=list(product([True,False],[-1,1],[-1,0,1],[-1,0,1]))
        data=[rng.choices(choices,k=rng.randint(1,8)) for _ in range(220)]
        data.extend([[(True,1,1,-1)]*4,[(False,-1,0,1)]*4,
                     [(False,-1,1,1)]*6+[(True,1,-1,-1)]*3])
        for cases in data:
            want=brute(cases,1)
            got=ceiling(cases)[0],exact(cases),exact(cases,True,1)
            self.assertEqual(got,want,cases)
