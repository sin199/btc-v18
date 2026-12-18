"""Post-hoc causal supplement. Clean has priority; its future timing is unavailable."""
from argparse import ArgumentParser
from collections import defaultdict
from pathlib import Path
import tempfile

from base10 import (np,pd,D,SPLITS,VENUES,universe,grid,utc,build,load,read,indices,roll,lag)
from evaluate10 import paired,received,funding
from audit09 import match,alerts,metrics,stress,ratio
from run10 import save
from sklearn.metrics import average_precision_score


def candidates(d,reference):
    r = reference.loc[d.index]
    a = r[['up','down','cut','seg']].copy()
    x = pd.DataFrame(dict(up=d.last_up,down=d.last_down,cut=d.cut,seg=r.seg))
    for g in (a,x):
        g['score'] = g[['up','down']].max(axis=1)
        g['side'] = np.sign(g.up-g.down).astype(int)
    eligible = lambda g:(g.score>=g.cut)&(g.side!=0)
    original,new = eligible(a),eligible(x)
    assert not (new&~d.ready.astype(bool)).any()
    yield 'Clean',a
    yield 'Last',x
    for name in ('Union','Agree'):
        extra = ~original&new
        if name=='Agree':
            extra &= a.side==x.side
        joint = a.copy()
        joint.loc[extra] = x.loc[extra]
        joint['extra'] = extra
        yield name,joint


def rank(k,period,b,d,frames,u,out):
    c = b[:,4]
    sigma = np.sqrt(roll((1e4*np.log(c/lag(c)))**2,12))
    labels = pd.DataFrame(0,index=d.index,columns=[1,-1])
    for _,s,f,slots in u:
        for j in slots:
            if f-j>=3:
                labels.at[j,s] = 1
    for seg,r in frames['Last'].groupby('seg'):
        fitted = sigma[indices(int(seg))[0]]
        cap = np.quantile(fitted,.99)
        for state in ('all','normal','hot'):
            t = r.index[d.loc[r.index,'ready'].to_numpy(bool)]
            if state!='all':
                t = t[(sigma[t]>cap)==(state=='hot')]
            for goal in ('either','signed'):
                for name in ('Clean','Last'):
                    pair = frames[name].loc[t,['up','down']].to_numpy()
                    y = labels.loc[t].to_numpy()
                    target,pred = ((y.max(1),pair.max(1)) if goal=='either' else
                                   (y.ravel(),pair.ravel()))
                    ap = average_precision_score(target,pred) if target.sum() else np.nan
                    out['ranking'].append(dict(venue=k,period=period,seg=seg,method=name,
                        group=state,cap_bp=cap,goal=goal,rows=len(target),positives=target.sum(),
                        rate=ratio(target.sum(),len(target)),ap=ap,
                        raw=((pair.max(1)>=frames[name].loc[t,'cut'])&(pair[:,0]!=pair[:,1])).sum()))


def analyze(k,b,reference,history,out):
    for period,(start,stop) in SPLITS.items():
        d = history[(history.venue==k)&(history.period==period)].set_index('i')
        np.testing.assert_array_equal(d.index,np.arange(start,stop-12))
        u = universe(b,start,stop)
        frames = dict(candidates(d,reference))
        rank(k,period,b,d,frames,u,out)
        book = {}
        for name,g in frames.items():
            calls = grid.sent(g)
            if name in ('Last','Clean'):
                assert calls==d.loc[d[name]!=0,name].to_dict()
            valid = g if name!='Last' else g[d.ready.astype(bool)]
            e,hits,near = match(b,u,valid,calls)
            a = alerts(b,calls,g,hits,near)
            key = dict(venue=k,period=period,method=name)
            if len(a):
                if period=='main':
                    funding(k,b,a)
                if 'extra' in g:
                    a['source'] = np.where(g.loc[a.i,'extra'],'Last','Clean')
                else:
                    a['source'] = name
                out['alerts'].append(a.assign(**key))
                out['stress'].extend(dict(**key,**row) for row in stress(b,a))
            book[name] = a,e
            out['events'].append(e.assign(**key))
            for side in (0,1,-1):
                m = metrics(a,e,side)
                m['early_f1'] = ratio(2*m['early'],m['events']+m['sent'])
                out['summary'].append(dict(**key,**m))
            for sec in (0,15,89,90):
                out['delivery'].append(dict(**key,**received(a,e,sec)))
            if name not in ('Union','Agree'):
                continue
            old,ev = book['Clean']
            prior = d.loc[d.Clean!=0,'Clean'].to_dict()
            added = set(calls)-set(prior)
            lost = set(prior)-set(calls)
            assert all(calls[i]==prior[i] for i in set(calls)&set(prior))
            assert all(any(j in calls for j in range(i-6,i)) for i in lost)
            extra_n = int(a.source.eq('Last').sum()) if len(a) else 0
            assert extra_n<=len(added)
            out['switch'].append(dict(**key,old=len(prior),new=len(calls),added=len(added),
                direct=extra_n,retimed_clean=len(added)-extra_n,displaced=len(lost),
                early_gained=(e.early&~ev.early).sum(),early_lost=(~e.early&ev.early).sum(),
                false_delta=(len(calls)-e.i.count())-(len(prior)-ev.i.count())))
            for i in sorted(lost|added):
                out['actions'].append(dict(**key,i=i,utc=utc(i),original=prior.get(i,0),
                        new_side=calls.get(i,0),source=('blocked' if i in lost else
                        'Last' if g.at[i,'extra'] else 'Clean')))
            if period in ('main','prior'):
                out['tests'].append(dict(**key,**paired(period,book['Clean'],book[name])))
        for j,(e,s,f,slots) in enumerate(u):
            entry = dict(venue=k,period=period,e=e,utc=utc(e),side=s,first=f,
                         windows=sum(i+3<=f for i in slots))
            for name,(_,matches) in book.items():
                item = matches.iloc[j]
                entry[name] = item.early_reason
                entry[name+'_i'] = item.i
            out['transition'].append(entry)


def run(folder,source,output):
    data,ref = load(folder)
    history = read(source/'decisions.csv.gz')
    out = defaultdict(list)
    for k in VENUES:
        analyze(k,data[k][0],ref[k],history,out)
    save(output,out)


if __name__=='__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)/'reference'
        build(folder)
        run(folder,args.input,args.output)
