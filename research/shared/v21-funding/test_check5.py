"""Construct analytic, synthetic tapes independently of any strategy code."""
import unittest

import numpy as np
import pandas as pd

from check5 import check

F = 300_000
S = F*96
T = 34*3*S


def fixture(trend=1, tilt=1, missing=None):
    # Each successive 4h close is exactly one price unit higher/lower.
    # An SMA-seeded n-period EMA of a ramp lags by (n-1)/2 steps.
    prices = 1000 + trend*np.repeat(np.arange(35*6),48)
    bars = pd.DataFrame(dict(t=np.arange(len(prices))*F, o=prices, h=prices+1,
                             l=prices-1, c=prices, v=1.))
    k = T//F
    bars.loc[k+2, "o"] += 1
    if missing is not None:
        bars.loc[k+missing, "v"] = 0
    price = prices[k-1]
    side = trend if trend==tilt else 0
    why = ("no_trend" if not trend else "flat_rates" if not tilt else
           "pass" if side else "mismatch")
    grid = pd.DataFrame([dict(t=T, trend=trend, adx14=100*abs(trend), close=price,
                              ema20=price-trend*9.5, ema50=price-trend*24.5,
                              ema200=price-trend*99.5, di_plus=50*int(trend>0),
                              di_minus=50*int(trend<0), tilt=tilt, side=side,
                              normal_bp=2., recent_bp=2.-tilt, why=why)])
    # Two distinct middle observations yield a 2 bp median.
    slots = {T-n*S: ((0. if n<=48 else .0004),1000.,"reported") for n in range(4,94)}
    for n in (1,2,3):
        slots[T-n*S] = ((2-tilt+n-2)*.0001,1100.,"reported")
    slots[T] = (.025,2000.,"reported")
    slots[T+S] = (.0001,1000.,"reported")
    slots[T+2*S] = (-.0002,900.,"reported")
    slots[T+3*S] = (.0005,1200.,"perp_close")
    events = []
    for name,s in [("Long",1),("Trend",trend),("Carry",tilt),("Signal",side),
                   ("Delay",side),("Reverse",-side)]:
        r = dict(t=T, model=name, side=s, status="skip")
        events.append(r)
        if not s:
            continue
        shift = 2 if name=="Delay" else 1
        r.update(entry_ms=T+shift*F,exit_ms=T+3*S)
        if missing in (shift,287):
            r["status"] = "missing"
            continue
        x,y = bars.o.iat[k+shift],prices[-1]
        payment = -s*(.10-.18+.60)*10000/x
        def cash(fee,slip):
            opened = x*(1+s*slip)
            closed = y*(1-s*slip)
            return 10000*(s*(closed-opened)-fee*(opened+closed))/x
        net,stress = cash(.0005,.0002),cash(.001,.0005)
        r.update(entry=x,exit=y,status="fill",gross=s*(y/x-1)*10000,
                 funding=payment,net=net,stress=stress,funded=net+payment,stress_funded=stress+payment)
    book = pd.DataFrame(events,columns=["model","t","status","side","entry_ms","exit_ms",
                                         "entry","exit","gross","net","stress","funding",
                                         "funded","stress_funded"])
    return bars,slots,grid,book


class TestFundingAudit(unittest.TestCase):
    def test_directions_and_ties(self):
        for trend,tilt in [(1,1),(-1,-1),(-1,1),(1,0),(0,-1)]:
            with self.subTest(trend=trend, tilt=tilt):
                check(*fixture(trend,tilt))

    def test_missing_without_lookahead(self):
        for index in (1,2,287):
            check(*fixture(missing=index))

    def test_ignore_same_boundary_require_all_other_rates(self):
        bars,slots,grid,book = fixture()
        slots.pop(T)
        check(bars,slots,grid,book)
        for n in (-93,-1,1,3):
            incomplete = slots.copy()
            incomplete.pop(T+n*S)
            with self.assertRaises(AssertionError):
                check(bars,incomplete,grid,book)

    def test_reject_accounting_and_clock_changes(self):
        bars,slots,grid,book = fixture(-1,-1)
        for key in ("entry_ms","exit_ms","entry","exit","gross","funding","net",
                    "funded","stress","stress_funded","side"):
            bad = book.copy()
            bad.loc[bad.model=="Delay",key] += 1
            with self.subTest(key=key), self.assertRaises(AssertionError):
                check(bars,slots,grid,bad)

    def test_reject_indicator_and_selection_changes(self):
        bars,slots,grid,book = fixture()
        for key in ("trend","close","adx14","di_plus","di_minus","ema20","ema50","ema200",
                    "normal_bp","recent_bp","tilt","side"):
            bad = grid.copy()
            bad[key] -= 1
            with self.subTest(key=key), self.assertRaises(AssertionError):
                check(bars,slots,bad,book)
        with self.assertRaises(AssertionError):
            check(bars,slots,grid,pd.concat([book,book.iloc[:1]]))


if __name__=="__main__":
    unittest.main()
