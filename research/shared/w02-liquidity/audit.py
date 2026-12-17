"""W02 arithmetic audit and future perturbations. No market downloads."""
import argparse
from importlib.util import spec_from_file_location,module_from_spec
from pathlib import Path
from liquidity import (D,DAYS,N,START,W01,T,F,design,raw_inputs,fold,references,np,pd)
from numpy.testing import assert_allclose as close, assert_array_equal as equal

# W01 checks independently reconstruct prices, events and funding without the W01 scoring functions.
spec = spec_from_file_location('w01_checks',W01/'verify.py')
check = module_from_spec(spec)
spec.loader.exec_module(check)


def sample_weights(seed):
    blocks = np.random.default_rng(seed).integers(90,size=(10000,13))
    weights = np.zeros((10000,90),int)
    for n in range(90):
        np.add.at(weights,(np.arange(10000),(blocks[:,n//7]+n%7)%90),1)
    return weights


def bounds(series,weights,alpha):
    daily = series.groupby(series.index//D).agg(['sum','size']).reindex(range(275,365),fill_value=0)
    num,denom = (weights@daily.values).T
    assert (denom>0).all()
    return np.quantile(num/denom,[alpha/2,1-alpha/2])


def match(timeline,base,ix,start,end,train,rows):
    """Reconstruct every nearest control by filtering the complete array, no group keys."""
    c = base[:,4]
    r2 = np.r_[0,np.diff(np.log(c))**2]
    vol = np.sqrt(.5*(np.convolve(r2,np.ones(12)/12)[:N]+np.convolve(r2,np.ones(D)/D)[:N]))
    hour = np.r_[np.zeros(12),1e4*(c[12:]-c[:-12])/c[:-12]]
    levels = np.digitize(vol,np.percentile(vol[train],[25,50,75]))
    drift = np.select([hour< -50,hour>50],[-1,1],default=0)
    clock = ((np.arange(N)+1)//48)%6
    logvol = np.log(np.maximum(vol,1e-12))
    vstd,hstd = logvol[train].std(),hour[train].std()
    possible = {}
    eligible = set(ix)
    for e,(_,first,*_,ok) in timeline.items():
        if start<=e<end:
            for i in ok:
                if i in eligible and i+2<=first:
                    possible.setdefault(i,[]).append(e)
    neg = np.setdiff1d(ix,list(possible))
    grouped = {}
    for i,ends in possible.items():
        j = neg[(abs(neg-i)>12)&(levels[neg]==levels[i])&
                (clock[neg]==clock[i])&(drift[neg]==drift[i])]
        dist = np.hypot((logvol[j]-logvol[i])/vstd,(hour[j]-hour[i])/hstd)
        best = np.lexsort((j,dist))[:10]
        for e in ends:
            if e>=start+12 and len(best):
                grouped.setdefault(e,[]).append((i,j[best],dist[best]))
    expected = []
    for e,slots in grouped.items():
        for i,negs,dists in slots:
            expected.extend((e,i,j,d,1/len(slots)/len(negs)) for j,d in zip(negs,dists))
    order = ['e','pos','neg']
    actual = rows.sort_values(order)[order+['distance','weight']].values
    close(actual,sorted(expected),rtol=1e-8,atol=1e-10)


def inputs_check(k,raw,data,grid):
    b,_,oi,_,_ = raw
    t = oi.ts_ms.values
    q = oi[k+'_btc'].to_numpy().copy()
    if k=='okx':
        daily = pd.read_csv(Path(__file__).resolve().parent/'inputs/okx-daily.csv')
        conflicts = daily[~(np.isclose(daily.btc,daily.same_ts,rtol=0,atol=1e-7)|
                              np.isclose(daily.btc,daily.last_4h,rtol=0,atol=1e-7))]
        equal(t[~oi.okx_ok],conflicts.ts_ms+20*3600000)
        q[~oi.okx_ok] = np.nan
    released = pd.Series(q,index=t+(0 if k=='bn' else 48*F))
    ii = np.arange(185*D,N)
    signal = T+(ii+1)*F
    last = ((signal-F)//(48*F))*(48*F)
    for z,lag in enumerate([48,D]):
        expected = np.log(released.loc[last].values/released.loc[last-lag*F].values)
        close(data['groups']['FlowOI'][ii,z-8],expected,atol=1e-12)
    orig = pd.read_csv(W01/'results/decisions.csv.gz')
    base = orig[(orig.phase=='archive')&(orig.venue==k)]
    expected = base.ready.values.copy()
    excluded = ~np.isfinite(data['groups']['FlowOI'][START:N-12,-8:-6]).all(1)
    expected[excluded] = False
    equal(grid.i,base.i[expected])
    equal(grid.Neutral_score,base.Neutral_score[expected])
    equal(grid.choice,base.choice[expected])
    assert excluded.sum()==(720 if k=='okx' else 0)


def future(k,raw,grid,ref,day):
    # Freeze V18 baseline inputs. Change price, flow, depth and OI only beyond this cutoff.
    b,mask,oi,(volume,buy,cm),depth = raw
    test = grid[grid.seg==day]
    j = int(test.i.iloc[len(test)//2])
    tail = np.arange(j+1,N)
    shocked,oi = b.copy(),oi.copy()
    buy,cm = buy.copy(),cm.copy()
    scale = np.exp(.012*np.sin(tail))
    shocked[tail,1:5] *= scale[:,None]
    cm[tail] *= scale[:,None]
    buy[tail] = volume[tail]-buy[tail]
    shocked[tail,6] = buy[tail].sum(1)
    if depth is not None:
        depth = depth.copy()
        depth.loc[tail,'bid1'] *= 1.5
    oi.loc[oi.ts_ms>T+F*j,k+'_btc'] *= 1.15
    source = design(k,shocked,mask,oi,(volume,buy,cm),depth)
    altered,_,_ = fold(shocked,source,ref,day)
    equal(test.i,altered.i)
    cols = list(altered)
    close(test.loc[test.i<=j,cols].to_numpy(float),
          altered.loc[altered.i<=j,cols].to_numpy(float),rtol=1e-9,atol=1e-11)
    assert abs(test.loc[test.i>j,'FlowOI_score'].values-altered.loc[altered.i>j,'FlowOI_score'].values).max()>.001


def score_check(g,pairs,tests,ranking,methods):
    record = {}
    for m in methods:
        score = g[m+'_score']
        win = .5+.5*np.sign(score.loc[pairs.pos].values-score.loc[pairs.neg].values)
        equal(win,pairs[m])
        by_event = (pairs.weight*win).groupby(pairs.e).sum()
        record[m] = by_event
        for d in [0,*DAYS]:
            sample = by_event if d==0 else by_event[(by_event.index//D-275)//30==(d-275)//30]
            r = ranking[(ranking.seg==d)&(ranking.method==m)].iloc[0]
            assert len(sample)==r.n
            close(r.win,sample.mean())
    delta = record['FlowOI']-record['PricePair']
    close([tests.lo,tests.hi],bounds(delta,sample_weights(190202),.025))
    close(tests.delta,delta.mean())
    assert tests.valid==10000 and tests.ranking==(tests.lo>0)
    for m in methods+['Adaptive','AdaptiveNeutral']:
        r = g[g[m+'_score']>=g[m+'_cut']]
        last,sent = -10,{}
        for i,side in zip(r.i,r.choice):
            if side and i>last+6:
                sent[i] = side
                last = i
        equal(g[m],[sent.get(i,0) for i in g.i])
    equal(g.Direction,(g.FlowOI!=0)*np.sign(g.long-g.short))
    equal(g.Adaptive_score,g.FlowOI_score)
    equal(g.AdaptiveNeutral_score,g.Neutral_score)

def verify(folder,transfer,out):
    def load(n,k,extra=False):
        comp = n in ['decisions','alerts','events','train_pairs','test_pairs'] and not extra
        file = (transfer if extra else folder)/(n+'.csv'+('.gz' if comp else ''))
        frame = pd.read_csv(file,float_precision='round_trip')
        return frame[frame.venue==k]
    false = []
    for k in ('bn','okx'):
        raw = raw_inputs(k)
        b = raw[0]
        data = design(k,*raw)
        ref = references(k,*raw[:2])
        grid = load('decisions',k)
        equal(grid.i,np.arange(START,N-12))
        assert grid.loc[~grid.ready,['Neutral','FlowOI','Direction']].isna().all().all()
        grid = grid[grid.ready].set_index('i',drop=False)
        grid.index.name = None
        inputs_check(k,raw,data,grid)
        timeline = dict(check.events(b))
        folds = load('folds',k)
        pairs = load('test_pairs',k)
        training = load('train_pairs',k)
        ix = np.flatnonzero(data['ready'])
        for row in folds.itertuples():
            day = row.seg
            assert row.train_last<row.cal_first<=row.cal_last<row.test_first
            tr = ix[(ix>=(day-90)*D)&(ix+12<(day-30)*D)]
            test = ix[(ix>=day*D)&(ix+12<(day+30)*D)]
            match(timeline,b,tr,(day-90)*D,(day-30)*D,tr,training[training.seg==day])
            match(timeline,b,test,day*D,(day+30)*D,tr,pairs[pairs.seg==day])
            future(k,raw,grid,ref,day)
        score_check(grid,pairs,load('tests',k).iloc[0],load('ranking',k),['Neutral',*data['groups']])
        print(k,len(training),'train,',len(pairs),'test pairs, OI bounds and future perturbations passed',flush=True)
        raw_events = {t:v for t,v in timeline.items() if START+12<=t<N}
        due = check.funding(k)
        grid['Transfer'] = (grid.Neutral!=0)*np.sign(grid.long-grid.short)
        weights = sample_weights(190203)
        primary = load('alerts',k)
        for extra in [False,True]:
            a,e,s,stress = [load(name,k,extra) for name in ['alerts','events','summary','stress']]
            for m,stats in s.groupby('method'):
                acts,events = a[a.method==m],e[e.method==m]
                check.reconcile(grid,acts,events,raw_events,m)
                check.accounts(b,due,acts,stress[stress.method==m])
                check.totals(acts,events,stats.assign(phase='matched'),None)
                if extra:
                    tab = load('paired',k,True)
                    result = tab[tab.method==m].iloc[0]
                    orig = primary[primary.method==result.base].set_index('i')
                    net = acts.set_index('i').net_bp
                    delta = net.reindex(orig.index,fill_value=0)-orig.net_bp
                    close([result.lo,result.hi],bounds(delta,weights,.05))
                    close([result.net_lo,result.net_hi],bounds(net,weights,.05))
                    close([result.net,result.delta_net],[net.mean(),delta.mean()])
                    if m=='Direction':
                        continue
                for reason,count in check.why_false(raw_events,acts).items():
                    false.append(dict(venue=k,method=m,reason=reason,n=count))
            print(k,'transfer' if extra else 'main',len(a),'alerts,',len(e),'event rows,',len(stress),'cost rows')
    out.mkdir(exist_ok=False,parents=True)
    pd.DataFrame(false).sort_values(['venue','method','reason']).to_csv(out/'false.csv',index=False)
    print('PASS')


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('Enable assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('results',type=Path)
    parser.add_argument('transfer',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    verify(args.results,args.transfer,args.output)
