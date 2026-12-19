"""Rebuild the shipped V21 rule from the archived tapes, then compare JS outputs."""
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
BOARD = HERE.parent/'v21-board'
sys.path.insert(0, str(HERE.parent/'v21-consensus'))
from market6 import PERIODS, DAY, STEP, SLOT, venue_data, inputs

if not __debug__:
    raise RuntimeError("Assertions required")


def smooth(x, n, alpha):
    # EWMA with a plain n-observation seed. No backward filling.
    x = pd.Series(x, dtype='float64')
    i = x.index.get_loc(x.first_valid_index()) + n - 1
    assert x.iloc[i-n+1:].notna().all()
    y = x.copy()
    y.iloc[:i] = np.nan
    y.iloc[i] = x.iloc[i-n+1:i+1].mean()
    return y.ewm(alpha=alpha, adjust=False).mean()


def directions(bars, rates, dates):
    # Group on actual UTC close, never use the candle starting at decision time.
    four = bars.groupby((bars.t//(48*STEP)+1)*48*STEP).agg(
        h=('h', 'max'), l=('l', 'min'), c=('c', 'last'), n=('t', 'size'))
    assert four.n.eq(48).all()
    high, low, c = four.h, four.l, four.c
    up, down = high.diff(), -low.diff()
    plus = up.where((up > 0) & (up > down), 0.).mask(up.isna())
    minus = down.where((down > 0) & (down > up), 0.).mask(down.isna())
    # The shared ATR denominator cancels in DX and in the DI ordering.
    p = smooth(plus, 14, 1/14)
    m = smooth(minus, 14, 1/14)
    dx = (100*(p-m).abs()/(p+m)).mask(p+m == 0, 0.)
    adx = smooth(dx, 14, 1/14)
    a, b, d = (smooth(c, n, 2/(n+1)) for n in (20, 50, 200))
    side = pd.Series(0, index=four.index)
    side[(adx>25) & (p>m) & (c>a) & (a>b) & (b>d)] = 1
    side[(adx>25) & (p<m) & (c<a) & (a<b) & (b<d)] = -1
    assert d.loc[dates].notna().all()
    # Index by decision T. Last input is T minus 8h, even on a settlement boundary.
    tape = pd.Series({t: q[0] for t, q in rates.items()}).sort_index()
    g = tape.shift(1).rolling(3).mean() - tape.shift(4).rolling(90).median()
    gap = g.loc[dates].to_numpy()*10000
    assert np.isfinite(gap).all()
    return side.loc[dates].to_numpy(), np.where(abs(gap)<=1e-10, 0, -np.sign(gap)).astype(int)


def decisions(markets, period):
    dates = np.arange(*PERIODS[period], SLOT)
    bn, f = directions(*markets['bn'], dates)
    by, g = directions(*markets['by'], dates)
    seen = {}
    prev = None
    events = []
    for ms, x, y, u, v in zip(dates, bn, by, f, g, strict=True):
        t = int(ms)
        side = int(x) if x == y else 0
        if side != prev:
            episode = t if side else -1
            prev, seen = side, {True: 0, False: 0}
        tradable = bool(t % DAY)
        chosen = bool(side and side == u == v)
        prior = seen[tradable]
        seen[tradable] += int(chosen)
        events.append(dict(t=t, bn_trend=x, by_trend=y, bn_tilt=u, by_tilt=v,
                           side=side, chosen=chosen, prior=prior, episode=episode,
                           enter=chosen and tradable and prior>0))
    return pd.DataFrame(events)


def pnl(a, b, sign, funding=0., fee=5, slip=2):
    # Compute gross and subtract slippage and commission in notional basis points.
    return (sign*(b/a-1)*10000 - slip*(1+b/a)
            - fee*((1+sign*slip/10000) + b/a*(1-sign*slip/10000)) + funding)


def stopped(path, side, expiry, use_trail):
    a = path[0, 0]
    stop = a*(1-0.01*side)
    for i, (o, h, l, _, volume) in enumerate(path, 1):
        if not volume:
            continue
        if (side == 1 and l <= stop+1e-8) or (side == -1 and h >= stop-1e-8):
            price = min(stop, o) if side == 1 else max(stop, o)
            return pnl(a, price, side), i
        # New highs and lows can only change the stop for the next candle.
        best = h if side == 1 else l
        if use_trail and side*(best-a) >= .01*a-1e-8:
            nxt = best*(1-.005*side)
            if side*(nxt-stop) > 0:
                stop = nxt
    return expiry, 96


def reprice(venue, bars, rates, grid, period):
    candles = bars[list('ohlcv')].to_numpy()
    first = int(bars.t.iloc[0])
    for r in grid.itertuples():
        if not r.side or not r.t % DAY:
            continue
        j = (r.t-first)//STEP
        path = candles[j+1:j+96]
        assert len(path) == 95 and bars.t.iat[j+1] == r.t+STEP
        meta = dict(period=period, venue=venue, t=r.t, side=r.side, chosen=r.chosen,
                    prior=r.prior, episode=r.episode, enter=r.enter,
                    utc=pd.to_datetime(r.t, unit='ms', utc=True))
        if min(path[0, 4], path[-1, 4]) <= 0:
            yield dict(**meta, valid=False)
            continue
        a, b = path[0, 0], path[-1, 3]
        rate, mark, _ = rates[r.t+SLOT]
        funding = -r.side*10000*rate*mark/a
        net = pnl(a, b, r.side, funding)
        fixed, fi = stopped(path, r.side, net, False)
        trail, ti = stopped(path, r.side, net, True)
        extra = {}
        for minutes in [30, 60]:
            bar = path[minutes//5-2]  # path begins at T+5, ends just before T+480
            # A zero-volume early exit remains missing. Keep the original 8h ticket.
            mode = 'm'+str(minutes)
            extra[mode] = pnl(a, bar[3], r.side) if bar[4] else np.nan
            extra[mode+'_gross'] = r.side*10000*(bar[3]/a-1) if bar[4] else np.nan
        yield dict(**meta, valid=True, entry=a, exit=b, gross=r.side*10000*(b/a-1),
                   funding=funding, net=net, stress=pnl(a, b, r.side, funding, 10, 5),
                   fixed=fixed, fixed_i=fi, trail=trail, trail_i=ti, **extra)


def compare_archive(grids, ledger):
    # Check decisions and episode boundaries only after reconstructing the full grid.
    ref = pd.read_csv(HERE.parent/'v21-repeat/results/grid.csv.gz')
    for period, grid in grids.items():
        prev = ref[(ref['shift']==0) & (ref.period==period)].reset_index(drop=True)
        for name in grid.columns.drop('enter'):
            np.testing.assert_array_equal(grid[name], prev[name], err_msg=period+' '+name)
    # Query actual UI logic, including both stop modes, not its published summary.
    code = """
      import {simulate} from './public/paper.mjs'
      import {readFileSync} from 'node:fs'
      const rows=JSON.parse(readFileSync('./public/history.json')).filter(x=>x.s000)
      console.log(JSON.stringify(rows.map(row=>{
        const {venue,t,side}=row
        const {entry,exit,netBp:net,fundingBp:funding}=simulate(row,'early','base')
        const fix=simulate(row,'early','fixed'), tr=simulate(row,'early','trail')
        return {venue,t,side,entry,exit,net,funding,fixed:fix.netBp,trail:tr.netBp,
                fixed_i:(fix.exitTime-t)/300000,trail_i:(tr.exitTime-t)/300000}
      })))
    """
    raw = subprocess.check_output(['node','--input-type=module','-e',code], cwd=BOARD)
    board = pd.DataFrame(json.loads(raw)).set_index(['venue','t','side']).sort_index()
    paper = ledger[ledger.enter & (ledger.period=='main')].set_index(board.index.names).sort_index()
    assert board.index.is_unique and board.index.equals(paper.index)
    for field in board.columns:
        np.testing.assert_allclose(board[field], paper[field], atol=1e-7, rtol=0)
    short = {row['t']: row for row in json.loads((BOARD/'public/compare.json').read_text())
             if row['version']=='V21'}
    last = paper.reset_index().query("venue=='bn'").set_index('t')
    last = last[last.index >= PERIODS['main'][1]-90*DAY]
    assert set(short)==set(last.index)
    for t, r in short.items():
        assert r['side']==last.loc[t,'side'] and r['entry']==last.loc[t,'entry']
        for term in ('m30','m60'):
            np.testing.assert_allclose(r[term]['net'], last.loc[t, term], rtol=0, atol=1e-7)
    print('Verified',sum(len(g) for g in grids.values()),'decisions,',len(board),
          'venue fills in three modes,',len(short),'recent entries in two short windows.')


def rebuild():
    inputs()
    grids, fills = {}, []
    for period in PERIODS:
        markets = venue_data(period)
        grid = decisions(markets, period)
        grids[period] = grid
        for venue, (bars, rates) in markets.items():
            fills.extend(reprice(venue, bars, rates, grid, period))
    ledger = pd.DataFrame(fills).sort_values(['venue','t']).reset_index(drop=True)
    assert not ledger.duplicated(['venue','t']).any()
    assert ledger.loc[ledger.enter, 'valid'].all()
    compare_archive(grids, ledger)
    return ledger
