"""Independent label, cutoff, feature availability, ledger and pairing checks."""
import argparse
from pathlib import Path
import sys
import subprocess
import tempfile

from base10 import np,pd,VENUES,SPLITS,D,T,F,W09,read,inputs,indices,SEGS
from launch import targets,blocks,geometry,exposure,fit_fold,inputs as matrix


def endpoints(b,end):
    """Independent loop in price space. Never normalize by an unknown future value."""
    c = b[:,4]
    last = {-1:-100,1:-100}
    for e in range(12,end):
        delta = c[e]-c[e-12]
        if abs(delta)<(.01-1e-12)*c[e-12]:
            continue
        side = 1 if delta>0 else -1
        new = e-last[side]>12
        last[side] = e
        if new:
            first = e-11
            while side*(c[first]-c[e-12])<(.0025-1e-12)*c[e-12]:
                first += 1
            valid = []
            for i in range(e-12,min(e-1,first)):
                entry = b[i+2,1]
                if (side*(c[e]-c[i])>=(.0075-1e-12)*c[i] and
                    side*(c[e]-entry)>=(.005-1e-12)*entry):
                    valid.append(i)
            yield e,side,first,valid


def verify_future(k,data,folds,history):
    b,buy = data[k]
    c = b[:,4]
    labels = targets(b)
    truth = np.zeros_like(labels)
    for _,s,first,choices in endpoints(b,len(b)):
        possible = [i for i in choices if first*300-i*300-15>=600]
        if possible:
            truth[possible,int(s<0),1] = 1
            truth[max(possible),int(s<0),0] = 1
    np.testing.assert_array_equal(labels[:-12],truth[:-12])
    assert (labels[-12:]==-1).all()
    feasible,design = blocks(k,data)
    for s,col in [(1,0),(-1,1)]:
        prior_shock = np.r_[np.zeros(12,bool),s*(c[12:]-c[:-12])>=(.01-1e-12)*c[:-12]]
        allowed = np.zeros(len(b),bool)
        for age in range(10):
            recent = np.lib.stride_tricks.sliding_window_view(c,age+1)
            shock = np.lib.stride_tricks.sliding_window_view(prior_shock,age+1)
            ok = (s*(recent-recent[:,[0]])<(.0025-1e-12)*recent[:,[0]]).all(1)
            allowed[age:] |= ok&~shock.any(1)
        np.testing.assert_array_equal(allowed[24:],feasible[24:,col])
    np.testing.assert_array_equal(feasible[history.index],history[['feasible_up','feasible_down']])
    # Test prefixes around fold and release boundaries. At t exchange-specific
    # current flow and the peer's entire current bar must still be invisible.
    peer = 'bn' if k=='okx' else 'okx'
    checks = []
    for t in [95*D,275*D+48,305*D+1,335*D+47,365*D,367*D+17]:
        short = {a:(x[:t+1].copy(),v[:t+1].copy()) for a,(x,v) in data.items()}
        short[k][1][-1] = np.nan
        short[peer][0][-1,1:] *= 1.2
        short[peer][1][-1] = np.nan
        valid,z = blocks(k,short)
        np.testing.assert_array_equal(valid,feasible[:t+1])
        for name in design:
            np.testing.assert_allclose(z[name],design[name][:t+1],atol=1e-10,rtol=0,equal_nan=True)
        np.testing.assert_array_equal(targets(short[k][0])[:t-11],labels[:t-11])
        checks.append(dict(venue=k,until=t,features='pass',labels='pass'))
    # Refit every Last model with labels past the training interval erased.
    x,valid = matrix('Last',design)
    for seg in SEGS:
        row = folds.loc[(folds.seg==seg)&(folds.method=='Last')].iloc[0]
        tr,cal,te = indices(seg)
        assert row.tr_last_target==tr[-1]+12<cal[0] and row.cal_last_target==cal[-1]+12<te[0]
        partial = labels.copy()
        partial[tr[-1]+1:] = -1
        check,record = fit_fold(x,valid,feasible,partial,seg,'Last',row.target)
        for field in ['positive','selected','train_sides','test_valid']:
            assert record[field]==row[field]
        np.testing.assert_array_equal(check.i.to_numpy(),te)
        np.testing.assert_allclose(check[['up','down','cut']],history.loc[te,['last_up','last_down','cut']],
                                   atol=1e-13,rtol=0)
    return checks


