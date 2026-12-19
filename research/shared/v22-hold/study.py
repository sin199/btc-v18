"""One clock per emitted signal. Commission diagnostics never change a prediction."""
from collections import defaultdict
from pathlib import Path
import gzip
import sys
from market import (np,pd,validate,load_market,local,DEC18,SNAP,DAY,T,F,N,D,START,END,CUT)
from hold import path,stats,daily
from heads import forecasts


def save(path,frame):
    if path.suffix=='.gz':
        with path.open('wb') as out:
            with gzip.GzipFile(filename='',fileobj=out,mode='wb',mtime=0,compresslevel=6) as fp:
                frame.to_csv(fp,index=False,float_format='%.12g')
    else:
        frame.to_csv(path,index=False,float_format='%.12g')


def summary(out,group,table,signs=(0,1,-1)):
    for sign in signs:
        a=table if not sign else table[table.side==sign]
        out.append(dict(**group,side=sign,**stats(a)))


def pairs(k,name,first,second,rows):
    n=90
    pick=np.random.default_rng(2203).integers(n,size=(10000,13))
    draws=((pick[:,:,None]+np.arange(7))%n).reshape(10000,-1)[:,:n]
    def sample(points,h):
        day=(points.i.to_numpy()-CUT)//D
        assert ((day>=0)&(day<n)).all()
        y=points[f'dir{h}'].to_numpy()
        assert np.isfinite(y).all()
        def total(v):
            return np.bincount(day,weights=v,minlength=n)[draws].sum(1)
        return (y>0).mean(),total(y>0)/np.maximum(total(np.ones(len(day))),1),total(np.ones(len(day)))>0
    for h in [30,60]:
        a,x,ok1=sample(first,h)
        b,y,ok2=sample(second,h)
        use=ok1&ok2
        lo,hi=np.quantile((x-y)[use],[.00625,.99375]) if use.any() else (np.nan,np.nan)
        rows.append(dict(venue=k,comparison=name,h=h,first_n=len(first),second_n=len(second),
                         first=a,second=b,difference=a-b,lo=lo,hi=hi,draws=use.sum(),passed=use.all() and lo>0))


