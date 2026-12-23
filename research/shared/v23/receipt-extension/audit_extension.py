"""Verify native input bytes, new model routing, chronological gates and outcomes."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
from io import BytesIO, StringIO
import json
from zipfile import ZipFile

from extend import (HERE, Path, sys, VENUES, WAVE, START, END, MINUTE, STEP, D, SLOT, OLD_N,
                    BLOCK, KEY, pin, read, np, pd, tape, inputs, clocks, tree, weights, PRICE, prior_ledger)
from audit_timing import eq, scan, tree_prob
from audit_wave import partition


def raw_verification(k):
    catalog=read(HERE/'data/sources.csv')
    catalog=catalog[catalog.venue==k]
    for kind,rows in catalog.groupby('kind'):
        observations=[]
        for r in rows.itertuples():
            binary=(HERE/'data/raw'/r.file).read_bytes()
            content=gzip.decompress(binary) if r.file.endswith('.gz') else binary
            assert sha256(content).hexdigest()==r.sha256
            if kind=='funding':
                payload=json.loads(content)
                series=payload if k=='bn' else payload['data']
                actual={}
                for rec in series:
                    t=int(rec['fundingTime'])
                    stamp=round(t/SLOT)*SLOT
                    if START<=stamp<=END:
                        actual[stamp]=[t,float(rec['fundingRate' if k=='bn' else 'realizedRate']),
                                       float(rec['markPrice']) if k=='bn' else np.nan]
                ledger=read(HERE/'data/funding.csv')
                f=ledger[ledger.venue==k].set_index('stamp')
                assert set(actual)==set(f.index)
                for stamp, values in actual.items():
                    eq(f.loc[stamp,['time_ms','rate','mark']].astype(float),values)
            elif k=='bn':
                assert (HERE/'data/raw'/(r.file+'.CHECKSUM')).read_text().split()==[r.sha256,r.file]
                with ZipFile(BytesIO(content)) as z:
                    f=csv.DictReader(StringIO(z.read(z.namelist()[0]).decode()))
                    values=[[int(a['open_time']),*(float(a[key]) for key in
                            ('open','high','low','close','volume'))] for a in f]
                assert len(values)==r.rows
                observations.extend(values)
            else:
                f=json.loads(content)['data']
                assert len(f)==r.rows
                observations.extend([int(a[0]),*(float(a[n]) for n in (1,2,3,4,6))]
                                    for a in f if int(a[0])>=START and a[8]=='1')
        if kind!='funding':
            expected=read(HERE/f'data/{k}-{kind}.csv.gz')
            eq(np.asarray(sorted(observations)),expected.values)


def replay_gate(k,b,x,c,a):
    h=tree(k,2026)
    frame=clocks(b,x)[h['features']]
    j=np.arange(OLD_N,len(b)-12)
    j=j[np.isfinite(frame.values[j]).all(1)]
    u,d=[tree_prob(h['heads'][str(s)],frame.values[j])/cut
         for s,cut in zip((1,-1),h['cuts'],strict=True)]
    chosen=((u>=1)&(u>d))|((d>=1)&(d>u))
    eq(j[chosen],c.j)
    eq(np.sign(u[chosen]-d[chosen]),c.a1)
    eq(b.t.values[c.j],c.t)
    w=weights(k,2026,BLOCK)
    data=np.clip((x[PRICE].values[c.j]-w['mean'])/w['scale'],-5,5)
    score=data@np.asarray(w['coef']).T+w['bias']
    votes=np.sign(score[:,0]-score[:,1])
    eq(np.where(votes,votes,c.a1),c.dual)
    eq(np.where(x.ret12.values[c.j]==0,c.a1,np.sign(x.ret12.values[c.j])),c.hour)
    prev=read(WAVE/'calls.csv.gz').query('venue == @k and year == 2026 and old == "sent"')
    daily=Counter(v//D for v in prev.j)
    last=int(prev.j.max())
    used=[]
    for z in c.itertuples():
        day=z.j//D
        if z.j-last<6:
            expect='cooldown'
        elif daily[day]==3:
            expect='daily'
        else:
            expect='sent'
            daily[day]+=1
            last=z.j
            used.append(z.j)
        assert expect==z.state
    eq(a.j,used)


def outcomes(k,b,m,valid,q):
    historical=prior_ledger(k,2026,read(HERE.parent/'labels-test/results/issues.csv.gz'))
    base=int(b.t.iat[0])-STEP
    points=b.set_index('t').close
    raw=read(HERE/'data/funding.csv').query('venue == @k')
    mark={r.stamp:r.rate*(r.mark if r.mark==r.mark else points[r.stamp]) for r in raw.itertuples()}
    prior=list(historical.itertuples())
    q=q.sort_values('t')
    for r in q.itertuples():
        assert r.complete==bool(valid[r.j-OLD_N])
        assert r.exit_ms==r.t+60*MINUTE
        close=points[r.t]
        exit_px=points[r.exit_ms]
        for lag in (1,2,3):
            stamp=r.t+lag*MINUTE
            quote=m[(stamp-base)//MINUTE,0]/10000.
            drift=(quote/close-1)*r.dual*10000
            state='near' if abs(drift)<=5+1e-9 else ('chase' if drift>0 else 'adverse')
            assert state==getattr(r,f'bucket{lag}')
            eq([quote*10000,drift],[getattr(r,f'open{lag}'),getattr(r,f'drift{lag}')])
            if r.complete:
                gross=(exit_px/quote-1)*10000
                paid=sum(cash for u,cash in mark.items() if stamp<u<=r.exit_ms)/quote*10000
                fee=7*(1+exit_px/quote)
                cost=15*(1+exit_px/quote)
                net=r.dual*(gross-paid)-fee
                eq([gross,paid,fee,cost,net],[getattr(r,f'{s}{lag}') for s in ('gross','fund','fee','cost','net')])
            if lag==3:
                continue
            mature=[a for a in prior if a.dual==r.dual and r.t-60*86400000<=a.t
                    and a.exit_ms<r.t and np.isfinite(getattr(a,f'net{lag}'))]
            group=[getattr(a,f'net{lag}') for a in mature if getattr(a,f'bucket{lag}')==state]
            value=(sum(group)+20*np.mean([getattr(a,f'net{lag}') for a in mature]))/(len(group)+20) if mature else np.nan
            eq([len(mature),len(group),value],[getattr(r,f'{n}{lag}') for n in ('history','group','expected')])
            assert getattr(r,f'learn{lag}')==(len(group)>=15 and value>0)
            assert getattr(r,f'cap{lag}')==(state!='chase')
        prior.append(r)


def audit_waves(b,m,valid,x,q,w):
    tape=m[OLD_N*5:]
    ids=np.flatnonzero(valid)
    _,first,side,closes,end=scan(tape,ids,0,15)
    use=(side==closes)&(side!=0)
    j=ids[use]
    t=b.t.values[j+OLD_N]
    for col,vals in [('j',j+OLD_N),('t',t),('side',side[use]),('confirm',t+STEP*end[use]),
                     ('touch',t+MINUTE*first[use]),('ready',np.isfinite(x.values[j+OLD_N]).all(1)),
                     ('second15',scan(tape,j,1,15)[0]),('second89',scan(tape,j,2,89)[0])]:
        eq(w[col],vals)
    by_id={j:key for key,ids in partition(w,30).items() for j in ids}
    for r in w.itertuples():
        assert r.wave_id==by_id[r.j]
        for d in (15,89):
            valid=r.t+d*1000 <= abs(r.wave_id)-10*MINUTE and r.side==getattr(r,f'second{d}')
            assert valid==getattr(r,f'valid{d}')
    rows={r.j:r for r in w.itertuples()}
    for r in q.itertuples():
        f=rows.get(r.j)
        assert r.wave_id==(f.wave_id if f else 0)
        for d in (15,89):
            assert getattr(r,f'y{d}')==(f.side if f and getattr(f,f'valid{d}') else 0)


def totals(ledger,members,k):
    summary=read(HERE/'results/summary.csv').query('venue == @k')
    coverage=read(HERE/'results/coverage.csv').query('venue == @k')
    base={}
    for r in summary.itertuples():
        lag=1 if r.delay==15 else 2
        universe=0
        selected=[]
        hits=set()
        for a in ledger.itertuples():
            side=a.dual if r.rule not in ('hour','short') else (a.hour if r.rule=='hour' else -1)
            if r.side and side!=r.side:
                continue
            universe+=1
            if r.rule in ('cap','learn') and not getattr(a,f'{r.rule}{lag}'):
                continue
            gross=side*getattr(a,f'gross{lag}')
            cash=gross-side*getattr(a,f'fund{lag}')
            later=side*(getattr(a,f'gross{lag+1}')-getattr(a,f'fund{lag+1}'))-getattr(a,f'fee{lag+1}')
            selected.append([gross>0,cash-getattr(a,f'fee{lag}'),cash-getattr(a,f'cost{lag}'),later])
            if getattr(a,f'y{r.delay}')==side:
                hits.add(a.wave_id)
        z=np.array(selected).reshape(-1,4)
        complete=int(np.isfinite(z[:,1]).sum())
        eq([universe,len(z),complete,len(z)-complete,int(sum(z[:,0])),len(hits)],
           [r.n,r.acted,r.valued,r.unknown,r.right,r.waves])
        means=np.nanmean(z,axis=0) if len(z) else np.full(4,np.nan)
        eq(means,[r.acc,r.net,r.stress,r.extra_wait])
        if not r.side:
            base[r.delay,r.rule]=hits
    for r in coverage.itertuples():
        mask=members.ready & members[f'valid{r.delay}']
        use=members[mask & (members.side.eq(r.side) if r.side else True)]
        allowed=set(use.wave_id)
        found=base[r.delay,r.rule]&allowed
        old=base[r.delay,'all']&allowed
        eq([len(allowed),len(found),len(allowed-found),len(old-found),len(found-old)],
           [r.eligible,r.caught,r.missed,r.lost_vs_original,r.gained_vs_original])


def run(out):
    pin('ACTIONS','RESULTS')
    q=read(HERE/'results/issues.csv.gz')
    w=read(HERE/'results/members.csv.gz')
    p=read(HERE/'forecasts/actions.csv')
    candidates=read(HERE/'forecasts/candidates.csv')
    records=[]
    for k in VENUES:
        raw_verification(k)
        b,m,v,errors=tape(k)
        x=inputs(b)
        ledger=q[q.venue==k].reset_index(drop=True)
        ag=p[p.venue==k].reset_index(drop=True)
        cross=read(HERE/'forecasts/crosscheck.csv').query('venue == @k').reset_index(drop=True)
        pd.testing.assert_frame_equal(cross,errors)
        pd.testing.assert_frame_equal(ag,ledger[ag.columns])
        replay_gate(k,b,x,candidates[candidates.venue==k],ag)
        outcomes(k,b,m,v,ledger)
        audit_waves(b,m,v,x,ledger,w[w.venue==k])
        totals(ledger,w[w.venue==k],k)
        records.append(dict(venue=k,prices=len(v)+12,priced=len(ledger),
                            candidate=sum(candidates.venue==k),members=sum(w.venue==k)))
        print(k,'raw data, tree, matured history, price and opportunity checks passed',flush=True)
    pd.DataFrame(records).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
