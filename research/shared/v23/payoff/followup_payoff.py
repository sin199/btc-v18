"""Check fee tolerance, concentration, and the seven-day frozen continuation."""
from freeze_extension import EXT,SIX,markets
from freeze_payoff import HERE,Path,sys,MINUTE,GZIP,np,pd,pin,read
from score_payoff import ENDPOINTS,trades,summary


def inspect(q):
    rows,splits=[],[]
    for d,_ in ENDPOINTS:
        all_=q[q.worth.eq('sent') | q.free.eq('sent')].copy()
        all_['side']=all_.vote
        all_['net']=all_.side*(all_[f'gross{d}']-all_[f'fund{d}'])-all_[f'fee{d}']
        all_['hit']=all_[f'y{d}'].eq(all_.side)
        all_['week']=(all_.j//288-275)//7
        selected=all_[all_.worth.eq('sent')]
        for k in ('okx','bn'):
            f=selected[(selected.venue==k)&(selected.year<2026)]
            pred=trades(f,'worth',d)
            assert f.complete.all()
            days=[]
            for y in range(2022,2026):
                g=pred[pred.year==y]
                remains=pred[pred.year!=y]
                by_week=np.zeros((52,2))
                np.add.at(by_week,g.week,np.c_[np.ones(len(g)),g.net])
                days.append(by_week)
                splits.append(dict(venue=k,delay=d,year=y,n=len(g),net=g.net.mean(),
                                   total=g.net.sum(),stress=g.stress_net.mean(),
                                   direction=int(sum(g.correct)),earlies=int(sum(g.hit)),
                                   without_year=remains.net.mean()))
            rng=np.random.default_rng(2317)
            a=np.zeros((10000,2))
            for by_week in days:
                a+=by_week[rng.integers(52,size=(len(a),52))].sum(1)
            valid=a[:,0]>0
            lo,hi=np.quantile(a[valid,1]/a[valid,0],[.025,.975])
            reference=all_[(all_.venue==k)&(all_.year<2026)&all_.complete]
            expect_net,expect_hit=0.,0.
            for _,part in reference.groupby(['year','week','side']):
                count=int(part.worth.eq('sent').sum())
                expect_net+=count*part.net.mean()
                expect_hit+=count*part.hit.mean()
            scale=(pred[f'fee{d}']/7).sum()
            breakeven=(pred.net+pred[f'fee{d}']).sum()/scale
            rows.append(dict(venue=k,delay=d,n=len(pred),avg=pred.net.mean(),
                        lo=lo,hi=hi,pressure=pred.stress_net.mean(),breakeven_per_side=breakeven,
                        gross=(pred.side*pred[f'gross{d}']).mean(),
                        actual_early=sum(pred.hit),matched_early=expect_hit,matched_bp=expect_net/len(pred),
                        discarded=int(sum(~valid))))
    return pd.DataFrame(rows),pd.DataFrame(splits)


def extended(k,c,members):
    b,ticks=markets(k)
    q=c[(c.venue==k)&(c.old|c['rank'].eq('sent')|c.free.eq('sent')|c.worth.eq('sent'))].copy()
    x=members[members.venue==k].set_index('j').reindex(q.j)
    q['wave_id']=x.wave_id.fillna(0).values.astype(np.int64)
    q['complete']=True
    src=pd.concat([read(SIX/'data/funding.csv'),read(EXT/'data/funding.csv')]).query('venue == @k')
    base=src.drop_duplicates('stamp',keep='last').set_index('stamp')
    prices=b.set_index('t').close
    rates=(base.mark.fillna(prices.reindex(base.index))*base.rate).to_dict()
    clock=(q.j.values+1)*5
    assert clock[-1]+59<len(ticks)
    end=ticks[clock+59,3].astype(np.int64)
    for d,lag in ENDPOINTS:
        ep=ticks[clock+lag,0].astype(np.int64)
        cash=np.array([sum(amount for stamp,amount in rates.items()
                          if t+lag*MINUTE<stamp<=t+60*MINUTE) for t in q.t])
        q[f'y{d}']=np.where(x[f'valid{d}'].eq(True),x.side,0).astype(int)
        q[f'gross{d}']=(end-ep)*10000./ep
        q[f'fee{d}']=7*(1+end/ep)
        q[f'stress{d}']=15*(1+end/ep)
        q[f'fund{d}']=cash*1e8/ep
    return q


def run(out):
    pin('FORECASTS','RESULTS','EXTENSION')
    q=read(HERE/'results/issues.csv.gz')
    c=read(HERE/'extension_calls.csv.gz')
    first=read(SIX/'results/members.csv.gz')
    first=first[first.ready]
    m=pd.concat([first,read(EXT/'results/new_members.csv.gz')],ignore_index=True)
    pooled,split=inspect(q)
    rows,coverage,issues=[],[],[]
    for k in ('okx','bn'):
        f=extended(k,c,m)
        template=m[m.venue==k]
        w=template.groupby('wave_id',as_index=False)[['valid15','valid89']].max().rename(
            columns={'wave_id':'wave','valid15':'usable15','valid89':'usable89'})
        w['side']=np.sign(w.wave)
        w['raw']=1 # This extension does not measure absent prior raw candidates.
        a,b=summary(f,w,k,2026)
        rows.extend(a)
        coverage.extend(b)
        issues.append(f)
    out.mkdir(parents=True,exist_ok=False)
    pooled.to_csv(out/'concentration.csv',index=False)
    split.to_csv(out/'year_detail.csv',index=False)
    pd.DataFrame(rows).to_csv(out/'extension_summary.csv',index=False)
    pd.DataFrame(coverage).drop(columns='recovered_no_old_candidate').to_csv(out/'extension_coverage.csv',index=False)
    pd.concat(issues,ignore_index=True).to_csv(out/'extension_issues.csv.gz',index=False,compression=GZIP)


if __name__=='__main__':
    run(Path(sys.argv[1]))
