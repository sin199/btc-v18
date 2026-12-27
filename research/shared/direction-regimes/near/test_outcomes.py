from unittest import TestCase
import numpy as np

from near.inputs import TEST
from near.outcomes import sweep
from spot.prints.quote import barrier


class PricesTest(TestCase):
    def test_ten_second_window(self):
        data=np.zeros((1,2220,14),dtype=np.int64)
        data[0,189,:2]=[TEST+189999,10100]
        data[0,190,:2]=[TEST+190000,9998]
        data[0,1990,:2]=[TEST+1990000,9997]
        f=sweep(np.array([TEST]),data).set_index('lag')
        self.assertEqual((f.at[180,'entry'],f.at[180,'end']),(10100,0))
        self.assertEqual((f.at[180,'entry_wait_ms'],f.at[180,'end_wait_ms']),(9999,-1))
        self.assertEqual(f.at[181,'end'],9997)
        self.assertEqual(f.at[181,'entry'],10100)
        self.assertEqual(f.at[190,'entry'],9998)
        self.assertEqual(f.at[191,'entry'],0)

    def test_empty_second_and_tie(self):
        x=np.zeros((3,8,14),dtype=np.int64)
        x[0,0,2:4]=[10020,10020]
        x[0,1,2:4]=[10020,9980]
        x[1,3,2:4]=[10019,9980]
        x[0,1,7]=x[1,3,7]=1
        step,sign=barrier(x,np.array([10000]*3))
        np.testing.assert_array_equal(step,[1,3,-1])
        np.testing.assert_array_equal(sign,[0,-1,0])
