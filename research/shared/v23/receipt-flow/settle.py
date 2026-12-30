"""Simulate fixed-clock receipt, first side, signed costs and missed waves."""
from pathlib import Path
import sys
from market import (START, M, DAY, CUTS, source, minutes, quotes, dump,
                    require, np, pd)

LAGS = (2, 3, 5, 6)
GROUPS = 'APSF'


def payment_times(arc):
    a = pd.read_csv(source(arc,'onset_clock/settlements.csv'), float_precision='round_trip')
    require(a.event_ms.is_monotonic_increasing and a.event_ms.is_unique, 'funding schedule')
    return a.event_ms.to_numpy(), (100*a.mark*a.rate).to_numpy()


def crossings(tape, base):
    return (tape[:,1]-base)*500 >= base, (base-tape[:,2])*500 >= base


def tag(t, lag, side, bars, market, funds):
    prices, delay, bad = market
    a = (t-CUTS[0])//M
    i = a + lag
    j = i + 30
    x,y = int(prices[i]), int(prices[j])
    pre = crossings(bars[a:i], bars[a-1,3])
    fresh = int(not bad[a-1:i].any() and not np.any(pre))
    touch, first = 0, -2
    if x and not bad[i:j].any():
        up, down = crossings(bars[i:j], x)
        hits = np.flatnonzero(up | down)
        first = -1
        if len(hits):
            first = int(hits[0])
            touch = int(up[first])-int(down[first])
    actual = 0
    gross = funding = np.nan
    events = 0
    if x and y:
        actual = int(np.sign(y-x))
        gross = side * (y-x)*10000/x
        at = CUTS[0]+np.array([i,j])*M+delay[[i,j]]
        left,right = np.searchsorted(funds[0], at, side='right')
        events = right-left
        funding = side*funds[1][left:right].sum()*10000/x
    return dict(t=t, lag=lag, entry=x, exit=y, entry_ms=delay[i], exit_ms=delay[j],
                actual=actual, first=first, touch=touch, fresh=fresh, events=events,
                gross=gross, funding=funding, net14=gross-funding-14, net30=gross-funding-30)


def captured(u, waves, lag):
    # For each event, can a same-side reminder cover the 5..30 minute lead window?
    hits = 0
    for s in [-1,1]:
        receipt = u.t[u.side==s].to_numpy()+lag*M
        touch = waves.touch[waves.side==s].to_numpy()
        a = np.searchsorted(receipt, touch-30*M)
        b = np.searchsorted(receipt, touch-5*M, side='right')
        hits += int((b>a).sum())
    return hits


def stats(u):
    hit = u.side == u.actual
    first = u.touch == u.side
    early = first & u.fresh.eq(1) & u['first'].ge(5)
    return dict(n=len(u), hits=hit.sum(), accuracy=hit.mean(), both=(hit & u.other_hit).sum(),
                first_hits=first.sum(), early_hits=early.sum(), unique_touch=(u.touch!=0).sum(),
                timeout=u['first'].eq(-1).sum(), unknown=u['first'].eq(-2).sum(),
                double=((u['first']>=0) & u.touch.eq(0)).sum(), fresh=u.fresh.sum(),
                d1_hits=(u.d1==u.actual).sum(), fade_hits=((u.fade!=0)&(u.fade==u.actual)).sum(),
                up=u.actual.eq(1).sum(), down=u.actual.eq(-1).sum(),
                priced=u.net14.count(), gross=u.gross.mean(), funding=u.funding.mean(),
                events=u.events.sum(), net14=u.net14.mean(), net30=u.net30.mean(),
                profitable=(u.net14>0).sum())


