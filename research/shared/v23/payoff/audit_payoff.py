"""Audit the score ledger with minute timestamps, set joins and block multiplicities."""
from collections import defaultdict
from score_payoff import (HERE,WAVE,VOTES,Path,sys,GROUPS,D,H,STEP,MINUTE,START,np,pd,read,market,pin)
from audit_timing import eq
from audit_wave import labels,partition
from audit_grade import rates


def prices(k,y,b,ticks,valid,issued):
    if y>=2024:
        funding=rates(k,b)
    else:
        src=read(HERE.parent/'timing/data/funding.csv').query('venue == @k')
        bars={r.t:r.close for r in b.itertuples()}
        funding={}
        for r in src.itertuples():
            t=r.time_ms if abs(r.stamp-r.time_ms)>1000 else r.stamp
            close=t-t%STEP
            if close in bars:
                funding[t]=bars[close]*r.rate
    base=int(b.t.iat[0])-STEP
    by_time=b.set_index('t').close
    for row in issued.itertuples():
        assert row.j==(row.t-base)//STEP-1
        assert row.complete==valid[row.j]
        for d,lag in [(15,1),(89,2)]:
            et=row.t+lag*MINUTE
            end=row.t+60*MINUTE
            if not row.complete:
                assert np.isnan(getattr(row,f'gross{d}')) and getattr(row,f'y{d}')==0
                continue
            price=ticks[(et-base)//MINUTE,0]/10000.
            exit_=by_time[end]
            charge=sum(amt for u,amt in funding.items() if et<u<=end)/price*10000.
            gross=(exit_/price-1)*10000.
            eq([gross,charge,7*(1+exit_/price),15*(1+exit_/price)],
               [getattr(row,f'{name}{d}') for name in ('gross','fund','fee','stress')])


def events(q,w,members):
    keys={j:s for s,rows in partition(members,30).items() for j in rows}
    index={r.j:r for r in members.itertuples()}
    for row in members.itertuples():
        assert row.wave==keys[row.j]
    for d in (15,89):
        eligible=set(row.wave for row in members.itertuples()
                     if row.ready and getattr(row,f'second{d}')==row.side and row.t+d*1000<=abs(row.wave)-600000)
        assert eligible==set(w.wave[w[f'usable{d}']])
    for row in q.itertuples():
        f=index.get(row.j)
        assert row.wave_id==(f.wave if f else 0)
        for d in (15,89):
            expected=f.side if f and getattr(f,f'second{d}')==f.side and (
                f.t+d*1000<=abs(f.wave)-600000) else 0
            assert getattr(row,f'y{d}')==expected


def group_rows(q,w,summary,coverage):
    by_rule=defaultdict(set)
    amount={}
    for r in summary.itertuples():
        nets,press,gr,lead,outcomes=[],[],[],[],[]
        wave=set()
        possible=0
        complete=0
        exact=0
        for a in q.itertuples():
            active=a.old if r.rule in ('old','redirect') else getattr(a,r.rule)=='sent'
            s=a.dual if r.rule=='old' or not a.vote else a.vote
            if not active or (r.side and r.side!=s):
                continue
            raw=s*getattr(a,f'gross{r.delay}')
            gross=raw-s*getattr(a,f'fund{r.delay}')
            net=gross-getattr(a,f'fee{r.delay}')
            pressure=gross-getattr(a,f'stress{r.delay}')
            valid=getattr(a,f'y{r.delay}')
            outcomes.append(raw>0)
            gr.append(raw)
            nets.append(net)
            press.append(pressure)
            complete+=int(a.complete)
            possible+=int(valid!=0)
            if valid==s:
                exact+=1
                wave.add(a.wave_id)
                lead.append((abs(a.wave_id)-a.t)/MINUTE-r.delay/60)
        eq([len(nets),complete,sum(outcomes),possible,exact,len(wave)],
           [r.sent,r.known,r.direction,r.eligible,r.early,r.waves])
        stats=[np.nanmean(n) if len(n) and np.isfinite(n).any() else np.nan for n in [outcomes,nets,press,gr,lead]]
        eq(stats,[r.correct,r.net,r.stress,r.gross,r.lead_min])
        if not r.side:
            expected=sum(nets)/sum(q.old) if len(nets)==complete else np.nan
            eq(expected,r.net_per_old)
            by_rule[r.rule,r.delay]=wave
    for r in coverage.itertuples():
        use=w[f'usable{r.delay}']&(w.side.eq(r.side) if r.side else True)
        eligible=set(w.wave[use])
        hidden=set(w.wave[use&w.raw.eq(0)])
        kept=by_rule[r.rule,r.delay]&eligible
        old=by_rule['old',r.delay]&eligible
        eq([len(eligible),len(kept),len(eligible-kept),len(kept-old),len(old-kept),len(hidden&kept)],
           [r.usable,r.hit,r.missed,r.gain,r.lost,r.recovered_no_old_candidate])
    return by_rule


def ci(k, by_year, table):
    rng=np.random.default_rng(2316)
    subtotal=np.zeros((10000,2))
    for year,eligible,old,new,start in by_year:
        n=52 if year<2026 else 13
        counts=np.zeros((n,2))
        for u in eligible.itertuples():
            if u.usable89:
                week=(u.onset-start)//(7*D*STEP)
                counts[week]+=[1,int(u.wave in new)-int(u.wave in old)]
        index=np.zeros((10000,n),int)
        for col in rng.integers(n,size=index.shape).T:
            index[np.arange(len(col)),col]+=1
        trial=index@counts
        lo,hi=np.percentile(trial[:,1]/trial[:,0],[2.5,97.5])
        r=table[table.year==year].iloc[0]
        eq([len(old),len(new),lo,hi],[r.old,r.new,r.low,r.high])
        if year<2026:
            subtotal+=trial
    row=table[table.year==0].iloc[0]
    eq(np.percentile(subtotal[:,1]/subtotal[:,0],[2.5,97.5]),[row.low,row.high])


def run(out):
    pin('FORECASTS','RESULTS')
    issues=read(HERE/'results/issues.csv.gz')
    w=read(WAVE/'results/waves.csv.gz')
    m=read(WAVE/'results/members.csv.gz')
    summary=read(HERE/'results/summary.csv')
    covers=read(HERE/'results/coverage.csv')
    pairs=read(HERE/'results/paired.csv')
    packed=read(HERE/'predictions/calls.csv.gz')
    stages=defaultdict(list)
    checks=[]
    for k,y in GROUPS:
        def pick(t):
            return t[(t.venue==k)&(t.year==y)]
        b,t,v,x=market(k,y)
        q,group,members=map(pick,(issues,w,m))
        p=pick(packed)
        selected=p[p.old|p['rank'].eq('sent')|p.worth.eq('sent')|p.free.eq('sent')]
        pd.testing.assert_frame_equal(selected.reset_index(drop=True),q[p.columns].reset_index(drop=True))
        prices(k,y,b,t,v,q)
        labels(b,t,v,x,members)
        events(q,group,members)
        r=group_rows(q,group,pick(summary),pick(covers))
        stages[k].append((y,group,r['old',89],r['rank',89],b.t.iat[START]-STEP))
        checks.append(dict(venue=k,year=y,prices=len(q),unverified=int(sum(~q.complete)),
                           events=len(group),members=len(members)))
        print(k,y,'return, wave and summary verified',flush=True)
    for k in stages:
        def past(t):
            return t[(t.venue==k)&(t.year<2026)]
        def pooled(t):
            return t[(t.venue==k)&(t.year==0)]
        group_rows(past(issues),past(w),pooled(summary),pooled(covers))
        ci(k,stages[k],pairs[pairs.venue==k])
    pd.DataFrame(checks).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
