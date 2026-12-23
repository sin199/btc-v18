"""Independent source, replay, accounting and matched comparison checks."""
from collections import Counter, defaultdict
import gzip
from hashlib import sha256
import json
from attribution import (KEY, EXT, HERE, Path, sys, VENUES, FIRST, MINUTE, H, D,
                         np, pd, pin, read, markets, groups)
from frozen_day import BEGIN, END, STEP, SLOT, inputs, prior
from clocks_wave import clocks, tree, weights, PRICE
from audit_timing import eq, scan, tree_prob
from audit_wave import partition


def raw_check(k):
    files=read(HERE/'data/sources.csv').query('venue == @k')
    for kind, group in files.groupby('kind'):
        rows=[]
        for item in group.itertuples():
            body=gzip.decompress((HERE/'data/raw'/item.file).read_bytes())
            assert sha256(body).hexdigest()==item.sha256
            p=json.loads(body)
            seq=p if k=='bn' else p['data']
            if kind=='funding':
                for r in seq:
                    t=int(r['fundingTime'])
                    stamp=round(t/SLOT)*SLOT
                    if BEGIN<=stamp<=END:
                        rows.append([stamp,t,float(r['fundingRate' if k=='bn' else 'realizedRate']),
                                     float(r['markPrice']) if k=='bn' else np.nan])
            else:
                lag=int(kind[0])
                for r in seq:
                    t=int(r[0])
                    if not BEGIN<=t<END:
                        continue
                    assert ((int(r[6])==t+lag*MINUTE-1) if k=='bn' else (r[8]=='1'))
                    rows.append([t,*(float(z) for z in r[1:5]),float(r[5 if k=='bn' else 6])])
        target=read(HERE/('data/funding.csv' if kind=='funding' else f'data/{k}-{kind}.csv.gz'))
        if kind=='funding':
            target=target.query('venue == @k').drop(columns='venue')
        eq(np.asarray(sorted(rows)),target.values)


