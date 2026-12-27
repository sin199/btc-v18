import unittest
import pandas as pd
from .whole import estimates,date


class WholeDayTests(unittest.TestCase):
    def test_no_double_count(self):
        a=pd.DataFrame(dict(right=[True,True,False,False,True],
                            day_diff=[False,True,True,False,False],
                            local_diff=[False,True,False,False,False],
                            missing=[False,False,True,False,False]))
        a['any_problem']=a.day_diff|a.local_diff|a.missing
        z=estimates(a)
        self.assertEqual((z['exposed'],z['floor'],z['ceiling']),(2,2,4))
        self.assertTrue(z['possible'])
        a['any_problem']=False
        self.assertFalse(estimates(a)['possible'])

    def test_calendar_edge(self):
        self.assertEqual(date(1704067200000),'2024-01-01')
        self.assertEqual(date(1704067199999),'2023-12-31')
