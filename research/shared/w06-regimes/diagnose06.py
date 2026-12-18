"""Post-result explanations only. Never alter a historical forecast or add an alert."""
import argparse
from collections import defaultdict
from pathlib import Path

from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_bipartite_matching

from inputs06 import KEYS,T,F,PERIODS,D,checks,read_csv,bars,ind,np,pd,divide,old
from design06 import choose
from replay06 import METHODS,write


def concentration(table,tag,x,n,days):
    first,stop = days
    size = stop-first
    v = x.groupby(x.i//D).net_bp.agg(['sum','size']).reindex(range(first,stop),fill_value=0)
    total = v['sum'].values
    selected = v['size']>0
    count = np.bincount(n//D-first,minlength=size)
    if not len(n):
        return
    assert sum(count)==len(n)
    starts = np.random.default_rng(190606).integers(size,size=(10000,(size+6)//7,1))
    draw = ((starts+np.arange(7))%size).reshape(10000,-1)[:,:size]
    y,m = total[draw].sum(1),count[draw].sum(1)
    lo,hi = np.quantile(y[m>0]/m[m>0],[.0125,.9875])
    def omit(idx,length):
        parts = slice(idx,idx+length)
        return divide(total.sum()-total[parts].sum(),len(n)-count[parts].sum())
    values = pd.Series([omit(j,7) for j in range(size-6)])
    info = dict(**tag,original=len(n),taken=len(x),days=selected.sum(),
                per_original=total.sum()/len(n),lo=lo,hi=hi,valid=sum(m>0),
                omit_week_min=values.min(),omit_week_max=values.max())
    if selected.any():
        for label,fn in [('best',np.argmax),('worst',np.argmin)]:
            j = np.flatnonzero(selected)[fn(total[selected])]
            info[label+'_day'] = first+j
            info[label+'_bp_sum'] = total[j]
            info['omit_'+label] = omit(j,1)
    table['concentration'].append(info)


def attribution(table,x,tag):
    p,s = x.PoolNet,x.StateNet
    cat = np.select([(p==0)&(s==0),p==0,s==0,p==s],
                    ['neither','state_only','pool_only','same'],default='opposite')
    parts = []
    for label in ['neither','state_only','pool_only','same','opposite']:
        a = x[cat==label]
        parts.append(dict(**tag,group=label,n=len(a),delta=a['diff'].sum(),
                          state_sum=a.StateNet_bp.sum(),pool_sum=a.PoolNet_bp.sum(),
                          contribution=divide(a['diff'].sum(),len(x))))
    np.testing.assert_allclose(sum(y['delta'] for y in parts),x['diff'].sum(),atol=1e-8)
    table['attribution'].extend(parts)


def calibration(table,tag,b,g):
    for sample,q in [('ready',g),('fixed',g[g.Neutral!=0])]:
        for model in ['Pool','State','OwnLag','Cross','Scale','Tilt','Lag']:
            mu = q[model+'Mu'].values
            side,action,best = choose(mu,q.Neutral.values)
            entry = b[q.i+2,1]
            finish = b[q.i+12,4]
            gross = (finish/entry-1)*1e4*side
            actual = old.net(entry,finish,side)
            for state in [-1,0,1,2]:
                for subset,mask in [('all',side!=0),('active',action!=0),('skipped',(action==0)&(side!=0))]:
                    if state>=0:
                        mask = mask & (q.state.values==state)
                    def avg(x):
                        return divide(x[mask].sum(),mask.sum())
                    w = gross[mask]
                    table['calibration'].append(dict(**tag,sample=sample,model=model,state=state,subset=subset,
                        n=len(w),expected=avg(best),gross=avg(gross),actual=avg(actual),
                        accuracy=avg(gross>0),absolute=avg(abs(gross)),win_bp=divide(sum(w[w>0]),sum(w>0)),
                        loss_bp=divide(sum(w[w<=0]),sum(w<=0)),signed_alignment=divide(w.sum(),sum(abs(w)))))


def ceilings(table,tag,events,q):
    # A certificate is an injective event -> eligible bar mapping. No price forecasts here.
    all_slots = set(q.i)
    fixed = set(q.loc[q.Neutral!=0,'i'])
    signals = {m:dict(zip(q.i,choose(q[m+'Mu'].values)[1])) for m in ['State','Pool']}
    for lead in (0,2):
        windows = [(e,d,[j for j in ok if j+lead<=first]) for e,(d,first,*_,ok) in events.items()]
        for universe,slots in [('ready',all_slots),('fixed',fixed)]:
            for model,mode in [('Oracle','any'),('Pool','active'),('Pool','aligned'),
                               ('State','active'),('State','aligned')]:
                def valid(j,d):
                    if j not in slots:
                        return False
                    if model=='Oracle':
                        return True
                    value = signals[model][j]
                    return value!=0 if mode=='active' else value==d
                edges = [(r,j) for r,(_,d,w) in enumerate(windows) for j in w if valid(j,d)]
                ids = {j:i for i,j in enumerate(sorted({j for _,j in edges}))}
                matches = []
                if ids:
                    x = csr_matrix((np.ones(len(edges)),([r for r,_ in edges],[ids[j] for _,j in edges])),
                                   shape=(len(events),len(ids)))
                    mapping = maximum_bipartite_matching(x,perm_type='column')
                    reverse = list(ids)
                    matches = [(r,reverse[j]) for r,j in enumerate(mapping) if j>=0]
                    assert set(matches).issubset(set(edges))
                    assert len(matches)==len(set(j for r,j in matches))
                    assert len(matches)==sum(maximum_bipartite_matching(x.T.tocsr(),perm_type='column')>=0)
                key = dict(**tag,minutes=lead*5,sample=universe,model=model,condition=mode)
                table['capacity'].append(dict(**key,events=len(events),windows=sum(bool(w) for _,_,w in windows),
                       reachable=len({r for r,_ in edges}),max_hits=len(matches),max_recall=divide(len(matches),len(events))))
                for r,j in matches:
                    table['matches'].append(dict(**key,e=windows[r][0],s=windows[r][1],i=j))


def main(folder,out):
    if out.exists():
        raise FileExistsError(out)
    checks()
    table = defaultdict(list)
    data = read_csv(folder/'decisions.csv.gz')
    a = read_csv(folder/'alerts.csv.gz')
    pairs = read_csv(folder/'paired.csv')
    for k in KEYS:
        b = bars(k)
        raw = dict(ind.events(b))
        for phase,(start,end) in PERIODS.items():
            def take(x):
                return x[(x.venue==k)&(x.phase==phase)]
            g = take(data[data.ready])
            events = {e:t for e,t in raw.items() if start*D+12<=e<end*D}
            key = dict(venue=k,phase=phase)
            ceilings(table,key,events,g)
            calibration(table,key,b,g)
            attribution(table,take(pairs),key)
        for phase,span in [('main',(275,365)),('prior',(95,275))]:
            first,end = span
            x = a[a.i.between(first*D,end*D-1)]
            venue = x[x.venue==k]
            orig = venue[venue.method=='Neutral'].i.values
            for m in METHODS:
                z = venue[venue.method==m]
                concentration(table,dict(venue=k,phase=phase,method=m),z,orig,span)
                if k=='bn':
                    remote = x[(x.venue=='okx')&(x.method==m)]
                    common = z.merge(remote,on='i',suffixes=('_bn','_okx'),validate='1:1')
                    table['overlap'].append(dict(phase=phase,method=m,bn=len(z),okx=len(remote),
                        shared=len(common),aligned=sum(common.s_bn==common.s_okx),
                        bn_sum=z.net_bp.sum(),okx_sum=remote.net_bp.sum(),
                        bn_shared=common.net_bp_bn.sum(),okx_shared=common.net_bp_okx.sum()))
    write(out,table)


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--output',required=True,type=Path)
    args = p.parse_args()
    main(args.folder,args.output)
