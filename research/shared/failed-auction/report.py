"""Pre-registered FA summaries. Grading is separate from the frozen schedules."""
from pathlib import Path
import subprocess
import sys
import numpy as np
import pandas as pd

from market import MIN, ROOT, SPLITS
from freeze import METHODS

START, STOP = SPLITS['test']
WEEK = 7*24*60*MIN
N = (STOP-START+WEEK-1)//WEEK
RIVALS = ['up','down','push','fade','trend','counter','flow','P','F']


def score(a, h):
    outcome = a['dir'+str(h)]
    x = a.entry
    y = a['exit'+str(h)]
    side = a.side
    gross = a['gross'+str(h)]*side
    funding = a['fund'+str(h)]*side
    net = gross-funding
    base = [1,-1,a.s,-a.s,a.trend,-a.trend,a.flow,a.P_side,a.F_side]
    flags = {k: (outcome*v > 0).astype(int) for k,v in zip(RIVALS,base)}
    return a.assign(won=(outcome*side>0).astype(int),gross=gross,funding=funding,
                    missing=(x.isna()|y.isna()).astype(int),
                    flat=(x==y).astype(int),cross=a['cross'+str(h)],
                    net=net-7*(1+y/x),stress=net-15*(1+y/x),
                    **{k+'_hit':v for k,v in flags.items()})


def stats(a):
    return dict(n=len(a), right=int(a.won.sum()), accuracy=a.won.mean(),
                missing=int(a.missing.sum()), flat=int(a.flat.sum()),
                anomaly=int(a.anomaly.sum()),gross=a.gross.mean(), cross=int(a.cross.sum()),
                funding=a.funding.mean(),net_n=int(a.net.count()),net=a.net.mean(),
                stress=a.stress.mean(), **{k:int(a[k+'_hit'].sum()) for k in RIVALS})


def groups(a):
    yield 0,a
    for side in [1,-1]:
        yield side,a[a.side==side]


def timeline(a):
    yield 'all',a
    yield 'clean',a[a.anomaly==0]
    for y in [2023,2024,2025]:
        yield 'Dec'+str(y),a[a.yr==y]
    for tag in ['back','hold','other']:
        if (a.state==tag).any():
            yield tag,a[a.state==tag]


def compare(a, draws, cols, rates):
    """Ratio of total hits to total calls, preserving the full calendar, empty weeks included."""
    ix = (a.t.to_numpy()-START)//WEEK
    weekly = np.stack([np.bincount(ix, weights=v, minlength=N)
                       for v in [np.ones(len(a)), a.won, *rates]])
    tally = weekly @ draws.T
    mask = tally[0]>0
    assert mask.any()
    acc = tally[1,mask]/tally[0,mask]
    dif = acc-tally[2:,mask].max(axis=0)/tally[0,mask]
    actual = weekly.sum(1)
    best = int(np.argmax(actual[2:]))
    ai = np.quantile(acc,[.025,.975])
    q = np.quantile(dif,[.0125,.025,.975,.9875])
    return dict(n=len(a),right=int(actual[1]),accuracy=actual[1]/len(a),low=ai[0],high=ai[1],
                best=cols[best],baseline_right=int(actual[best+2]),
                delta=(actual[1]-actual[best+2])/len(a),delta_low=q[1],delta_high=q[2],
                adj_low=q[0],adj_high=q[3],draws=int(mask.sum()))


def lead(a):
    ok = a.opportunity==1
    early = ok & (a['first']==a.side)
    reverse = ok & (a['first']==-a.side)
    return dict(n=len(a),early=int(early.sum()),wrong_first=int(reverse.sum()),
                early_and_right=int(a.loc[early,'won'].sum()),median=a.loc[early,'lead'].median(),
                late=int(a.late.sum()),no_touch=int((a['first']==0).sum()),
                unknown=int((a['first']==3).sum()),both=int((a['first']==2).sum()))


def coverage(a,waves,d):
    # Each wave can pair with at most one reminder under the 60 minute refractory period.
    ts = a.t.to_numpy() + d*MIN
    signed = a.side.to_numpy()
    ref = waves.touch.to_numpy()
    j = np.searchsorted(ts,ref-30*MIN)
    ok = np.r_[ts,STOP+MIN][j] <= ref-5*MIN
    picked = np.where(ok,np.r_[signed,0][j],0)
    assert len(np.unique(j[ok]))==ok.sum()
    for side in (0,1,-1):
        group = (waves.side==side) if side else np.ones(len(waves),bool)
        yield dict(move=side,waves=int(group.sum()),
                   same=int((group & (picked==waves.side)).sum()),
                   opposite=int((group & (picked==-waves.side)).sum()),
                   missed=int((group & (picked==0)).sum()))


def changes(a, alternate):
    x, y = a.won,alternate
    return dict(n=len(a),both=int(((x==1)&(y==1)).sum()),only_rule=int(((x==1)&(y==0)).sum()),
                only_control=int(((x==0)&(y==1)).sum()),neither=int(((x==0)&(y==0)).sum()))


