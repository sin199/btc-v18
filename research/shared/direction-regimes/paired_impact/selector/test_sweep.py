"""Boundary fixtures. No archive observations are generated or altered."""
import unittest

import numpy as np
import pandas as pd

from ..delivery import WATCH, measure
from ..independent import Funding
from .audit_sweep import one
from .sweep import stability, compare, COST


class Receipt(unittest.TestCase):
    def test_all_ends_none_and_middle(self):
        truth = np.ones((4,181), bool)
        truth[1,1:180] = False
        truth[2] = False
        truth[3,0] = False
        s = stability(dict.fromkeys(WATCH,truth))
        np.testing.assert_array_equal(s["right_n"], [181,2,0,180])
        np.testing.assert_array_equal(s["right_ends"], [True,True,False,False])
        np.testing.assert_array_equal(s["right_unstable"], [False,True,False,False])
        np.testing.assert_array_equal(s["right_all"], [True,False,False,False])
        np.testing.assert_array_equal(s["right_none"], [False,False,True,False])

    def test_missing_open_close_and_cutoffs(self):
        start = 1750000000000
        for sign in (-1,1):
            stop = start+1800000
            sample = np.array([[10000,start,10000+sign*40,stop,-1,300,sign],
                               [10000,start,10000+sign*40,stop,-1,299,sign],
                               [0,0,10000,stop,-1,-1,0],
                               [10000,start,0,0,-1,999,sign],
                               [10000,start,10000,stop,-1,550,0],
                               [10000,start,10000+sign*40,stop,4,301,sign]])
            vect = measure(sample[None],np.array([sign]))
            checks = [v for k,v in one(sample,sign,Funding())]
            for test in (*WATCH,"first_fast","first_wrong","pre_move","tie","missing","no_entry"):
                np.testing.assert_array_equal(vect[test][0],[r[test] for r in checks])
            np.testing.assert_array_equal(vect["early"][0],[1,0,0,0,0,0])
            self.assertTrue(np.isnan(vect["net_bp"][0,2:4]).all())

    def test_same_time_and_proper_denominators(self):
        def row(method,n):
            values = dict.fromkeys(WATCH,2) | dict.fromkeys(COST,3.5)
            return dict(window="primary",clock="L",group="all",lag=180,method=method,n=n,**values)
        frame = pd.DataFrame([row("MM",3),row("FF",5)])
        self.assertAlmostEqual(compare(frame).iloc[0].right_diff,4/15)
        frame.loc[1,"lag"] = 181
        with self.assertRaises((AssertionError,ValueError,RuntimeError)):
            compare(frame)
