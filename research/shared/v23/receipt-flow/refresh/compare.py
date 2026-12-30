"""Apply RF01 valuation at two later clocks to the same fixed reminders."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from market import M, DAY, START, CUTS, minutes, dump, source, require, quotes, np, pd
from settle import payment_times, captured, tag


def joint(q, lag, sign):
    part = q[(q.side==sign) | (sign==0)]
    a = part.side.eq(part.actual)
    r = part.R.eq(part.actual)
    changed = part.R.ne(part.side)
    delta = r.astype(int)-a.astype(int)
    days = (CUTS[-1]-CUTS[4])//DAY
    ix = ((part.t-CUTS[4])//DAY).to_numpy()
    rng = np.random.default_rng(2302)
    start = rng.integers(days,size=(10000,(days+6)//7))

    def sample(weights):
        u = np.bincount(ix,weights=weights,minlength=days)
        v = np.r_[0,np.cumsum(np.r_[u,u[:6]])]
        j = start[:,-1]
        return ((v[start[:,:-1]+7]-v[start[:,:-1]]).sum(axis=1)
                + v[j+(days-1)%7+1]-v[j])

    low, high = np.quantile(sample(delta)/sample(np.ones(len(part))),[.025,.975])
    return dict(lag=lag, original=sign, n=len(part), changed=changed.sum(), fixed=(r&~a).sum(),
                broken=(a&~r).sum(), neutral=(changed&~a&~r).sum(), old=a.sum(), new=r.sum(),
                delta=delta.mean(), low=low, high=high)


def summarize(q, waves, name, lag, sign):
    u = q.loc[(q[name]!=0)&((sign==0)|(q[name]==sign))].copy()
    u['side'] = u[name]
    valid = u.side==u.actual
    first = u.side==u.touch
    w = waves if not sign else waves.loc[waves.side==sign]
    seen = captured(u,w,lag)
    pnl = u.side*(u.gross-u.funding)
    recent = u.block>=10
    return dict(model=name, lag=lag, side=sign, n=len(u), hits=valid.sum(), accuracy=valid.mean(),
                recent_n=recent.sum(), recent_hits=(recent&valid).sum(), month_avg=len(u)/24,
                first_hits=first.sum(), early_hits=(first & (u['first']>=5) & u.fresh.eq(1)).sum(),
                unique_touch=(u.touch!=0).sum(), timeout=(u['first']==-1).sum(),
                unknown=(u['first']==-2).sum(), double=((u.touch==0)&(u['first']>=0)).sum(),
                waves=len(w), caught=seen, missed=len(w)-seen, priced=pnl.count(),
                gross=(u.side*u.gross).mean(), funding=(u.side*u.funding).mean(),
                net14=pnl.mean()-14, net30=pnl.mean()-30)


def run(folder, arc, out):
    calls = pd.read_csv(out/'calls.csv')
    require(calls.t.is_unique and calls.t.is_monotonic_increasing, 'ordering')
    calls['A'],calls['U'],calls['B'] = calls.side,1,-1
    calls['month'] = pd.to_datetime(calls.t,unit='ms',utc=True).dt.strftime('%Y-%m')
    p = minutes(folder,'perp')
    tape = p[(CUTS[0]-START)//M:]
    market, funding = quotes(arc,p),payment_times(arc)
    waves = pd.read_csv(source(arc,'premium/market/waves.csv.gz'))
    waves = waves.loc[(waves.touch>=CUTS[4]) & (waves.touch<CUTS[-1])]
    summary, changes, monthly, paths = [], [], [], []
    for lag in (7,10):
        # One common long-signed return path. Convert costs to each chosen direction below.
        path = pd.DataFrame([tag(t,lag,1,tape,market,funding) for t in calls.t])
        paths.append(path)
        q = calls.merge(path,on='t',validate='1:1')
        for sign in (0,1,-1):
            changes.append(joint(q,lag,sign))
            for name in 'ARDCHUBK':
                summary.append(summarize(q,waves,name,lag,sign))
        for month, group in q.groupby('month'):
            a,r = group.A.eq(group.actual),group.R.eq(group.actual)
            monthly.append(dict(month=month, lag=lag, n=len(group), A=a.sum(), R=r.sum(),
                                changed=group.A.ne(group.R).sum(), fixed=(r&~a).sum(),
                                broken=(a&~r).sum(), longs=group.R.eq(1).sum(),
                                long_hits=(r&group.R.eq(1)).sum(), shorts=group.R.eq(-1).sum(),
                                short_hits=(r&group.R.eq(-1)).sum()))
    dump(pd.concat(paths, ignore_index=True),out,'paths_long')
    dump(pd.DataFrame(summary),out,'summary')
    dump(pd.DataFrame(changes),out,'paired')
    dump(pd.DataFrame(monthly),out,'monthly')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