def build(grid,prices,waves):
    rng = np.random.default_rng(261229)
    draw = rng.integers(N,size=(10000,N))
    counts = np.array([np.bincount(row,minlength=N) for row in draw])
    scores, monthly, leads, covered, skipped = [],[],[],[],[]
    interval, pairs, subgroups, sameclock = [],[],[],[]
    for d in (1,5):
        q = prices[prices.delay==d]
        assert np.array_equal(q.t,grid.t)
        frame = grid.merge(q,on='t',validate='one_to_one')
        clock = pd.to_datetime(frame.t,unit='ms',utc=True)
        frame['yr'] = clock.dt.year-(clock.dt.month<12)
        frame['month'] = clock.dt.strftime('%Y-%m')
        for method in METHODS:
            condition = frame[method]==1
            full = score(frame.assign(side=frame[method+'_side']),30)
            selected = full[condition]
            assert np.all(np.diff(selected.t) >= 60*MIN)
            ids = dict(rule=method,delay=d)
            for row in coverage(selected,waves,d):
                covered.append(dict(**ids,**row))
            for side,g in groups(full):
                common = dict(**ids,side=side)
                yes = g[g[method]==1]
                leads.append(dict(**common,**lead(yes)))
                for reason, mask in [('all',g.t>0), ('filtered',g[method+'_ok']==0),
                                     ('cooldown',(g[method+'_ok']==1)&(g[method]==0)),
                                     ('sent',g[method]==1)]:
                    part = g[mask]
                    skipped.append(dict(**common,step=reason,n=len(part),right=part.won.sum(),
                                        early=lead(part)['early'],early_right=lead(part)['early_and_right']))
                for label,group in timeline(yes):
                    scores.append(dict(**common,h=30,span=label,**stats(group)))
                for h in [15,60]:
                    scores.append(dict(**common,h=h,span='all',**stats(score(yes,h))))
                if method not in ['FA01','S']:
                    continue
                rivals = RIVALS if method=='S' else RIVALS[:-2]
                interval.append(dict(**common,comparison='same_time',
                    **compare(yes,counts,rivals,[yes[k+'_hit'] for k in rivals])))
                for k in rivals:
                    diff = changes(yes,yes[k+'_hit'])
                    sameclock.append(dict(**common,rival=k,**diff))
                if method=='FA01':
                    part = yes[yes.control>0]
                    other = full.set_index('t').loc[part.control].reset_index()
                    assert np.array_equal(other.side,part.side) and (other.repeat==0).all()
                    other.index = part.index
                    for tag,allow in [('all',part.t>0),('clean',(part.anomaly==0)&(other.anomaly==0))]:
                        valid, ctrl = part[allow], other[allow]
                        diff = changes(valid,ctrl.won)
                        ci = compare(valid,counts,['single'],[ctrl.won])
                        interval.append(dict(**common,comparison='paired_'+tag,**ci))
                        pairs.append(dict(**common,span=tag,unpaired=len(yes)-len(part),
                                          unpaired_right=int(yes.loc[yes.control==0,'won'].sum()),
                                          **diff,matched_net=valid.net.mean(),control_net=ctrl.net.mean(),
                                          matched_gross=valid.gross.mean(),control_gross=ctrl.gross.mean()))
            for month in sorted(frame.month.unique()):
                z = selected[selected.month==month]
                monthly.append(dict(**ids,month=month,long_n=int((z.side==1).sum()),
                                    long_right=z.loc[z.side==1,'won'].sum(),short_n=int((z.side==-1).sum()),
                                    short_right=z.loc[z.side==-1,'won'].sum(),early=lead(z)['early'],**stats(z)))
            if method=='FA01':
                for (r,b), g in full[full.back==1].groupby(['repeat','strong']):
                    for side,part in groups(g):
                        subgroups.append(dict(delay=d,repeat=r,strong=b,side=side,**stats(part)))
    tables = {name:pd.DataFrame(rows) for name,rows in dict(
        summary=scores,calendar=monthly,lead=leads,waves=covered,omissions=skipped,intervals=interval,
        pairs=pairs,raw_reclaims=subgroups,same_clock=sameclock).items()}
    verdicts = []
    for name,cmp in [('FA01','paired_all'),('S','same_time')]:
        it = tables['intervals']
        crit = it[(it.rule==name)&(it.side==0)&(it.comparison==cmp)].set_index('delay')
        main = it[(it.rule==name)&(it.delay==1)&(it.comparison=='same_time')].set_index('side')
        mon = tables['calendar']
        mon = mon[(mon.rule==name)&(mon.delay==1)]
        assert len(mon)==36
        verdicts.append(dict(rule=name,n=int(main.loc[0,'n']),mean_n=mon.n.mean(),months20=int((mon.n>=20).sum()),
                             months_both=int(((mon.n>=20)&(mon.accuracy>=.7)).sum()),
                             quantity=main.loc[0,'n']>=720,sides=main.n.min()>=100,
                             direction=main.accuracy.min()>=.7,increment=crit.loc[1,'adj_low']>0,
                             delayed=crit.loc[5,'delta']>0))
    tables['checks'] = pd.DataFrame(verdicts)
    return tables


def run(out):
    for f in ['LOCK','PATHS','PRICING']:
        subprocess.run(['sha256sum','--quiet','-c',f+'.sha256'],cwd=ROOT,check=True)
    tables = build(pd.read_csv(ROOT/'locked/decisions.csv.gz'),pd.read_csv(ROOT/'valuation/prices.csv.gz'),
                   pd.read_csv(ROOT/'valuation/waves.csv'))
    out.mkdir(exist_ok=False)
    for k,table in tables.items():
        table.to_csv(out/(k+'.csv'),index=False)
    print(tables['checks'].to_string(index=False))


if __name__ == '__main__':
    assert __debug__
    run(Path(sys.argv[1]))
