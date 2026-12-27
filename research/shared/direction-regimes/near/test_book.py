from collections import deque
from unittest import TestCase
from near.audit_book import inside,stale


class ContinuityTest(TestCase):
    def test_repeat_confirmation_only_on_tenth(self):
        h=deque(maxlen=10)
        for i in range(9):
            self.assertEqual(stale(h,i*30,(1,4),(i,10)),(False,False))
        self.assertEqual(stale(h,270,(1,4),(22,13)),(True,False))
        self.assertEqual(stale(h,361,(1,4),(23,14)),(False,False))

    def test_no_stale_if_both_constant_or_notional_changes(self):
        for spread in [0,1]:
            h=deque(maxlen=10)
            for i in range(15):
                self.assertEqual(stale(h,30*i,(1,i*spread),(3,i*spread)),(False,False))

    def test_range_equality(self):
        self.assertTrue(inside(10000,10000,(100,9975),(100,10025)))
        self.assertFalse(inside(10000,10000,(100,9974),(100,10025)))
        self.assertFalse(inside(10000,10000,(100,9975),(100,10026)))
        self.assertFalse(inside(10000,10000,(100,10006),(100,10025)))
        self.assertFalse(inside(10000,10000,(100,9975),(100,9994)))
