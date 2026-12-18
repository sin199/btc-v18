"""Synthetic, analytic controls for the two-venue audit. No strategy imports."""
import unittest

import numpy as np
import pandas as pd

from audit6 import check

F = 300_000
S = 96*F
T = 34*3*S


def fixture(venue="bn", sign=1, zero=None, remote_only=False):
    # Monotone four-hour ramps have ADX=100, one dominant DI and ordered EMAs.
    c = np.repeat(1000.+sign*np.arange(36*6),48)
    bars = pd.DataFrame(dict(t=np.arange(len(c))*F,o=c,h=c+1,l=c-1,c=c,v=1.))
    bars.loc[T//F+2,"o"] += .75
    if zero is not None:
        bars.loc[T//F+zero,"v"] = 0
    slots = {T+k*S:(.0002,1000.,"reported") for k in range(-93,-3)}
    # Moving the unusually high fifth rate one slot earlier changes the last two groups.
    for k,bp in enumerate([1,1,1,.5,1,1,1,8,1,1], start=-3):
        slots[T+k*S] = ((2+(bp-2)*sign)/10000, 1000.+k, "reported")
    other = "by" if venue=="bn" else "bn"
    states = [("agree",1,1), ("split",1,-1), ("flat",1,0), ("different",0,1),
              ("opposite",-1,-1), ("split",1,1) if remote_only else ("neither",1,0)]
    grid, book = [], []
    for n,(group,tr,tilt) in enumerate(states):
        t = T+n*S
        a = t//F
        side = 0 if group in ("neither","opposite") else sign
        r = dict(t=t,group=group,side=side)
        values = [1,2.5/3,2.5/3,2.5/3,1,10/3]
        local = dict(trend=sign,tilt=sign if n<5 else -sign,side=sign if n<5 else 0,
                     recent_bp=2+(values[n]-2)*sign,normal_bp=2.,close=c[a-1],adx14=100.)
        remote = dict(trend=tr*sign,tilt=tilt*sign,side=tr*sign if tr==tilt else 0,
                      recent_bp=2-tilt*sign,normal_bp=2.,close=c[a-1],adx14=100.)
        for name,fields in ((venue,local),(other,remote)):
            r.update({name+"_"+k:v for k,v in fields.items()})
        grid.append(r)
        for hours in ([8,24] if n%3==0 else [8]):
            row = dict(t=t,hours=hours,venue=venue,side=side,group=group,status="skip")
            book.append(row)
            if not side:
                continue
            length = hours//8
            end = t+length*S
            row.update(entry_ms=t+F,exit_ms=end)
            b = end//F-1
            if not bars.v.iat[a+1] or not bars.v.iat[b]:
                row.update(status="missing")
                continue
            x,y = bars.o.iat[a+1],bars.c.iat[b]
            payments = sum(rate*mark for when,(rate,mark,_) in slots.items() if t<when<=end)

            def cash(price,fee=.0005,slip=.0002):
                opened = price*(1+side*slip)
                closed = y*(1-side*slip)
                return (side*(closed-opened)-fee*(opened+closed))*10000/price

            fund = -side*payments*10000/x
            late = bars.o.iat[a+2]
            stress = cash(x,.001,.0005)
            row.update(status="fill",entry=x,exit=y,gross=side*(y/x-1)*10000,net=cash(x),
                       funding=fund,funded=cash(x)+fund,stress=stress,stress_funded=stress+fund,
                       delay_funded=cash(late)-side*payments*10000/late if bars.v.iat[a+2] else np.nan)
    return bars,slots,pd.DataFrame(grid),pd.DataFrame(book),venue


class TestAudit(unittest.TestCase):
    def test_all_groups_and_both_sides(self):
        for venue in ("bn","by"):
            for sign in (1,-1):
                check(*fixture(venue,sign))
                check(*fixture(venue,sign,remote_only=True))

    def test_zero_volume_at_either_entry_or_exit(self):
        for zero in (1,2,95,287):
            check(*fixture(zero=zero))

    def test_signal_and_settlement_clocks(self):
        bars,slots,grid,book,venue = fixture()
        # The first T rate is neither a predictor nor a payment for that trade.
        slots[T] = (.5,2000.,"reported")
        check(bars,slots,grid.iloc[:1],book.iloc[:2],venue)
        for n in (-93,-1,1,3):
            damaged = slots.copy()
            damaged.pop(T+n*S)
            with self.subTest(n=n), self.assertRaises(AssertionError):
                check(bars,damaged,grid.iloc[:1],book.iloc[:2],venue)

    def test_group_and_indicator_corruption(self):
        bars,slots,grid,book,venue = fixture()
        for col in ("bn_close","bn_adx14","bn_trend","bn_recent_bp","bn_normal_bp",
                    "bn_tilt","bn_side","by_side","side","group"):
            bad = grid.copy()
            bad.loc[0,col] = "different" if col=="group" else bad.loc[0,col]+1
            with self.subTest(col=col), self.assertRaises(AssertionError):
                check(bars,slots,bad,book,venue)

    def test_price_and_accounting_corruption(self):
        bars,slots,grid,book,venue = fixture("by",-1)
        for col in ("entry_ms","exit_ms","entry","exit","gross","net","funding","funded",
                    "stress","stress_funded","delay_funded","side"):
            bad = book.copy()
            bad.loc[1,col] += 1
            with self.subTest(col=col), self.assertRaises(AssertionError):
                check(bars,slots,grid,bad,venue)
        with self.assertRaises(AssertionError):
            check(bars,slots,grid,book.iloc[:-1],venue)


if __name__=="__main__":
    unittest.main()
