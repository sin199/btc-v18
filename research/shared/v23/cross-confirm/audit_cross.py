"""Verify audit-time peer inference, causal gating and precision computations."""
from bisect import bisect_right
from collections import defaultdict
import json

from freeze_cross import (HERE,LABELS,KEY,DAY,HOUR,STEP,D,PEER,
                          Path,sys,np,pd,pin,read,all_inputs,market,markets,inputs,clocks,weights,PRICE)
from audit_timing import tree_prob

Z=1.6448536269514722


def eq(a,b):
    np.testing.assert_allclose(a,b,atol=1e-9,rtol=0,equal_nan=True)


def replay_peer(raw):
    for (k,y,sample),f in raw.groupby(['venue','year','sample'],sort=False):
        peer=PEER[k]
        if sample=='archive7':
            b,_=markets(peer)
            x=inputs(b)
        else:
            b,_,_,x=market(peer,int(y))
        a=clocks(b,x)
        at=dict(zip(b.t,b.index))
        for lag in (0,1):
            timestamp=f.t-lag*STEP
            idx=np.array([at.get(t,-1) for t in timestamp])
            good=idx>=275*D
            eq(np.where(good,idx,-1),f[f'peer_j{lag}'])
            eq(np.where(good,timestamp,0),f[f'peer_t{lag}'])
            use=np.flatnonzero(good)
            ready=np.isfinite(a.values[idx[use]]).all(1)
            ids=use[ready]
            block=275+30*((idx[ids]//D-275)//30)
            if y==2026:
                block=np.minimum(block,335)
            expected=np.zeros(len(f),int)
            term=np.zeros(len(f),int)
            for d in np.unique(block):
                i=ids[block==d]
                j=idx[i]
                w=weights(peer,int(y),int(d))
                z=np.clip((x[PRICE].values[j]-w['mean'])/w['scale'],-5,5)
                score=z@np.asarray(w['coef']).T+w['bias']
                expected[i]=np.sign(score[:,0]-score[:,1])
                learned=json.loads((LABELS/'predictions/models'/f'{peer}-{y}-{d}-expiry.json').read_text())
                raw_scores=[tree_prob(learned['heads'][str(s)],a.values[j]) for s in (1,-1)]
                term[i]=np.sign(raw_scores[0]-raw_scores[1])
            eq(expected,f[f'peer_dual{lag}'])
            eq(term,f[f'peer_expiry{lag}'])
        print(k,y,sample,'peer clock and exported scores verified',flush=True)


def verification(raw,a,f,profiles):
    facts={tuple(getattr(row,key) for key in KEY):row for row in raw.itertuples()}
    truth={tuple(getattr(row,key) for key in KEY):row.truth for row in f.itertuples()}
    by_side=defaultdict(list)
    seen=defaultdict(list)
    for row in raw.itertuples():
        key=row.venue,row.year,row.sample
        seen[key].append((row.t,row.dual))
        local=int(np.sign(row.expiry))==row.dual
        assert row.local==local
        for lag,flag in [(0,'consensus'),(1,'stale')]:
            choices=(row.peer_dual0,row.peer_expiry0) if lag==0 else (row.peer_dual1,row.peer_expiry1)
            assert getattr(row,flag)==(local and choices[0]==choices[1]==row.dual)
            if getattr(row,flag):
                by_side[row.venue,row.dual,flag].append((row.t,truth[(row.venue,row.year,row.j,row.t)]==row.dual))
    for row in raw.itertuples():
        lst=seen[PEER[row.venue],row.year,row.sample]
        j=bisect_right(lst,(row.t,1))-1
        # Five-minute bars, a maximum age of ten minutes.
        take=j>=0 and row.t-lst[j][0]<=2*STEP
        if take:
            assert (row.alert_t,row.alert_side)==lst[j]
            assert row.peer_alert==(lst[j][1]==row.dual)
        else:
            assert np.isnan(row.alert_t) and not row.peer_alert
    limited={}
    for p in profiles.itertuples():
        history=[(t,r) for t,r in by_side[p.venue,p.side,p.condition]
                 if p.block-180*DAY<=t and t+HOUR<p.block]
        n=len(history)
        wins=sum(e[1] for e in history)
        weeks=len({(t-p.block)//(7*DAY) for t,_ in history})
        low=(wins+Z*Z/2-Z*np.sqrt(wins*(n-wins)/n+Z*Z/4))/(n+Z*Z) if n else np.nan
        flag=n>=30 and weeks>=10 and wins/n>=.7 and low>.55
        eq([n,wins,weeks,low],[p.n,p.right,p.weeks,p.wilson])
        assert flag==p.enabled
        limited[p.venue,p.side,p.condition,p.block]=flag
    for r in a.itertuples():
        row=facts[r.venue,r.year,r.j,r.t]
        for signal,target in [('consensus','strict'),('stale','stale_strict')]:
            assert getattr(r,signal)==getattr(row,signal)
            assert getattr(r,target)==(getattr(row,signal)&limited[r.venue,r.dual,signal,r.block])


def evidence_counts(q,summary,paired,coverage,market):
    for r in summary.itertuples():
        f=q[q.dual==r.side] if r.side else q
        picked=list(a for a in f.itertuples() if r.rule=='all' or getattr(a,r.rule))
        net,stress,win,wave=[],[],[],set()
        for a in picked:
            d=r.delay
            raw=a.dual*getattr(a,f'gross{d}')
            after=raw-a.dual*getattr(a,f'fund{d}')
            net.append(after-getattr(a,f'fee{d}'))
            stress.append(after-getattr(a,f'stress{d}'))
            win.append(raw>0)
            if getattr(a,f'y{d}')==a.dual:
                wave.add(a.wave_id)
        eq([len(f),len(picked),sum(win),len(wave)],[r.available,r.sent,r.right,r.waves])
        eq([np.mean(z) if z else np.nan for z in (win,net,stress)],[r.accuracy,r.net,r.stress])
    start,stop=q.week.min(),q.week.max()
    for r in paired.itertuples():
        f=q[q.dual==r.side] if r.side else q
        cells=defaultdict(list)
        for a in f.itertuples():
            kept=r.rule=='all' or getattr(a,r.rule)
            cells[a.week,a.dual].append((kept,a.gross89*a.dual>0))
        w=np.zeros((stop-start+1,3))
        for (week,_),vals in cells.items():
            sent,hit=np.asarray(vals,int).T
            w[week-start]+=[sum(sent),sent@hit,sum(sent)*hit.mean()]
        n,ok,exp=w.sum(0)
        eq([n,ok,exp],[r.sent,r.right,r.matched_right])
        if not n:
            assert np.isnan(r.correct)
            continue
        rng=np.random.default_rng(2319)
        samples=np.zeros((10000,len(w)),int)
        for col in rng.integers(len(w),size=samples.shape).T:
            samples[np.arange(len(col)),col]+=1
        denom,a,b=(samples@w).T
        v=denom>0
        eq(np.percentile(np.c_[a[v],(a-b)[v]]/denom[v,None],[2.5,97.5],axis=0),
           [[r.lo,r.delta_lo],[r.hi,r.delta_hi]])
        eq([ok/n,(ok-exp)/n],[r.correct,r.delta])

    unique=defaultdict(set)
    for row in q.itertuples():
        for d in (15,89):
            if row.dual!=getattr(row,f'y{d}'):
                continue
            for rule in ('all','local','peer_vote','peer_alert','consensus','strict','stale','stale_strict'):
                if rule=='all' or getattr(row,rule):
                    unique[d,rule].add(row.wave_id)
    for r in coverage.itertuples():
        take=market[f'valid{r.delay}']&(market.side.eq(r.side) if r.side else True)
        eligible=set(market.wave_id[take])
        caught=unique[r.delay,r.rule]&eligible
        base=unique[r.delay,'all']&eligible
        eq([len(eligible),len(caught),len(eligible-caught),len(base),len(base-caught)],
           [r.eligible,r.caught,r.missed,r.baseline,r.lost])


def run(out):
    pin('ACTIONS','RESULTS')
    raw=read(HERE/'predictions/evidence.csv.gz')
    q=read(HERE/'results/ledger.csv.gz')
    a=read(HERE/'predictions/actions.csv.gz')
    f=all_inputs()
    eq(q[['j','t','gross15','gross89','fund15','fund89','y15','y89']],
       q[KEY].merge(f,on=KEY,validate='1:1')[['j','t','gross15','gross89','fund15','fund89','y15','y89']])
    pd.testing.assert_frame_equal(a,q[a.columns])
    replay_peer(raw)
    profiles=read(HERE/'predictions/calibration.csv')
    verification(raw,a,f,profiles)
    summary=read(HERE/'results/summary.csv')
    paired=read(HERE/'results/paired.csv')
    cover=read(HERE/'results/coverage.csv')
    root=HERE.parent
    ref=read(root/'wave/results/members.csv.gz').rename(columns={'wave':'wave_id'}).query('ready')
    late=pd.concat([read(root/'receipt-extension/results/members.csv.gz').query('ready'),
                    read(root/'delay-attribution/results/new_members.csv.gz')])
    records=[]
    for (k,sample),t in q.groupby(['venue','sample']):
        def select(f):
            return f[(f.venue==k)&(f['sample']==sample)]
        w=late if sample=='archive7' else ref[ref.year.lt(2026) if sample=='main' else ref.year.eq(2026)]
        w=w[(w.venue==k)&w.t.ge(t.block.min())]
        evidence_counts(t,select(summary),select(paired),select(cover),w)
        records.append(dict(venue=k,sample=sample,tested=len(t),qualified=sum(t.strict),
                            stale_qualified=sum(t.stale_strict)))
    pd.DataFrame(records).to_csv(out,index=False)
    print('Peer input, chronology, direction, fees and block intervals verified.',flush=True)


if __name__=='__main__':
    run(Path(sys.argv[1]))
