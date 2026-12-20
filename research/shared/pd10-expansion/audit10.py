"""Independent audit. No PD-10 imports. EW-01 timestamp logic, BFGS and algebraic costs."""
import sys,subprocess
from pathlib import Path
import pandas as pd
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
H=Path(__file__).resolve().parent
sys.path.insert(0,str(H.parent/'pd08-timing'))
import ew01 as ew
F=300000
same=np.testing.assert_array_equal
close=np.testing.assert_allclose


def read(file):
    return pd.read_csv(H/file,float_precision='round_trip')


def raw(frame):
    return {int(x.t):dict(o=x.o,h=x.h,l=x.l,c=x.c,v=x.v) for x in frame.itertuples()}


def compute(b,t):
    q=[b[t-j*F] for j in range(1,17)]
    c=np.array([x['c'] for x in q])
    h=max(z['h'] for z in q[3:15])
    l=min(z['l'] for z in q[3:15])
    above=c[0]<h and any(z['h']>h for z in q[:3])
    below=c[0]>l and any(z['l']<l for z in q[:3])
    s=int(below)-int(above)
    if not s: return 0,None
    assert all(ew.valid_bar(z) for z in q)
    v=[x['v'] for x in q]
    sq=np.log(c[:-1]/c[1:])**2
    return s,[.5*np.log(sum(sq[:12])),int((t//86400000+3)%7>=5),.5*np.log(4*sum(sq[:3])/sum(sq[3:])),
              np.log(4*sum(v[:3])/sum(v[3:15])),(c[0]-l if s>0 else h-c[0])/(h-l)]


def fit(g):
    cols='rv weekend compression flow depth'.split()
    archive=raw(read('../pd08-timing/archive/ny.csv.gz'))
    stamps=read('../pd08-timing/history-js/primary.csv').query('hour==9 and common==1').decision
    assert max(stamps)+12*F<min(g.t)
    rows=[]
    for t in stamps:
        s,x=compute(archive,t)
        if s:
            p=ew.path(archive,'bn',t-F)
            assert p['valid']
            rows.append([t,s,*x,abs(p['expansion_side'])])
    close(rows,read('frozen/history.csv').to_numpy(),atol=1e-9)
    errors=[]
    for sign,d in g.groupby('wick'):
        z=np.array([r[2:] for r in rows if r[1]==sign])
        y=z[:,-1]
        close(d.rate,y.mean())
        for name,k in [('vol',1),('full',5)]:
            x=z[:,:k]
            def augment(a):
                return np.column_stack((np.ones(len(a)),((a-x.mean(0))/x.std(0)).clip(-5,5)))
            A=augment(x)
            def fn(w):
                pred=A@w
                return (np.logaddexp(0,pred)-pred*y).mean()+.05*sum(w[1:]**2), (expit(pred)-y)@A/len(A)+.1*np.r_[0,w[1:]]
            res=minimize(fn,np.zeros(k+1),jac=True,method='BFGS',options={'gtol':1e-11})
            assert max(abs(res.jac))<1e-8
            pred=expit(augment(d[cols[:k]].to_numpy())@res.x)
            errors.append(max(abs(pred-d[name])))
            same(pred>=np.median(expit(A@res.x)),d[name+'_send'])
    assert max(errors)<1e-7
    return max(errors)


def validate(g):
    old=read('../w11-expansion/inputs/earlier.csv.gz')
    log=read('prices/sources.csv')
    assert len(log)==247 and (log.status=='ok').all() and log.sha256.str.fullmatch('[a-f0-9]{64}').all()
    m=read('prices/bars.csv.gz')
    assert len(m)==14820
    m.bar_ms=m.t//F*F
    groups=ew.minute_groups(m.to_dict('records'))
    prev=ew.minute_groups(read('../pd09-ny/prices/bars.csv').to_dict('records'))
    grid=read('../pd09-ny/frozen/calls.csv')
    diag=read('runway.csv')
    assert len(diag)==220
    scores=[]
    den=[]
    markets=[]
    for (v,a),d in g.groupby(['venue','start']):
        if a.startswith('2024'):
            b=raw(old[old.venue==v])
        else:
            k='binance' if v=='bn' else 'okx'
            b=raw(pd.DataFrame(np.fromfile(H/'../..'/(k+'.bin'),'<f8').reshape(105120,-1)[:,:6],columns=list('tohlcv')))
        obs=grid[(grid.venue==v)&(grid.start==a)]
        active=set(obs.decision_ms-F)
        pool,missing=ew.event_pool(b,v,min(b)+95*ew.DAY,max(b)+F,{})
        graph={}
        for e in pool:
            j=e['t']
            graph[j]=[u for u in range(j-12*F,j-F,F) if u in active and ew.edge(e,u,u+F+15000,b,ew.Policy())=='confirmed']
        links=ew.greedy(graph)
        targets={links[e['t']]+F:e['side'] for e in pool if e['t'] in links}
        markets.extend((v,a,e['side']) for e in pool)
        for t in obs.decision_ms:
            sign,x=compute(b,t)
            p=ew.path(b,v,t-F,prev)
            y=p['first_side'] if ew.classify(p,t+15000,ew.Policy())=='early' else 0
            den.append((v,a,y))
            if not sign: continue
            r=d[d.t==t].iloc[0]
            assert sign==r.wick and r.market==targets.get(t,0)
            close(x,r['rv weekend compression flow depth'.split()].to_numpy(float),atol=1e-9)
            for u in range(t,t+12*F,F):
                assert ew.refine(v,u,b[u],groups)[1]=='verified'
            p=ew.path(b,v,t-F,groups)
            assert r.expansion==p['expansion_side'] and r.hit==abs(r.expansion) and y==r.y15
            for sec in [0,15,89,90]:
                state=ew.classify(p,t+sec*1000,ew.Policy(delay_ms=sec*1000))
                assert state==r['state'+str(sec)] and r['y'+str(sec)]==(p['first_side'] if state=='early' else 0)
            for lag in [1,2,5,10]:
                u=t+lag*60000
                move=b[t+11*F]['c']/groups[v,u//F*F][u]['o']-1
                if y==sign:
                    row=diag[(diag.venue==v)&(diag.t==t)&(diag.lag==lag)]
                    assert len(row)==1
                    record=row.iloc[0]
                    assert record.keep==r.full_send and record.side==sign
                    assert record.min_lead*60000==p['lower_ms']-u
                    x=groups[v,u//F*F][u]['o']
                    mx=max(sign*(b[j]['c']-x)*1e4/x for j in range(u//F*F,t+12*F,F))
                    close(mx,record.max_favorable_close_bp,atol=1e-8)
                    assert record.both==int(p['lower_ms']>=u+600000 and mx>=50-1e-8)
                check=[sign*move*10000,sign*move*10000.001-7*(2+move),sign*move*10000.005-15*(2+move)]
                close(check,[r[k+str(lag)] for k in ['gross','net','stress']],atol=1e-8)
        scores.append(dict(venue=v,start=a,n=len(d),events=len(pool),unknown=len(missing),ny=len(obs),minutes=60*len(d)))
        print(scores[-1],flush=True)
    return scores,den,markets


def stats(g,den,markets):
    quality=read('results/quality.csv')
    cost=read('results/cost.csv')
    for r in quality.itertuples():
        def count(data):
            return sum((r.venue=='all' or (v,a)==(r.venue,r.start)) and y!=0 and (not r.side or y==r.side)
                       for v,a,y in data)
        sub=g if r.venue=='all' else g[(g.venue==r.venue)&(g.start==r.start)]
        if r.side: sub=sub[sub.wick==r.side]
        def pick(z):
            return z if r.rule=='all' else z[z[r.rule+'_send']==1]
        d=pick(sub)
        hit=sum(d.y15==d.wick)
        good=sum(d.market==d.wick)
        same([len(d),hit,sum(d.y15==-d.wick),count(den)-hit,count(markets)-good,sum(d.hit)],
             [r.n,r.right,r.wrong,r.miss,r.market_miss,r.expanded])
        random=sum(len(pick(z))*np.mean(z.y15==z.wick) for _,z in sub.groupby(['venue','start','wick']))
        close(random,r.random_right)
        c=cost[(cost.venue==r.venue)&(cost.start==r.start)&(cost.side==r.side)&(cost.rule==r.rule)]
        for u in c.itertuples():
            col='net'+str(u.lag)
            expected=sum(len(pick(z))*z[col].mean() for _,z in sub.groupby(['venue','start','wick']))
            close([d[col].sum(),expected],[u.net*u.n,u.random_net*u.n],atol=1e-8)
    rng=np.random.default_rng(1010)
    rep=np.zeros((10000,3))
    for a,z in g.groupby('start'):
        weeks=rng.integers(39,size=(10000,39))
        w=np.vstack([np.bincount(x,minlength=39) for x in weeks])
        for x in z.itertuples():
            day=(pd.Timestamp(x.t,unit='ms')-pd.Timestamp(str(int(a[:4])+1)+'-03-21')).days
            delta=[(x.full-x.hit)**2-(s-x.hit)**2 for s in (x.rate,x.vol)]
            rep+=w[:,day//7,None]*np.array([*delta,1])
    close(np.percentile(rep[:,:2]/rep[:,2:], [2.5,97.5],axis=0).T,read('results/intervals.csv')[['low','high']],atol=1e-10)


def main(out):
    if not __debug__ or out.exists(): raise ValueError('Use assertions and a new output path')
    for file in ['INPUTS','PRICES','PRIOR','FROZEN','RESULTS','../pd03-clock/INPUTS']:
        file=H/(file+'.sha256')
        subprocess.run(['sha256sum','--quiet','-c',file.name],cwd=file.parent,check=True)
    g=read('results/ledger.csv')
    frozen=read('frozen/calls.csv')
    pd.testing.assert_frame_equal(frozen,g[frozen.columns])
    err=fit(g)
    scores,den,markets=validate(g)
    stats(g,den,markets)
    pd.DataFrame(scores).assign(max_probability_error=err,status='PASS').to_csv(out,index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
