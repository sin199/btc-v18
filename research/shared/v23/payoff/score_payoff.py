"""Grade locked opportunity rankings against the historical market-wide wave clock."""
from freeze_payoff import (HERE,WAVE,Path,sys,np,pd,GROUPS,D,STEP,H,MINUTE,START,RULES,GZIP,read,market,pin)
from settlement import settlement

VOTES=('old','rank','worth','free','redirect')
ENDPOINTS=((15,1),(89,2))


def cashflows(k,y,b,t):
    if y>=2024:
        return settlement(k,b)
    rows=read(HERE.parent/'timing/data/funding.csv').query('venue == @k')
    results={}
    for row in rows.itertuples():
        event=int(row.time_ms if abs(row.time_ms-row.stamp)>1000 else row.stamp)
        if event<=t.min() or event>t.max()+60*MINUTE:
            continue
        i=np.searchsorted(b.t.values,event,side='right')-1
        assert i>=0
        results[event]=b.close.iat[i]*row.rate
    return results


def book(k,y,b,ticks,valid,c,members):
    use=c.old | (c[list(RULES)]=='sent').any(axis=1)
    q=c[use].copy()
    j=q.j.to_numpy()
    np.testing.assert_array_equal(q.t,b.t.values[j])
    q['complete']=valid[j]
    z=members.set_index('j').reindex(j)
    q['wave_id']=z.wave.fillna(0).values.astype(np.int64)
    due=q.t.values+60*MINUTE
    funding=cashflows(k,y,b,q.t)
    stamps=np.asarray(sorted(funding),dtype=np.int64)
    running=np.r_[0.,np.cumsum([funding[t] for t in stamps])]
    clock=(j+1)*5
    end=ticks[clock+59,3].astype(np.int64)
    for delay,lag in ENDPOINTS:
        q[f'y{delay}']=np.where(z[f'valid{delay}'].eq(True),z.side,0).astype(int)
        p=ticks[clock+lag,0].astype(np.int64)
        f=running[np.searchsorted(stamps,due,'right')]-running[np.searchsorted(stamps,q.t.values+lag*MINUTE,'right')]
        q[f'gross{delay}']=np.where(q.complete,(end-p)*10000./p,np.nan)
        q[f'fund{delay}']=np.where(q.complete,f*1e8/p,np.nan)
        for fee,key in [(7,'fee'),(15,'stress')]:
            q[f'{key}{delay}']=np.where(q.complete,fee*(1+end/p),np.nan)
    return q


def trades(q,rule,d):
    on=q.old if rule in ('old','redirect') else q[rule].eq('sent')
    f=q[on].copy()
    f['side']=f.dual if rule=='old' else np.where(f.vote!=0,f.vote,f.dual)
    assert f.side.abs().eq(1).all()
    gross=f.side*f[f'gross{d}']
    net=gross-f.side*f[f'fund{d}']
    return f.assign(correct=gross.gt(0),hit=f[f'y{d}'].eq(f.side),net=net-f[f'fee{d}'],
                    stress_net=net-f[f'stress{d}'])


def summary(q,market_waves,k,y):
    base=sum(q.old)
    data,ages=[],[]
    for d,_ in ENDPOINTS:
        eligible=market_waves[market_waves[f'usable{d}']]
        misses={}
        for rule in VOTES:
            t=trades(q,rule,d)
            caught=set(t.wave_id[t.hit])
            assert caught<=set(eligible.wave)
            misses[rule]=caught
            for s in (0,1,-1):
                f=t if not s else t[t.side==s]
                gross=f[f'gross{d}']*f.side
                n=len(f)
                covered=f[f.hit].wave_id.nunique()
                data.append(dict(venue=k,year=y,delay=d,rule=rule,side=s,sent=n,
                      known=sum(f.complete),direction=sum(f.correct),correct=f.correct.mean(),
                      eligible=sum(f[f'y{d}']!=0),early=sum(f.hit),waves=covered,
                      net=f.net.mean(),stress=f.stress_net.mean(),gross=gross.mean(),
                      lead_min=((abs(f.wave_id[f.hit])-f.t[f.hit])/MINUTE-d/60.).mean(),
                      net_per_old=f.net.sum()/base if s==0 and f.complete.all() else np.nan))
        for s in (0,1,-1):
            e=eligible if not s else eligible[eligible.side==s]
            keys=set(e.wave)
            absent=set(e.wave[e.raw.eq(0)])
            old=keys&misses['old']
            for rule,caught in misses.items():
                hits=keys&caught
                ages.append(dict(venue=k,year=y,delay=d,side=s,rule=rule,
                       usable=len(keys),hit=len(hits),missed=len(keys-hits),gain=len(hits-old),
                       lost=len(old-hits),recovered_no_old_candidate=len(absent&hits)))
    return data,ages


