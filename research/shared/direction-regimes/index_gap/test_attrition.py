import unittest
import numpy as np
import pandas as pd

from .attrition import counts,categories,FILTERS,LOSSES


class Attrition(unittest.TestCase):
    def test_edges(self):
        r=counts(np.array([0,1,4,9,10,15]),np.array([0,1,2,11]),np.array([9,9,3,15]))
        self.assertEqual(r.tolist(),[4,3,0,1])

    def test_first_missing_only(self):
        cases=pd.DataFrame([[int(i<j) for i in range(len(FILTERS))]
                            for j in range(len(FILTERS)+1)],columns=FILTERS)
        self.assertEqual(categories(cases,LOSSES).tolist(),[*LOSSES,"covered"])