def materialize(k,b,period,dec):
    start,end = SPLITS[period]
    d = dec[dec.period==period]
    np.testing.assert_array_equal(d.index,np.arange(start,end-12))
    emitted = {}
    for r in d.reset_index().itertuples(index=False):
        active = r.ready and r.last_up!=r.last_down and max(r.last_up,r.last_down)>=r.cut
        if active and (not emitted or r.i-next(reversed(emitted))>6):
            emitted[r.i] = 1 if r.last_up>r.last_down else -1
    assert emitted==d[d.Last!=0].Last.to_dict()
    assert (d.loc[d.Cross_ready==0,'Cross']==0).all()
    if period=='main':
        assert (d.loc[d.WithOI_ready==0,['NoOI','WithOI']]==0).all().all()
    return [(e,s,f,slots) for e,s,f,slots in endpoints(b,end) if e>=start+12]


def ledger(b,group,ev,universe,m):
    i = group.i.to_numpy(int)
    s = group.side.to_numpy(int)
    assert (np.diff(i)>6).all() and np.isin(s,[-1,1]).all()
    x,y = b[i+2,1],b[i+12,4]
    buy = np.where(s>0,x,y)*1.0002
    sell = np.where(s>0,y,x)*.9998
    profit = 10000*(sell*.9995-buy*1.0005)/x
    np.testing.assert_allclose(profit,group.net_bp,atol=1e-7,rtol=0)
    np.testing.assert_array_equal(group.correct,(y-x)*s>0)
    np.testing.assert_array_equal(group.from_signal,(y-b[i,4])*s>0)
    sent = dict(zip(i,s))
    used = set()
    for r,(e,side,first,slots) in zip(ev.itertuples(),universe,strict=True):
        assert (r.e,r.side,r.first)==(e,side,first)
        j = next((p for p in slots if p not in used and sent.get(p)==side),None)
        if j is None:
            assert pd.isna(r.i) and not r.early
        else:
            assert r.i==j and r.early==(first-j>=3)
            used.add(j)
    assert set(group[group.hit].i)==used
    for side in (0,-1,1):
        row = m.loc[m.side==side].iloc[0]
        take = group if not side else group[group.side==side]
        targets = ev if not side else ev[ev.side==side]
        assert row.events==len(targets) and row.hits==take.hit.sum()==targets.i.count()
        assert row.sent==len(take) and row.unmatched==len(take)-row.hits
        assert row.missed==len(targets)-row.hits and row.early==targets.early.sum()
        np.testing.assert_allclose([row.net_bp,row.accuracy],[take.net_bp.mean(),take.correct.mean()],
                                   rtol=0,atol=1e-8,equal_nan=True)


def verify(main,supp,out):
    assert __debug__ and not out.exists()
    dec = read(main/'decisions.csv.gz')
    folds = read(main/'folds.csv')
    assert not dec.duplicated(['venue','i']).any() and len(folds)==92
    with tempfile.TemporaryDirectory() as tmp:
        tape = Path(tmp)/'flows.npz'
        subprocess.run([sys.executable,'-B',str(W09/'flows.py'),str(tape)],check=True)
        with np.load(tape) as flow:
            data = {k:inputs(k,flow)[:2] for k in VENUES}
    checks = []
    for k in VENUES:
        h = dec[dec.venue==k].set_index('i')
        checks.extend(verify_future(k,data,folds[folds.venue==k],h))
        print(k,'causal labels, structural mask, cutoffs, prefixes and refits verified',flush=True)
    for path in (main,supp):
        alerts,events,summ = [read(path/n) for n in ('alerts.csv.gz','events.csv.gz','summary.csv')]
        for k in VENUES:
            b = data[k][0]
            h = dec[dec.venue==k].set_index('i')
            for phase in SPLITS:
                u = materialize(k,b,phase,h)
                mask = lambda df:df[(df.venue==k)&(df.period==phase)]
                for name,ev in mask(events).groupby('method'):
                    group = mask(alerts).query('method==@name')
                    if name in h:
                        d = h[h.period==phase][name]
                        assert d[d!=0].to_dict()==dict(zip(group.i,group.side))
                    ledger(b,group,ev,u,mask(summ).query('method==@name'))
        print(len(alerts),'alerts,',len(events),'events verified including controls',flush=True)
    pd.DataFrame(checks).to_csv(out,index=False)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--main',type=Path,required=True)
    parser.add_argument('--supplement',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    verify(args.main,args.supplement,args.output)