def paired(k,head):
    rng=np.random.default_rng(2316)
    acc=np.zeros((10000,2),int)
    rows=[]
    for y,w,old,new,start in head:
        n=13 if y==2026 else 52
        v=np.zeros((n,2),int)
        week=(w.onset-start)//(7*D*STEP)
        assert week.between(0,n-1).all()
        change=w.wave.isin(new).astype(int)-w.wave.isin(old).astype(int)
        np.add.at(v,week,np.c_[w.usable89,change].astype(int))
        sample=v[rng.integers(n,size=(10000,n))].sum(1)
        if y<2026:
            acc+=sample
        valid=sample[:,0]>0
        lo,hi=np.quantile(sample[valid,1]/sample[valid,0],[.025,.975])
        rows.append(dict(venue=k,year=y,usable=sum(w.usable89),old=len(old),new=len(new),
                         delta=(len(new)-len(old))/sum(w.usable89),low=lo,high=hi))
    source=[r for r in rows if r['year']<2026]
    total={key:sum(r[key] for r in source) for key in ('usable','old','new')}
    valid=acc[:,0]>0
    lo,hi=np.quantile(acc[valid,1]/acc[valid,0],[.025,.975])
    rows.append(dict(venue=k,year=0,**total,delta=(total['new']-total['old'])/total['usable'],low=lo,high=hi))
    return rows


def run(out):
    pin('FORECASTS')
    c=read(HERE/'predictions/calls.csv.gz')
    w=read(WAVE/'results/waves.csv.gz')
    m=read(WAVE/'results/members.csv.gz')
    issues=[]
    summary_rows,cover_rows,pairs=[],[],[]
    head={k:[] for k in ('okx','bn')}
    for k,y in GROUPS:
        b,tape,valid,_=market(k,y)
        def group(t):
            return t[(t.venue==k)&(t.year==y)]
        cohort=group(w)
        f=book(k,y,b,tape,valid,group(c),group(m))
        for d,_ in ENDPOINTS:
            old=trades(f,'old',d)
            want=set(old.wave_id[old.hit])
            assert want==set(cohort.wave[cohort[f'old{d}']=='hit'])
        new=trades(f,'rank',89)
        head[k].append((y,cohort,want,set(new.wave_id[new.hit]),b.t.iat[START]-STEP))
        issues.append(f)
        a0,b0=summary(f,cohort,k,y)
        summary_rows.extend(a0)
        cover_rows.extend(b0)
        print(k,y,'89s',len(want),int(sum(new.hit)),new.wave_id[new.hit].nunique(),flush=True)
    z=pd.concat(issues,ignore_index=True)
    for k in head:
        t=z[(z.venue==k)&(z.year<2026)]
        wo=w[(w.venue==k)&(w.year<2026)]
        assert wo.wave.is_unique
        aa,bb=summary(t,wo,k,0)
        summary_rows.extend(aa)
        cover_rows.extend(bb)
        pairs.extend(paired(k,head[k]))
    out.mkdir(exist_ok=False,parents=True)
    z.to_csv(out/'issues.csv.gz',index=False,compression=GZIP)
    for name,rows in [('summary',summary_rows),('coverage',cover_rows),('paired',pairs)]:
        pd.DataFrame(rows).to_csv(out/f'{name}.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