def build(src,dest):
    assert __debug__
    validate()
    dest.mkdir(parents=True)
    out=defaultdict(list)
    today,review,ledgers=[],[],[]
    for k in ['bn','okx']:
        b,m,q,d1,calls,rec=load_market(k,src)
        dated=daily(m,rec,k)
        today.append(dated)
        for period in ['dec18','dec19']:
            for name in ['V15','V17.1','Radar']+(['V16'] if k=='bn' else []):
                for delay in (1,0,5):
                    a=dated[(dated.period==period)&(dated.version==name)&(dated.delay==delay)]
                    for label,part in [('all',a),('V15_label',a[a.why=='震荡观察']),('ADX20',a[a.hour_adx<20])]:
                        tag=dict(venue=k,period=period,method=name,delay=delay,state=label)
                        summary(out['day_summary'],tag,part)
        # Timing and approval trace, including skipped confirmations and the source message.
        candidates=rec[(rec.signal!=0)&(rec.t>=DEC18-F)].copy()
        candidates.insert(0,'venue',k)
        candidates['source_time']=[local(t) for t in candidates.t]
        candidates['review_time']=[local(t+F) if t+F<=SNAP else '' for t in candidates.t]
        review.append(candidates.reset_index())
        choice,scores,params=forecasts(k,b,m,q)
        out['weights'].extend(params)
        idx=np.arange(95*D,END)
        save(dest/f'{k}-scores.csv.gz',pd.DataFrame(dict(i=idx,score30=scores[30][idx],
                         score60=scores[60][idx],signal=choice[idx],D1=d1[idx])))
        # Exact 90-day overlap with the earlier four-version benchmark.
        test=np.arange(CUT,N-12)
        signals={}
        for name in ['V15','V17.1','Radar']+(['V16'] if k=='bn' else []):
            a=rec.loc[test,name]
            signals[name]=(test[a!=0],a[a!=0].to_numpy(int))
        xi=test[choice[test]!=0]
        signals.update(V22=(xi,choice[xi]),D1_same=(xi,d1[xi]),D1=(test,d1[test]))
        old=test[calls[test]!=0]
        signals['V19']=(old,calls[old])
        for label,ix in [('V19',old),('V17',signals['V17.1'][0])]:
            shared=ix[choice[ix]!=0]
            signals['V22_at_'+label]=(shared,choice[shared])
            signals[label+'_same']=(shared,calls[shared] if label=='V19' else rec.loc[shared,'V17.1'].to_numpy(int))
        # Every V15 call gets a common +5 minute check. No backdating the pass/fail decision.
        origin=signals['V15'][0]
        origin=origin[origin+1<N-12]
        passed=rec.loc[origin,'pass'].to_numpy(bool)
        for label,idx0 in [('checked',origin),('passed',origin[passed]),('rejected',origin[~passed])]:
            signals[label]=(idx0+1,rec.loc[idx0,'signal'].to_numpy(int))
        signals['passed_early']=(origin[passed],rec.loc[origin[passed],'signal'].to_numpy(int))
        np.testing.assert_array_equal(signals['passed'][0],signals['V17.1'][0])
        main={}
        for name,(j,s) in signals.items():
            for delay in [1,0,5]:
                z=path(m,j,s,delay)
                tag=dict(venue=k,period='recent',method=name,delay=delay)
                summary(out['summary'],dict(**tag,state='all'),z)
                if delay!=1:
                    continue
                main[name]=z
                adx=rec.loc[j,'adx'].to_numpy()
                old_i=j-1 if name in ('V17.1','passed','rejected','checked') else j
                why=rec.loc[old_i,'why'].to_numpy()
                if name in ('V15','V17.1','V19','V22','D1','checked','rejected','passed'):
                    for group,mask in [('ADX20',adx<20),('other',adx>=20)]:
                        summary(out['summary'],dict(**tag,state=group),z[mask])
                if name in ('V15','V17.1','checked','rejected','passed'):
                    summary(out['summary'],dict(**tag,state='V15_label'),z[why=='震荡观察'])
                if name in ('V15','V17.1','V16','V19','V22','Radar','rejected'):
                    ledgers.append(z.assign(venue=k,method=name,adx=adx,why=why if name in
                                   ('V15','V17.1','rejected') else '',source_i=old_i))
        for label,a,c in [('approval','passed','rejected'),('new_vs_D1','V22','D1_same'),
                          ('delay_only','passed','passed_early'),('approval_vs_all','passed','checked')]:
            pairs(k,label,main[a],main[c],out['pairs'])
        for name,lo,hi in [('earlier',95*D,CUT),('common',95*D,END),('year',START,END)]:
            ix=np.arange(lo,hi)
            for model,s in [('D1',d1),('V22',choice)]:
                if name=='year' and model=='V22':
                    continue
                j=ix[s[ix]!=0]
                summary(out['summary'],dict(venue=k,period=name,method=model,delay=1,state='all'),path(m,j,s[j]))
        for period,lo,hi in [('dec18',DEC18,DEC18+DAY),('dec19',DEC18+DAY,SNAP)]:
            a=m[(lo-T)//60000:(hi-T)//60000]
            out['market'].append(dict(venue=k,period=period,minutes=len(a),open=a[0,0],
                              high=a[:,1].max(),low=a[:,2].min(),close=a[-1,3]))
        print(k,'V15',len(origin),'approved',passed.sum(),'V22',len(xi),flush=True)
    for name,rows in out.items():
        save(dest/f'{name}.csv',pd.DataFrame(rows))
    save(dest/'day.csv',pd.concat(today).sort_values(['venue','i','version','delay']))
    save(dest/'confirmation.csv',pd.concat(review))
    save(dest/'history.csv.gz',pd.concat(ledgers))
    frame=pd.DataFrame(__import__('json').loads((src/'trend.json').read_text()))
    save(dest/'trend.csv',frame[frame.t>=DEC18])


if __name__=='__main__':
    build(*map(Path,sys.argv[1:]))
