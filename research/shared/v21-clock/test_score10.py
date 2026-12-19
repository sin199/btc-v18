"""Small fixtures covering denominators, attribution, block edges and exits."""
import unittest
import numpy as np
import pandas as pd

from score10 import diagnostics, portfolio
from primary10 import bootstrap, paired, ratios
from effects10 import switches, decompose


def sample():
    x = pd.DataFrame([[1,1,1,1,1,1],[1,1,1,0,1,1],[0,1,1,1,1,0],[0,0,0,0,0,0]],
                     columns="trend0 trend4 fund0 fund4 memory0 memory4".split(),dtype=bool)
    x = pd.concat([x,switches(x)],axis=1)
    x["peak"] = True
    for k in ["early","wait","late","cut"]:
        x[k+"_funded"] = [1.,-3.,5.,np.nan]
        x[k+"_gross"] = [2.,-2.,6.,np.nan]
        x[k+"_funding"] = 0.
    pay = x.filter(regex=r"^s[01]{3}$")
    return pd.concat([x,decompose(pay.mul(x.late_funded.fillna(0.),axis=0))],axis=1)


class Score(unittest.TestCase):
    def test_zero_vs_missing(self):
        x = sample()
        np.testing.assert_array_equal(paired(x).sum(),[6.,8.,8.,2,4])
        x.loc[1,"late_funded"] = np.nan
        x.loc[2,"early_funded"] = np.nan
        np.testing.assert_array_equal(paired(x).sum(),[6.,5.,5.,2,3])
        x.loc[0,"early_funded"] = np.nan
        np.testing.assert_array_equal(paired(x).sum(),[5.,5.,5.,1,2])

    def test_switch_accounting(self):
        records = list(portfolio(sample()))
        changed = [row["contribution"] for name,row in records if name=="changes"]
        self.assertEqual(changed,[0.,3.,5.])
        self.assertEqual(records[0][1]["reselect"],3.)
        self.assertEqual(records[1][1]["per_slot"],-.5)

    def test_block_truncation(self):
        days = np.arange(29*5,dtype=float).reshape(29,5)
        result = bootstrap(days)
        second = np.random.default_rng(2110).integers(29,size=(10000,2))
        # Day before first start omitted, final start counted once.
        direct = days.sum(axis=0)-days[second[:,0]-1]+days[second[:,1]]
        np.testing.assert_allclose(result,ratios(direct))
        self.assertTrue(np.isnan(bootstrap(np.zeros((31,5)))).all())

    def test_cut(self):
        x = sample()
        x.loc[:1,"trend4"] = False
        x.loc[1,"peak"] = False
        x.loc[0,"cut_funded"] = 4.
        x.loc[1,"cut_funded"] = -7.
        y = [r for k,r in diagnostics(x) if k=="exits" and r["stage"]=="repeat"]
        self.assertEqual([r["trigger"] for r in y],[2,1])
        self.assertEqual([r["delta"] for r in y],[-.5,1.5])
