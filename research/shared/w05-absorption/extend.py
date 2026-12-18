"""Append the earlier OKX tape only in memory. The original W05 archive is unchanged."""
import argparse
from collections import defaultdict
from pathlib import Path
import subprocess

from market import np,pd,T,D,N,F,old,ROOT,HERE,market,baseline,prior,read_csv,check
from absorption import design
from predict import fold,decide,available,CLOCKS,METHODS
from study import quality,write
from run import measure,log_method,divide
from audit import (ind,previous,raw_labels,verify_pressure,ridge_check,actions,diagnostic,payoff)
from controls import filters


def complete(folder,b,tape):
    stop = 184*D
    data = read_csv(folder/'minutes.csv.gz')
    assert data.t.is_monotonic_increasing and data.t.is_unique
    z = data.set_index('t').reindex(T+np.arange(stop*5)*60000)
    def block(col):
        return z[col].to_numpy(float).reshape(-1,5)
    o,h,l,c = (block(v) for v in ('o','h','l','c'))
    v,buy = block('sats')/1e8,block('buy_sats')/1e8
    first,last,n = (block(v) for v in ('first','last','trades'))
    assert last[-1,-1]+1==np.load(ROOT/'okx-minute.npz')['a'][0,0,1]
    valid = (np.isfinite(z.to_numpy(float)).all(1).reshape(-1,5).all(1)&(n>0).all(1)
             &(v>0).all(1)&(buy>=0).all(1)&(buy<=v).all(1))
    # An ID gap invalidates the newly arrived minute, never the bar before it.
    continuous = np.r_[True,first.ravel()[1:]==last.ravel()[:-1]+1].reshape(-1,5)
    ids = ((last-first+1==n)&(block('consecutive')==1)&continuous).all(1)
    prices = np.column_stack([o[:,0],h.max(1),l.min(1),c[:,-1]])
    matches = (prices==b[:stop,1:5]).all(1)
    vol = np.isclose(v.sum(1),b[:stop,5],rtol=1e-7,atol=1e-6)
    keep = valid&ids&matches&vol
    bad = np.flatnonzero(~keep)
    failures = pd.DataFrame(dict(i=bad,t=b[bad,0].astype(int),valid=valid[bad],ids=ids[bad],
                  prices=matches[bad],quantity=vol[bad],delta_btc=(v.sum(1)-b[:stop,5])[bad]))
    coverage = dict(minutes=len(z),missing=z.trades.isna().sum(),trades=int(z.trades.sum()),
                    first_id=int(first[0,0]),last_id=int(last[-1,-1]),checked=stop,valid=keep.sum(),
                    id_failures=sum(~ids),price_failures=sum(~matches),volume_failures=sum(~vol))
    for target,values in zip(tape,(c,v,buy),strict=True):
        assert np.isnan(target[:stop]).all()
        target[:stop] = np.where(keep[:,None],values,np.nan)
    return coverage,failures


def test_grid(X,b,meta,base,days,start,end):
    valid = available(meta,base)
    frames,calibration,folds = [],[],[]
    selected = np.arange(start,end-12)
    test = selected[valid[selected]&np.isin(selected,base.index)]
    for d in days:
        ids = test[(test>=d*D)&(test<(d+30)*D)]
        trial,c,f = fold(b,X,meta,valid,d,ids)
        frames.append(trial)
        calibration.append(c)
        folds.append(f)
    return decide(pd.concat(frames),base),pd.concat(calibration),pd.DataFrame(folds)


def recheck(table,X,b,meta,base):
    frozen = read_csv(HERE/'results/decisions.csv.gz')
    z = frozen[(frozen.venue=='okx')&(frozen.phase=='earlier')&frozen.ready]
    rerun,_,_ = test_grid(X,b,meta,base,[245],245*D,275*D)
    equal = np.testing.assert_array_equal
    equal(z.i,rerun.i)
    for name in METHODS:
        table['warm'].append(dict(method=name,n=len(z),changed=sum(z[name].values!=rerun[name].values)))
    for name in [n for n in rerun.columns if n.endswith(('Up','Down','Event','Early','Cut'))]:
        delta = abs(z[name].values-rerun[name].values)
        table['warm_scores'].append(dict(score=name,max_absolute=delta.max(),over_1e_8=sum(delta>1e-8)))


