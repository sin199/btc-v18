"""Only synthetic candles and settlement rates are used in the clock checks."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from states6 import SLOT, TOL_BP, states

ORIGIN = 1577836800000
T = ORIGIN+100*SLOT  # exactly 200 complete four-hour bars
STEP = 300_000


def previous(name):
    path = Path(__file__).resolve().parents[1]/"v21-funding"/(name+".py")
    spec = spec_from_file_location(name, path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def tape(side=1):
    c = np.repeat(1000.+side*np.arange(264),48)
    bars = pd.DataFrame(dict(t=ORIGIN+np.arange(len(c))*STEP,o=c,h=c+1,l=c-1,c=c,v=1.))
    slots = {T+k*SLOT:(0.,1000.,"mark") for k in range(-93,32)}
    return bars,slots


class EightHour(unittest.TestCase):
    def test_grid_and_mirror(self):
        for s in (-1,1):
            bars,slots = tape(s)
            for k in range(1,4):
                slots[T-k*SLOT] = (-s*.0001,1000.,"mark")
            out = states(bars,slots,T,T+3*SLOT)
            self.assertEqual(out.columns.tolist(),["t","trend","tilt","side","recent_bp","normal_bp",
                                                  "close","adx14"])
            self.assertEqual(out.t.dtype,np.int64)
            np.testing.assert_array_equal(out.t,T+np.arange(3)*SLOT)
            np.testing.assert_array_equal(out.close,1000+s*np.arange(199,204,2))
            np.testing.assert_array_equal(out.trend,s)
            np.testing.assert_array_equal(out.side,s)
            np.testing.assert_allclose(out.recent_bp,-s*np.array([1,2/3,1/3]))

    def test_daily_equivalence_and_prefix(self):
        bars,slots = tape()
        rng = np.random.default_rng(2106)
        for k in slots:
            slots[k] = (rng.normal()/10000,1000.,"mark")
        out = states(bars,slots,T,T+30*SLOT)
        daily = previous("trend5").signals(bars)
        daily = daily.loc[T:T+30*SLOT-1]
        old = previous("funding5").select(daily,pd.Series({k:v[0] for k,v in slots.items()}))
        day = out[out.t%(3*SLOT)==0].set_index("t")
        pd.testing.assert_frame_equal(old[day.columns],day,check_exact=True)
        for n in (0,1,6,19,29):
            cut = T+n*SLOT
            subset = {k:v for k,v in slots.items() if k<cut}
            observed = states(bars[bars.t<cut],subset,T,cut+SLOT)
            pd.testing.assert_frame_equal(observed,out.iloc[:n+1],check_exact=True)

    def test_windows_ties_and_no_current_funding(self):
        bars,slots = tape()
        for n in range(4,94):
            slots[T-n*SLOT] = ((1 if n<=48 else 3)/10000,1000.,"mark")
        for n,r in enumerate([4,1,-2],1):
            slots[T-n*SLOT] = (r/10000,1000.,"mark")
        slots[T] = (np.nan,1000.,"mark")
        x = states(bars,slots,T,T+SLOT).iloc[0]
        self.assertAlmostEqual(x.normal_bp,2)
        self.assertAlmostEqual(x.recent_bp,1)
        self.assertEqual((x.tilt,x.side),(1,1))
        for gap,tilt in [(0.,0),(TOL_BP,0),(-TOL_BP,0),(2*TOL_BP,-1),(-2*TOL_BP,1)]:
            rates = {T-k*SLOT:((gap if k<=3 else 0)/10000,1.,"mark") for k in range(1,94)}
            row = states(bars,rates,T,T+SLOT).iloc[0]
            self.assertEqual((row.tilt,row.side),(tilt,max(tilt,0)))

    def test_rejects_incomplete_history_and_invalid_bounds(self):
        bars,slots = tape()
        for start,end in [(T-SLOT,T),(T+STEP,T+SLOT),(T,T+STEP),(T,T)]:
            with self.assertRaises(ValueError):
                states(bars,slots,start,end)
        for bad in (bars.iloc[:9599],bars.drop(index=22).reset_index(drop=True)):
            with self.assertRaises(ValueError):
                states(bad,slots,T,T+SLOT)
        for k in (0,1,3,4,93):
            rates = slots.copy()
            del rates[T-k*SLOT]
            with self.assertRaises(ValueError):
                states(bars,rates,T,T+2*SLOT)
        slots[T-SLOT] = (np.inf,1.,"mark")
        with self.assertRaises(ValueError):
            states(bars,slots,T,T+SLOT)


if __name__=="__main__":
    unittest.main()
