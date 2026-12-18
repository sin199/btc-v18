"""Synthetic causality, quote availability and time alignment checks."""
import unittest

import pandas as pd

from entry7 import entry_check

F = 300_000
T = 96*F


def sample():
    return pd.DataFrame(dict(t=[T+k*F for k in range(-2,4)],
                             c=[103.,100.,101.,99.,97.,90.],
                             o=[102.,103.,100.,95.,94.,92.], v=1.))


class Entry7Test(unittest.TestCase):
    def test_direction_and_equal_close(self):
        b = sample()
        self.assertEqual(entry_check(b,T,1),
                         dict(follow=True, move_bp=100., entry5=95., entry10=94.,
                              close0=100., confirmation_ok=True))
        x = entry_check(b,T,-1)
        self.assertFalse(x["follow"])
        self.assertEqual(x["move_bp"], -100.)
        b.loc[2,"c"] = 99.
        self.assertTrue(entry_check(b,T,-1)["follow"])
        b.loc[2,"c"] = 100.
        for side in (-1,1):
            self.assertFalse(entry_check(b,T,side)["follow"])

    def test_ignore_future_for_confirmation(self):
        b = sample()
        expected = entry_check(b,T,1)
        b.loc[3:, "o"] = [202., 401., 900.]
        b.loc[3:, "c"] = float("nan")
        self.assertEqual(entry_check(b,T,1), dict(expected,entry5=202.,entry10=401.))
        self.assertEqual(entry_check(b.iloc[1:5],T,1), dict(expected,entry5=202.,entry10=401.))

    def test_zero_volume(self):
        for k in (1,2):
            b = sample()
            b.loc[k,"v"] = 0
            x = entry_check(b,T,1)
            self.assertFalse(x["confirmation_ok"])
            self.assertFalse(x["follow"])
            self.assertEqual(x["move_bp"], 0.)
        for k in (3,4):
            b = sample()
            b.loc[k,"v"] = 0
            with self.assertRaises(ValueError):
                entry_check(b,T,1)

    def test_exact_quotes_only(self):
        b = sample()
        for rows,t,side in [(b,T+1,1),(b,T,0),(b.iloc[:4],T,1),(b.iloc[2:],T,-1),
                            (b.drop(index=3),T,1)]:
            with self.assertRaises(ValueError):
                entry_check(rows,t,side)
        b.loc[3,"o"] = float("nan")
        with self.assertRaises(ValueError):
            entry_check(b,T,1)


if __name__=="__main__":
    unittest.main()