def score(table,g,b,tape,base,X,meta,c,f):
    start,end,days = 95*D,245*D,tuple(range(95,245,30))
    valid = available(meta,base)
    raw = dict(ind.events(b))
    verify_pressure(b,tape,valid,g)
    ridge_check(X,g,b,meta,valid,f,c,raw_labels(b,raw))
    active = actions(g)
    universe = [r for r in old.targets(b[:,4],b[:,1],end) if r[0]>=start+12]
    actual = {j:row for j,row in raw.items() if start+12<=j<end}
    cash,gap = prior.funding('okx',N+2*D)
    due = previous.due('okx')
    ledgers = {}
    quality(table,'okx','older',b[:end],g)
    for m in METHODS:
        a,e = measure(b,g,m,universe,cash)
        a.loc[gap[a.i+13]>gap[a.i+2],'funded_bp'] = np.nan
        a['stall'] = g.loc[a.i,'stall'].values
        a['cvd'] = g.loc[a.i,'cvd'].values
        a['with_stall'] = np.sign(a.stall)*a.s
        tag = dict(venue='okx',phase='older',method=m)
        log_method(b,a,e,table,tag,days)
        for rec,s in zip(table['summary'][-3:],(0,1,-1),strict=True):
            part = a[a.s==s] if s else a
            rec.update(net_positive=(part.net_bp>0).mean(),funded_n=part.funded_bp.count(),
                       early_f1=divide(2*rec['early'],rec['events']+rec['n']))
        ind.reconcile(g,a,e,actual,m)
        ind.accounts(b,due,a,pd.DataFrame(table['stress'][-36:]))
        ind.totals(a,e,pd.DataFrame(table['summary'][-3:]),None)
        miss,fp = diagnostic('okx','older',m,actual,a,e,g,active)
        table['misses'].append(miss)
        table['false'].append(fp)
        ledgers[m] = a
        if m.endswith('Gate'):
            filters(table,'okx','older',m,g,ledgers[m[:-4]],a)
    payoff(b,g,pd.DataFrame(table['payoff']),pd.concat(table['alerts']))
    flow,impact = ledgers['Flow'],ledgers['Impact']
    np.testing.assert_array_equal(flow.i,impact.i)
    table['paired'].append(pd.DataFrame(dict(i=flow.i,flow=flow.s,impact=impact.s,flow_net=flow.net_bp,
                           impact_net=impact.net_bp,diff=impact.net_bp-flow.net_bp,changed=flow.s!=impact.s)))


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    check()
    for manifest in ['SHA256SUMS','AUDIT.sha256']:
        subprocess.run(['sha256sum','--quiet','-c',manifest],cwd=HERE,check=True)
    table = defaultdict(list)
    b,tape,_,_ = market('okx')
    coverage,bad = complete(folder,b,tape)
    print(coverage,flush=True)
    table['coverage'].append(coverage)
    table['issues'].append(bad)
    X,meta,_ = design(b,tape)
    ref = baseline('okx')
    recheck(table,X,b,meta,ref)
    start,end = 95*D,245*D
    g,c,f = test_grid(X,b,meta,ref,range(95,245,30),start,end)
    table['folds'].append(f)
    table['calibration'].append(c[['seg','i',*[m+'Early' for m in CLOCKS]]])
    trace = g.drop(columns='i').reindex(range(start,end-12))
    trace.index.name = 'i'
    trace['ready'] = trace.Neutral.notna()
    table['decisions'].append(trace.reset_index().assign(venue='okx',phase='older'))
    score(table,g,b,tape,ref,X,meta,c,f)
    write(out,table)
    print('PASS',len(g),'ready,',len(table['stress']),'cost checks,',sum(r['changed'] for r in table['warm']),'common-window changes')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    main(args.folder,args.output)
