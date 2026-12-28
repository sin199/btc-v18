"""Edges for direct raw-day checks. No network or nonstandard dependencies."""
import unittest
from .spotcheck import touch, lookup, boundaries, catalog, schedule


class Direct(unittest.TestCase):
    def test_calendar(self):
        table = catalog()
        self.assertEqual(len(boundaries(table)),14)
        before,after = "2025-03-07","2025-03-10"
        x,y = (schedule(k,table[k]) for k in (before,after))
        self.assertEqual(y[0]-x[0],71*3600000)
        self.assertEqual(y[1]-y[0],3600000)

    def test_receipt_time_and_gap(self):
        rows = [(920,2,True,True),(1000,3,True,False),(1999,6,True,True),
                (2300,4,False,False),(11000,7,False,True)]
        self.assertEqual(lookup(rows,1000,None),(3,1000,1))
        self.assertEqual(lookup(rows,1000,False),(4,2300,1))
        self.assertEqual(lookup(rows,2000,False),(4,2300,0))
        self.assertEqual(lookup([rows[-1]],1000,None),(0,0,0))
        self.assertEqual(lookup(rows,2000,True),(0,0,1))

    def test_twenty_basis_points_and_simultaneous(self):
        rows = [(1000,1001,True,False),(2000,1002,True,False),(2999,998,False,False)]
        self.assertEqual(touch(rows,1000,2000,1000),(-1,0))
        self.assertEqual(touch(rows,1000,3000,1000),(1,0))
        self.assertEqual(touch(rows,1000,2999,1000),(1,1))
        self.assertEqual(touch(rows,1000,3000,0),(-1,0))
        self.assertEqual(touch(rows,1000,3000,1001),(1,-1))

    def test_print_order_within_a_millisecond(self):
        rows = [(2000,1000,False,False),(2000,1005,False,False)]
        self.assertEqual(lookup(rows,2000,None),(1000,2000,0))
        self.assertEqual(touch(rows,2000,3000,1000),(0,1))


if __name__=="__main__":
    unittest.main()
