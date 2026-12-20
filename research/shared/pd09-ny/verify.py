"""Independent replication with log ratios, BFGS, EW-01, direct settlement and day frequencies."""
import sys,subprocess
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.special import expit
from scipy.optimize import minimize
H=Path(__file__).resolve().parent
P=H.parent/'pd08-timing'
sys.path.insert(0,str(P))
import ew01 as ew
eq=np.testing.assert_array_equal
close=np.testing.assert_allclose
F=ew.F
names='ret60 ret15 position range volume weekend above_back below_back'.split()


def read(file):
    return pd.read_csv(H/file,float_precision='round_trip')


def convert(frame):
    return {int(r.t):dict(o=r.o,h=r.h,l=r.l,c=r.c,v=r.v) for r in frame.itertuples()}


def vector(b,stamp):
    points=[b[stamp-F*j] for j in range(1,17)]
    assert all(ew.valid_bar(a) for a in points)
    c=np.array([a['c'] for a in points])
    denom=np.sqrt(sum(np.log(c[:12]/c[1:13])**2))
    hi=max(z['h'] for z in points[:12])
    lo=min(z['l'] for z in points[:12])
    top=max(z['h'] for z in points[3:15])
    bot=min(z['l'] for z in points[3:15])
    above=any(z['h']>top for z in points[:3]) and c[0]<top
    below=any(z['l']<bot for z in points[:3]) and c[0]>bot
    return [np.log(c[0]/c[k])/denom if denom else 0 for k in [12,3]]+[
        (c[0]-lo)/(hi-lo) if hi>lo else 0,(hi-lo)/c[0],
        4*sum(z['v'] for z in points[:3])/sum(z['v'] for z in points[3:15]),
        int((stamp//86400000+3)%7>=5),int(above),int(below)]


def target(p,stamp,delay=15):
    state=ew.classify(p,stamp+delay*1000,ew.Policy(delay_ms=delay*1000))
    return state,p['first_side'] if state=='early' else 0


def refit(calls):
    bars=convert(read('../pd08-timing/archive/ny.csv.gz'))
    stamps=read('../pd08-timing/history-js/primary.csv').query('hour==9 and common==1').decision
    assert max(stamps)+12*F<min(calls.decision_ms)
    x=np.array([vector(bars,t) for t in stamps])
    y=np.array([target(ew.path(bars,'bn',t-F),t)[1] for t in stamps])
    eq([len(x),sum(y==1),sum(y==-1)],[1349,77,90])
    coeff=read('frozen/coefficients.csv')
    errors=[]
    for model,n in [('base',6),('full',8)]:
        mu=x[:,:n].mean(0)
        scale=x[:,:n].std(0)
        z=lambda X:np.column_stack([np.ones(len(X)),np.clip((X[:,:n]-mu)/scale,-5,5)])
        a=z(x)
        test=z(calls[names].to_numpy())
        coefs=[]
        for s,label in [(1,'up'),(-1,'down')]:
            yes=y==s
            w=np.where(yes,.5/yes.sum(),.5/(~yes).sum())
            def objective(v):
                f=a@v
                loss=np.dot(w,np.logaddexp(0,np.where(yes,-f,f)))+.05*v[1:]@v[1:]
                grad=(w*(expit(f)-yes))@a+np.r_[0,.1*v[1:]]
                return loss,grad
            fit=minimize(objective,np.zeros(n+1),method='BFGS',jac=True,options={'gtol':1e-10})
            assert max(abs(fit.jac))<1e-7
            m=coeff[(coeff.model==model)&(coeff.side==s)].iloc[0]
            close(fit.x,m[['bias']+names[:n]].to_numpy(float),atol=1e-6)
            errors.append(max(abs(test@fit.x-calls[model+'_'+label])))
            coefs.append(fit.x)
        diff=coefs[0]-coefs[1]
        eq(np.sign(test@diff),calls[model])
        if n==8:
            cut=np.median(abs(a@diff))
            close(cut,calls.cut.to_numpy(),atol=1e-6)
            eq(abs(test@diff)>=cut,calls.keep)
    assert max(errors)<1e-5
    return max(errors)


def pnl(b,t,side,lag):
    x=b[t+lag*60000]['o']
    y=b[t+11*F]['c']
    move=(y-x)/x
    return [int(move*side>0),side*10000*move,side*10000.001*move-7*(2+move),
            side*10000.005*move-15*(2+move)]


def winter():
    bars=convert(read('winter/bars.csv.gz'))
    prior=read('follow/winter.csv')
    assert len(prior)==555
    for r in prior.itertuples():
        t=r.decision_ms
        assert pd.Timestamp(t,unit='ms',tz='UTC').tz_convert('America/New_York').strftime('%H:%M')=='09:10'
        features=vector(bars,t)
        assert r.wick==features[-1]-features[-2]
        assert r.reverse==np.sign(bars[t-13*F]['c']-bars[t-F]['c'])
        u={k:bars[k] for k in range(t-25*F,t+12*F,F)}
        state,s=target(ew.path(u,'bn',t-F),t)
        assert state==r.state and s==r.y
        pool,_=ew.event_pool(u,'bn',t-11*F,t+12*F,{})
        event=next((a['side'] for a in pool if ew.edge(a,t-F,t+15000,u,ew.Policy())=='confirmed'),0)
        assert event==r.market
    for r in read('follow/costs.csv').itertuples():
        assert r.valid
        close(pnl(bars,r.decision_ms,r.side,r.lag),[r.correct,r.gross,r.net,r.stress],atol=1e-8)
    return len(prior)


def bootstrap(g,tests,w):
    assert len(tests)==6
    for r in tests.itertuples():
        points,sims=[],[]
        for s in [1,-1]:
            a=g[g.y==s]
            difference=(a.full.to_numpy()-a[r.control].to_numpy())*s/2
            freq=w[:,a.i.to_numpy()//288-95]
            points.append(difference.mean())
            with np.errstate(invalid='ignore'):
                sims.append(freq@difference/freq.sum(1))
        d=(sims[0]+sims[1])/2
        valid=d[np.isfinite(d)]
        lo,hi=np.percentile(valid,[5/48,100-5/48])
        eq(len(valid),r.valid)
        close([np.mean(points),lo,hi],[r.delta,r.lo,r.hi],atol=1e-10)


def main(out):
    if not __debug__ or out.exists(): raise ValueError('Need fresh path and assertions')
    for file in ['INPUTS','PRICES','FROZEN','RESULTS','WINTER','FOLLOW','../pd03-clock/INPUTS']:
        path=H/(file+'.sha256')
        subprocess.run(['sha256sum','-c','--quiet',path.name],cwd=path.parent,check=True)
    old=read('../w11-expansion/inputs/earlier.csv.gz')
    mins=ew.minute_groups(read('prices/bars.csv').to_dict('records'))
    calls=read('results/ledger.csv')
    frozen=read('frozen/calls.csv')
    cols=['venue','i','decision_ms','base','full','wick','keep','prior','trend','long','short','reverse']
    eq(calls[cols],frozen[cols])
    err=refit(calls)
    n=winter()
    draws=np.random.default_rng(191209).integers(270,size=(10000,39))
    w=np.zeros((10000,270),np.int16)
    for j in range(270):
        w[np.arange(10000),(draws[:,j//7]+j%7)%270]+=1
    rows=[]
    for (v,t),g in calls.groupby(['venue','start']):
        def take(key):
            a=read('results/'+key+'.csv')
            return a[(a.venue==v)&(a.start==t)]
        if t=='2024-12-16':
            bars=convert(old[old.venue==v])
        else:
            file='binance.bin' if v=='bn' else 'okx.bin'
            bars=convert(pd.DataFrame(np.fromfile(H/'../..'/file,'<f8').reshape(105120,-1)[:,:6],columns=list('tohlcv')))
        start=min(bars)+95*ew.DAY
        end=max(bars)+F
        events,unknown=ew.event_pool(bars,v,start,end,{})
        active=set(g.decision_ms-F)
        graph={}
        for event in events:
            e=event['t']
            graph[e]=[j for j in range(e-12*F,e-F,F) if j in active and ew.edge(event,j,j+F+15000,bars,ew.Policy())=='confirmed']
        matches=ew.greedy(graph)
        by_time={matches[e['t']]+F:e['side'] for e in events if e['t'] in matches}
        for r in g.itertuples():
            stamp=r.decision_ms
            assert pd.Timestamp(stamp,unit='ms',tz='UTC').tz_convert('America/New_York').strftime('%H:%M')=='09:10'
            values=vector(bars,stamp)
            close(values,[getattr(r,k) for k in names],atol=1e-9)
            assert r.wick==values[-1]-values[-2] and r.market==by_time.get(stamp,0)
            p=ew.path(bars,v,stamp-F)
            assert target(p,stamp)==(r.state,r.y)
            for sec in (0,89,90):
                assert target(p,stamp,sec)[1]==getattr(r,'delay'+str(sec))
            pp=ew.path(bars,v,stamp-F,mins if r.state in ('both','uncertain') else {})
            if r.state in ('both','uncertain'): assert pp['refinement']=='verified'
            assert target(pp,stamp)==(r.refined,r.minute)
        for r in take('costs').itertuples():
            sub=g[g.keep] if r.gate else g
            data=[pnl(bars,a.decision_ms,getattr(a,r.rule),r.wait) for a in sub.itertuples()
                  if getattr(a,r.rule) and (r.side==0 or r.side==getattr(a,r.rule))]
            assert len(data)==r.n and r.missing==0
            if data:
                z=np.array(data)
                close([z[:,0].sum(),*z[:,1:].mean(0)],[r.correct,r.gross,r.net,r.stress],atol=1e-8)
        for r in take('directions').itertuples():
            s=g[r.rule].to_numpy().copy()
            if r.gate: s[~g.keep.to_numpy()]=0
            if r.label=='delay90': s[:]=0
            side=g[r.label].to_numpy()==r.side
            total=sum(e['side']==r.side for e in events) if r.label=='market' else sum(side)
            hit=sum(side&(s==r.side))
            eq([hit,total-hit,sum(side&(s==0)),sum(side&(s==-r.side))],[r.right,r.missed,r.silent,r.wrong])
        bootstrap(g,take('tests'),w)
        rows.append(dict(venue=v,start=t,n=len(g),early=sum(g.y!=0),minute=sum(g.minute!=0),market=len(events),
                        unknown=len(unknown),tests=6,max_score_error=err,winter_checked=n,status='PASS'))
        print(rows[-1],flush=True)
    pd.DataFrame(rows).to_csv(out,index=False)


if __name__=='__main__':
    main(Path(sys.argv[1]))
