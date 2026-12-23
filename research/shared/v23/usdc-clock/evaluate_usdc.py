"""After freezing the clock: compare T+1/+2 proxy prices to bounds at delivery, gross and cost proxies."""
from clock_usdc import (HERE,OLD,check,load,read,MIN,STEP,REF,GZIP,np,pd,sys,Path,BEGIN)
from reach_data import market,TAIL,funding
from score_reversal import cashflows


def assess(f,m,valid,flows,delay,good=None):
    a = f.copy()
    lag = 2 if delay==89 else 1
    j,s,t = [a[x].values for x in ('j','side','t')]
    at = 5*(j+1)
    i = at+lag
    ok = valid[j]
    p = np.where(ok,m[i,0].astype('int64'),1)
    marks = m[i[:,None]+np.arange(30),3].astype('int64')
    win = (marks-p[:,None])*s[:,None]>0
    final = marks[:,14]
    a['delay'] = delay
    a['missing'] = ~ok
    a['p'] = np.where(ok,p,0)
    a['end'] = np.where(ok,final,0)
    for name,mask in dict(right=win[:,14],hit5=win[:,4],hit30=win[:,29],
                          sustained=win[:,14]&(win.sum(1)>=16),flat=p==final).items():
        a[name] = mask&ok
    # Earliest minute reaching either 20 bp level. Never infer priority within one bar.
    ix = i[:,None]+np.arange(30)
    up = (m[ix,1].astype('int64')*500>=501*p[:,None])
    down = (m[ix,2].astype('int64')*500<=499*p[:,None])
    row = np.arange(len(a))
    k = (up|down).argmax(axis=1)
    hi,lo = up[row,k],down[row,k]
    a['first_right'] = ok&(hi^lo)&(hi==(s>0))
    a['first_wrong'] = ok&(hi^lo)&(hi!=(s>0))
    a['dual'] = ok&hi&lo
    a['quiet'] = ok&~(hi|lo)
    assert a[['first_right','first_wrong','dual','quiet','missing']].sum(1).eq(1).all()
    # The whole minute containing T+delay and the matching minute 15 minutes later.
    x,y = i-1,i+14
    for name,idx in [('entry',x),('exit',y)]:
        a[name+'_hi'] = np.where(ok,m[idx,1],0)
        a[name+'_lo'] = np.where(ok,m[idx,2],0)
    clear_up = a.exit_lo>a.entry_hi
    clear_down = a.exit_hi<a.entry_lo
    a['certain'] = ok&np.where(s==1,clear_up,clear_down)
    a['opposite'] = ok&np.where(s==1,clear_down,clear_up)
    a['ambiguous'] = ok&~(clear_up|clear_down)
    a['possible'] = ok&np.where(s==1,a.exit_hi>a.entry_lo,a.exit_lo<a.entry_hi)
    assert a[['certain','opposite','ambiguous','missing']].sum(1).eq(1).all()
    assert not (a.certain&~a.possible).any()
    # Exact direction of the last completed five minutes and of the hour.
    for n in (5,60):
        trend = np.where(m[at-1,3]>=m[at-n,0],1,-1)
        prior_ok = np.ones(len(a),bool) if good is None else good[j+1-n//5]
        a['bad_prior'+str(n)] = ok&~prior_ok
        a['trend'+str(n)] = ok&prior_ok&(trend*(final-p)>0)
        if n==5:
            a['fade'] = ok&prior_ok&(trend*(final-p)<0)
    a['long'],a['short'] = ok&(final>p),ok&(final<p)
    times = np.array(sorted(flows),np.int64)
    cumulative = np.r_[0.,np.cumsum([flows[x] for x in times])]
    enter = times.searchsorted(t+lag*MIN,'right')
    exit_ = times.searchsorted(t+(lag+15)*MIN,'right')
    gross = s*10000*(final-p)/p
    fund = s*(cumulative[exit_]-cumulative[enter])*1.e8/p
    units = 1+final/p
    for key,z in dict(gross=gross,fund=fund,net=gross-fund-7*units,stress=gross-fund-15*units).items():
        a[key] = np.where(ok,z,np.nan)
    a['fund_event'] = ok&(exit_>enter)
    return a


def usd_coin(m,b,good):
    funding_rows = read(HERE/'data/funding.csv')
    values = {}
    for row in funding_rows.itertuples():
        if row.stamp<=BEGIN:
            continue
        mark = row.mark if np.isfinite(row.mark) else b[(row.stamp-BEGIN)//STEP-1,3]/10000.
        assert mark>0
        values[row.stamp] = row.last_funding_rate*mark
    complete = np.lib.stride_tricks.sliding_window_view(good,13).all(1)
    return complete,values


def run(out):
    check('DATA','LOCK')
    q = read(HERE/'locked/calls.csv.gz')
    m,b,valid = load()
    v,fees = usd_coin(m,b,valid)
    c = q[q.clock!='reference']
    np.testing.assert_array_equal(BEGIN+STEP*(c.j+1),c.t)
    parts = [assess(c,m,v,fees,delay,valid) for delay in (89,15)]
    for year,period in REF.items():
        f = q[(q.clock=='reference')&(q.period==period)]
        bars,tape,good,_ = market('bn',year)
        np.testing.assert_array_equal(bars.t.values[f.j],f.t)
        flows = funding('bn',bars) if year==TAIL else cashflows('bn',year,bars,f.t)
        parts.extend(assess(f,tape,good,flows,delay) for delay in (89,15))
    a = pd.concat(parts,ignore_index=True)
    assert len(a)==len(q)*2 and not a.duplicated(['clock','t','delay']).any()
    original = read(OLD/'results/ledger.csv.gz').query("venue=='bn'").set_index(['t','delay'])
    dup = a[a.clock=='reference'].set_index(['t','delay'])
    for key in ['side','p','right','missing','sustained','hit5','hit30','fade5','first_right','first_wrong','dual','quiet']:
        np.testing.assert_array_equal(dup['fade' if key=='fade5' else key],original.loc[dup.index,key])
    out.mkdir(exist_ok=False)
    a.to_csv(out/'ledger.csv.gz',index=False,compression=GZIP)
    print(len(a),'prices including unavailable rows')


if __name__=='__main__':
    run(Path(sys.argv[1]))