def intervals(u, lag):
    # Joint circular moving-block bootstrap over all 730 days, including zero days.
    days = (CUTS[-1]-CUTS[4])//DAY
    by_day = (u.t.to_numpy()-CUTS[4])//DAY
    rng = np.random.default_rng(2301)
    starts = rng.integers(days, size=(10000,(days+6)//7))
    def totals(a):
        v = np.bincount(by_day, weights=a, minlength=days)
        z = np.r_[0, np.cumsum(np.r_[v,v[:6]])]
        lo = starts[:,-1]
        size = (days-1)%7 + 1
        return ((z[starts[:,:-1]+7]-z[starts[:,:-1]]).sum(axis=1) + z[lo+size]-z[lo])
    rows = []
    for sign in [0,1,-1]:
        vals, draws = {}, {}
        for g in GROUPS:
            choose = (u[g]==1) & ((sign==0) | (u.side==sign))
            hit = choose & (u.side==u.actual)
            vals[g] = hit.sum()/choose.sum()
            den = totals(choose)
            require((den>0).all(), 'no observations in bootstrap')
            draws[g] = totals(hit)/den
        for g in ['F','A','P','S']:
            key = 'F' if g=='F' else 'F-'+g
            delta = draws['F'] if g=='F' else draws['F']-draws[g]
            lo,hi = np.quantile(delta,[.025,.975])
            rows.append(dict(lag=lag,side=sign,metric=key,
                        estimate=vals['F'] if g=='F' else vals['F']-vals[g],low=lo,high=hi))
    return rows


def report(decisions, paths, waves, out):
    totals, recent, monthly, drops, ci = [], [], [], [], []
    q = decisions.copy()
    q['A'] = 1
    q['month'] = pd.to_datetime(q.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    outcomes = paths.pivot(index='t', columns='lag', values='actual')
    require(np.array_equal(q.t, outcomes.index), 'timeline')
    for lag in LAGS:
        u = q.merge(paths[paths.lag==lag],on='t',validate='1:1')
        # T+3 pairs with T+6. T+2 pairs with T+5.
        other = {2:5,5:2,3:6,6:3}[lag]
        u['other_hit'] = u.side.to_numpy()==outcomes[other].to_numpy()
        require(u.t.is_monotonic_increasing, 'sorted')
        if lag in (3,6):
            ci.extend(intervals(u,lag))
        for g in GROUPS:
            chosen = u[u[g]==1]
            for s in (0,1,-1):
                z = chosen if not s else chosen[chosen.side==s]
                w = waves if not s else waves[waves.side==s]
                caught = captured(z,w,lag)
                base = dict(group=g, lag=lag, side=s)
                totals.append(dict(**base,**stats(z),waves=len(w),caught=caught,
                                   missed=len(w)-caught))
                recent.append(dict(**base,**stats(z[z.t>=CUTS[-3]])))
                drops.append(dict(**base,**stats(u[(u[g]==0)&((s==0)|(u.side==s))])))
            for month in pd.date_range('2024-12-01','2026-12-01',freq='MS',inclusive='left'):
                key = month.strftime('%Y-%m')
                z = chosen[chosen.month==key]
                monthly.append(dict(group=g, lag=lag, month=key, n=len(z),
                    hits=(z.side==z.actual).sum(), longs=z.side.eq(1).sum(),
                    long_hits=((z.side==z.actual)&z.side.eq(1)).sum(),
                    shorts=z.side.eq(-1).sum(), short_hits=((z.side==z.actual)&z.side.eq(-1)).sum(),
                    first_hits=(z.touch==z.side).sum(),net14=z.net14.mean()))
    for name,rows in [('summary',totals),('recent',recent),('month',monthly),
                      ('rejected',drops),('intervals',ci)]:
        dump(pd.DataFrame(rows),out,name)


def run(folder, arc, out):
    p = minutes(folder,'perp')
    q = pd.read_csv(out/'decisions.csv')
    require((np.diff(q.t)>=60*M).all() and q.t.min()>=CUTS[4], 'decisions')
    market, funds = quotes(arc,p), payment_times(arc)
    tape = p[(CUTS[0]-START)//M:]
    paths = pd.DataFrame([tag(r.t,lag,r.side,tape,market,funds)
                          for r in q.itertuples() for lag in LAGS])
    dump(paths,out,'paths')
    w = pd.read_csv(source(arc,'premium/market/waves.csv.gz'))
    w = w[(w.touch>=CUTS[4]) & (w.touch<CUTS[-1])]
    require(w.touch.is_unique, 'wave ids')
    report(q,paths,w,out)


if __name__ == '__main__':
    run(*map(Path,sys.argv[1:]))
