"""Boundary, mirror and truncated-input checks on synthetic five-minute prices."""
import unittest

import numpy as np
import pandas as pd

from trend import select


def fixture(side, close=106., opening=100.):
    b = pd.DataFrame(dict(t=np.arange(144)*300_000, o=100., h=110., l=90., c=100., v=1.))
    b.loc[48,"o"] = opening
    b.loc[84:95,["h","l"]] = [125.,75.]
    b.loc[95,"c"] = close
    if side==-1:
        b[["o","h","l","c"]] = 200-b[["o","l","h","c"]].to_numpy()
    return b


class TestTrend(unittest.TestCase):
    def test_mirrors(self):
        for regime in ("trend","expansion"):
            for s in (-1,1):
                for close,opening,why in [
                    (106,100,"pass"),(105,105,"no_progress"),(103,104,"no_progress"),
                    (100,96,"weak_close"),(99,96,"weak_close"),(110,100,"extended"),
                    (112,100,"extended")]:
                    with self.subTest(regime=regime,side=s,close=close,opening=opening):
                        self.assertEqual(select(fixture(s,close,opening),95,s,regime),(why=="pass",why))

    def test_decimal_midpoint_tie(self):
        # 100.15 is exactly midway between 100.1 and 100.2.
        for s in (-1,1):
            b = fixture(s)
            b.loc[48:83,["o","h","l","c"]] = [100.15,100.2,100.1,100.15]
            b.loc[48,"o"] = 100.1 if s==1 else 100.2
            b.loc[95,"c"] = 100.15
            self.assertEqual(select(b,95,s,"trend"),(False,"weak_close"))

    def test_window_cut_and_last_observation(self):
        for s in (-1,1):
            b = fixture(s)
            expected = (True,"pass")
            self.assertEqual(select(b.iloc[:96],95,s,"trend"),expected)
            self.assertEqual(select(b.iloc[48:96].reset_index(drop=True),47,s,"trend"),expected)
            b.loc[:47,"h"] = np.nan
            b.loc[96:,"l"] = np.nan
            self.assertEqual(select(b,95,s,"trend"),expected)
            b.loc[95,"c"] = 100+s*10
            self.assertEqual(select(b,95,s,"trend"),(False,"extended"))

    def test_extreme_on_last_reference_bar(self):
        b = fixture(1,112)
        # Row 84 begins the last hour and cannot alter the reference.
        self.assertEqual(select(b,95,1,"expansion"),(False,"extended"))
        b.loc[83,"h"] = 113.
        self.assertEqual(select(b,95,1,"expansion"),(True,"pass"))

    def test_input(self):
        b = fixture(1)
        self.assertEqual(select(b,46,1,"trend"),(False,"warmup"))
        for row,key,value in [(48,"v",0), (95,"v",0), (85,"h",99), (70,"t",0), (90,"o",np.nan)]:
            with self.subTest(row=row,key=key):
                x = b.copy()
                x.loc[row,key] = value
                self.assertEqual(select(x,95,1,"trend"),(False,"bad_data"))
        for args in [(95,1,"range"),(95,0,"trend"),(144,1,"trend"),(-1,1,"trend")]:
            with self.assertRaises(ValueError):
                select(b,*args)


if __name__ == "__main__":
    unittest.main()