def timeline(k,f,member,candidate,action):
    b,m=markets(k)
    x=inputs(b)
    a=clocks(b,x)
    model=tree(k,2026)
    ids=np.arange(FIRST,len(b)-H)
    live=ids[np.isfinite(a.values[ids]).all(1)]
    up,dn=[tree_prob(model['heads'][str(side)],a.values[live])/z
           for side,z in zip((1,-1),model['cuts'],strict=True)]
    on=((up>=1)&(up>dn))|((dn>=1)&(dn>up))
    eq(candidate.j,live[on])
    eq(candidate.a1,np.sign(up[on]-dn[on]))
    fit=weights(k,2026,335)
    scores=np.clip((x[PRICE].values[candidate.j]-fit['mean'])/fit['scale'],-5,5)@np.array(fit['coef']).T+fit['bias']
    v=np.sign(scores[:,0]-scores[:,1])
    eq(candidate.dual,np.where(v,v,candidate.a1))
    eq(candidate.t,b.t.values[candidate.j])
    recent=read(EXT/'results/issues.csv.gz').query('venue == @k')
    last=int(recent.j.max())
    day=Counter(v//D for v in recent.j)
    accepted=[]
    for row in candidate.itertuples():
        clock=row.j//D
        if row.j-last<6:
            result='cooldown'
        elif day[clock]>=3:
            result='daily'
        else:
            result='sent'
            accepted.append(row.j)
            day[clock]+=1
            last=row.j
        assert result==row.state
    eq(action.j,accepted)
    pd.testing.assert_frame_equal(action.reset_index(drop=True),f[action.columns].reset_index(drop=True))
    old=prior.prior_ledger(k,2026,read(HERE.parent/'labels-test/results/issues.csv.gz'))
    past=list(pd.concat([old,recent],ignore_index=True).itertuples())
    store=read(HERE/'data/funding.csv').query('venue == @k')
    closes=b.set_index('t').close
    cash={r.stamp:r.rate*(r.mark if np.isfinite(r.mark) else closes[r.stamp]) for r in store.itertuples()}
    base=int(b.t.iloc[0])-STEP
    for row in f.itertuples():
        p0=closes[row.t]
        exit_px=closes[row.exit_ms]
        for lag in (1,2,3):
            et=row.t+lag*MINUTE
            q=m[(et-base)//MINUTE,0]/10000.
            drift=row.dual*(q/p0-1)*10000
            group='near' if abs(drift)<=5+1e-9 else ('adverse' if drift<0 else 'chase')
            fee=7*(1+exit_px/q)
            bp=(exit_px/q-1)*10000
            funded=sum(amount for stamp,amount in cash.items() if et<stamp<=row.exit_ms)*10000/q
            result=row.dual*(bp-funded)-fee
            assert group==getattr(row,f'bucket{lag}')
            eq([drift,bp,funded,fee,result,15*(1+exit_px/q)],
               [getattr(row,f'{key}{lag}') for key in ('drift','gross','fund','fee','net','cost')])
            if lag==3:
                continue
            avail=[p for p in past if row.t-60*86400000<=p.t and p.exit_ms<row.t and p.dual==row.dual]
            selected=[getattr(p,f'net{lag}') for p in avail if getattr(p,f'bucket{lag}')==group]
            mean=(sum(selected)+20*np.mean([getattr(p,f'net{lag}') for p in avail]))/(20+len(selected)) if avail else np.nan
            eq([len(avail),len(selected),mean],
               [getattr(row,f'{x}{lag}') for x in ('history','group','expected')])
            assert getattr(row,f'learn{lag}')==(len(selected)>=15 and mean>0)
            assert getattr(row,f'cap{lag}')==(group!='chase')
        past.append(row)
    tape=m[FIRST*5:]
    j=np.arange(len(b)-FIRST-H)
    _,first,touch,close,_=scan(tape,j,0,15)
    use=(touch==close)&(touch!=0)
    ix=j[use]
    t=b.t.values[ix+FIRST]
    eq([ix+FIRST,t,t+first[use]*MINUTE,touch[use]],member[['j','t','touch','side']].values.T)
    by_id={j:key for key,ids in partition(member,30).items() for j in ids}
    eq(member.wave_id,member.j.map(by_id))
    for d,offset in [(15,1),(89,2)]:
        a2=scan(tape,ix,offset,d)[0]
        early=member.t.values+d*1000<=abs(member.wave_id.values)-600000
        point=(a2==member.side.values)&early
        eq(member[f'valid{d}'],point)
        by_side=dict(zip(member.j,np.where(point,member.side,0)))
        eq(f[f'y{d}'],f.j.map(by_side).fillna(0))


def check_rows(f,rows,policies,paired):
    for r in rows.itertuples():
        sub=f if not r.side else f[f.dual==r.side]
        a,b = [sub[sub[f'{r.gate}{lag}']].set_index('t') for lag in (1,2)]
        first,last=set(a.index),set(b.index)
        both=first&last
        only_a=first-last
        only_b=last-first
        sums=[a.net1.sum(),a.net2.sum(),b.net1.sum(),b.net2.sum()]
        eq(np.array(sums)/len(sub),[r.early_early,r.early_late,r.late_early,r.late_late])
        eq([len(a),len(b),len(both),len(only_a),len(only_b)],[r.kept15,r.kept89,r.both,r.only15,r.only89])
        cells=[(a.loc[t].net2-a.loc[t].net1) for t in both]
        changed=[b.loc[t].net2 for t in only_b]
        removed=[-a.loc[t].net1 for t in only_a]
        eq(np.array([sum(cells),sum(changed),sum(removed)])/len(sub),[r.common_prices,r.added,r.removed])
        eq((sums[3]-sums[0])/len(sub),r.delta)
        eq([(sums[1]-sums[0])/len(sub),(sums[3]-sums[1])/len(sub)],[r.prices,r.membership])
    for r in policies.itertuples():
        sub=f if not r.side else f[f.dual==r.side]
        returns,stresses,late,hits=[],[],[],[]
        wave=set()
        for a in sub.itertuples():
            early=getattr(a,f'{r.gate}1')
            delayed=getattr(a,f'{r.gate}2')
            enabled={'carry':early,'refresh':delayed,'both':early and delayed,'all':True,'short':True}[r.rule]
            if not enabled:
                continue
            s=-1 if r.rule=='short' else a.dual
            raw=s*(a.gross2-a.fund2)
            returns.append(raw-a.fee2)
            stresses.append(raw-a.cost2)
            late.append(s*(a.gross3-a.fund3)-a.fee3)
            hits.append(s*a.gross2>0)
            if s==a.y89:
                wave.add(a.wave_id)
        eq([len(sub),len(returns),sum(hits),sum(returns)/len(sub),len(wave)],
           [r.n,r.kept,r.right,r.per_alert,r.waves])
        eq([np.mean(x) if x else np.nan for x in (returns,stresses,late,hits)],
           [r.net,r.stress,r.later,r.correct])
    for r in paired.itertuples():
        counter=defaultdict(lambda:np.zeros((44,2)))
        bins=defaultdict(list)
        kept=0
        realized=0.
        for a in f.itertuples():
            refresh=getattr(a,f'{r.gate}2')
            both=refresh and getattr(a,f'{r.gate}1')
            counter[a.year][a.week-8]+=[1, (int(both)-int(refresh))*a.net2]
            if refresh:
                bins[a.year,a.week,a.dual].append((both,a.net2))
            if both:
                kept+=1
                realized+=a.net2
        rng=np.random.default_rng(2315)
        draws=np.zeros((10000,2))
        for year in sorted(counter):
            freq=np.zeros((10000,44),int)
            for col in rng.integers(44,size=freq.shape).T:
                freq[np.arange(len(col)),col]+=1
            draws+=freq@counter[year]
        interval=np.percentile(draws[:,1]/draws[:,0],[2.5,97.5])
        eq(interval,[r.low,r.high])
        expected=sum(sum(x[0] for x in cell)*np.mean([x[1] for x in cell]) for cell in bins.values())
        eq([kept,realized/kept,expected/kept,(realized-expected)/kept],
           [r.both,r.net_both,r.random_net,r.difference_vs_matched])


def run(out):
    pin('ACTIONS','RESULTS')
    tables={n:read(HERE/'results'/file) for n,file in [('new','new_alerts.csv.gz'),('members','new_members.csv.gz'),
              ('rows','attribution.csv'),('paired','paired.csv'),('policy','policies.csv')]}
    c=read(HERE/'forecasts/candidates.csv')
    a=read(HERE/'forecasts/actions.csv')
    checks=[]
    for k in VENUES:
        def select(t):
            return t[t.venue==k]
        raw_check(k)
        f=select(tables['new'])
        w=select(tables['members'])
        timeline(k,f,w,select(c),select(a))
        for period,g in groups(tables['new']).items():
            args=[select(tables[name]).query('sample == @period') for name in ('rows','policy','paired')]
            check_rows(select(g),*args)
        checks.append(dict(venue=k,new_alerts=len(f),waves=len(set(w.wave_id)),
                           checked_history=len(select(groups(tables['new'])['history']))))
        print(k,'raw data, forecast, prior labels, costs and decomposition independently checked',flush=True)
    pd.DataFrame(checks).to_csv(out,index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
