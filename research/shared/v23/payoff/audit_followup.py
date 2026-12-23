"""Verify the positive-subset intervals and archived continuation separately."""
from collections import defaultdict
from freeze_payoff import (HERE,Path,sys,json,np,pd,D,STEP,H,MINUTE,read,clocks,pin)
from freeze_extension import EXT,SIX,DAY0,FIRST,markets
from clocks_wave import inputs
from audit_timing import eq
from audit_payoff_fit import recursive_export,verify_budget


def concentration():
    f=read(HERE/'results/issues.csv.gz').query('year < 2026')
    summary=read(HERE/'followup/concentration.csv')
    detail=read(HERE/'followup/year_detail.csv')
    for r in summary.itertuples():
        cells=defaultdict(list)
        weeks={y:np.zeros((52,2)) for y in range(2022,2026)}
        total,pressure,early,gross,fee=[],[],0,[],[]
        for a in f[f.venue==r.venue].itertuples():
            if (a.free!='sent' and a.worth!='sent') or not a.complete:
                continue
            d=r.delay
            s=a.vote
            fee_row=getattr(a,f'fee{d}')
            raw=s*getattr(a,f'gross{d}')
            net=raw-s*getattr(a,f'fund{d}')-fee_row
            week=(a.j//D-275)//7
            acted=a.worth=='sent'
            hit=s==getattr(a,f'y{d}')
            cells[a.year,week,s].append((acted,net,hit))
            if acted:
                total.append(net)
                pressure.append(net+fee_row-getattr(a,f'stress{d}'))
                gross.append(raw)
                fee.append(fee_row)
                early+=int(hit)
                weeks[a.year][week]+=[1,net]
        estimate,possible=0.,0.
        for group in cells.values():
            z=np.asarray(group)
            estimate+=z[:,0].sum()*z[:,1].mean()
            possible+=z[:,0].sum()*z[:,2].mean()
        count=len(total)
        eq([count,np.mean(total),np.mean(pressure),np.mean(gross),early,estimate/count,possible,
            (sum(total)+sum(fee))/(sum(fee)/7)],
           [r.n,r.avg,r.pressure,r.gross,r.actual_early,r.matched_bp,r.matched_early,r.breakeven_per_side])
        seed=np.random.default_rng(2317)
        samples=np.zeros((10000,2))
        for year,table in weeks.items():
            a=detail[(detail.venue==r.venue)&(detail.delay==r.delay)&(detail.year==year)].iloc[0]
            n,value=table.sum(0)
            eq([n,value,value/n if n else np.nan,(sum(total)-value)/(count-n)],
               [a.n,a.total,a.net,a.without_year])
            freq=np.zeros((10000,52),int)
            for col in seed.integers(52,size=freq.shape).T:
                freq[np.arange(len(col)),col]+=1
            samples+=freq@table
        valid=samples[:,0]>0
        assert sum(~valid)==r.discarded
        eq(np.percentile(samples[valid,1]/samples[valid,0],[2.5,97.5]),[r.lo,r.hi])


def continuation():
    c=read(HERE/'extension_calls.csv.gz')
    old=read(HERE/'predictions/calls.csv.gz').query('year == 2026')
    q=read(HERE/'followup/extension_issues.csv.gz')
    recent=pd.concat([read(SIX/'results/issues.csv.gz'),read(EXT/'results/new_alerts.csv.gz')])
    calendar=pd.concat([read(SIX/'forecasts/actions.csv'),read(EXT/'forecasts/actions.csv')])
    m=pd.concat([read(SIX/'results/members.csv.gz'),read(EXT/'results/new_members.csv.gz')])
    for k in ('okx','bn'):
        b,tape=markets(k)
        z=clocks(b,inputs(b))
        rec=json.loads((HERE/'predictions/models'/f'{k}-2026-335.json').read_text())
        f=c[c.venue==k]
        a=calendar[calendar.venue==k]
        j=np.arange(DAY0,len(b)-H)
        j=j[np.isfinite(z.values[j]).all(1)&((j<FIRST-H)|(j>=FIRST))]
        p=recursive_export(rec,z.values[j])
        sign=np.sign(p)
        good=(sign!=0)&(abs(p)>=np.where(sign>0,rec['cuts'][0],rec['cuts'][1]))
        mask=good|np.isin(j,a.j)
        np.testing.assert_array_equal(j[mask],f.j)
        eq(p[mask],f.pred)
        eq(sign[mask],f.vote)
        eq(good[mask],f.raw)
        eq((good & (abs(p)>=16) &
            np.where(sign==1,rec['calibration'][0]['enabled'],rec['calibration'][1]['enabled']))[mask],
           f.economic)
        np.testing.assert_array_equal(f.j[f.old],a.j)
        eq(f.dual[f.old],a.dual)
        hist=old[old.venue==k]
        joined=pd.concat([hist,f])
        for name in ('rank','worth','free'):
            on=joined.economic if name=='worth' else joined.raw
            assert verify_budget(joined.j,on,joined.old,2026,name)==joined[name].to_list()
        rows=q[q.venue==k]
        prior=recent[recent.venue==k].set_index('j')
        old_rows=rows[rows.old].set_index('j')
        for d,lag in [(15,1),(89,2)]:
            cols=[f'gross{lag}',f'fund{lag}',f'fee{lag}',f'y{d}']
            eq(old_rows[[f'gross{d}',f'fund{d}',f'fee{d}',f'y{d}']],prior[cols].reindex(old_rows.index))
        cert=m[m.venue==k].set_index('j')
        rates=pd.concat([read(SIX/'data/funding.csv'),read(EXT/'data/funding.csv')]).query('venue == @k')
        rates=rates.drop_duplicates('stamp',keep='last')
        mark=b.set_index('t').close
        cash={r.stamp:r.rate*(r.mark if np.isfinite(r.mark) else mark[r.stamp]) for r in rates.itertuples()}
        beginning=b.t.iat[0]-STEP
        for row in rows.itertuples():
            due=row.t+60*MINUTE
            expected_wave=cert.at[row.j,'wave_id'] if row.j in cert.index else 0
            assert row.wave_id==expected_wave
            for d,lag in [(15,1),(89,2)]:
                t=row.t+lag*MINUTE
                price=tape[(t-beginning)//MINUTE,0]/10000.
                finish=mark[due]
                expected=cert.at[row.j,'side'] if row.j in cert.index and cert.at[row.j,f'valid{d}'] else 0
                eq([expected,(finish/price-1)*10000.,7*(1+finish/price),
                    sum(v for u,v in cash.items() if t<u<=due)*10000./price],
                   [getattr(row,f'{col}{d}') for col in ('y','gross','fee','fund')])
        print(k,'archived continuation checked',flush=True)


if __name__=='__main__':
    pin('FORECASTS','RESULTS','EXTENSION','FOLLOWUP')
    concentration()
    continuation()
