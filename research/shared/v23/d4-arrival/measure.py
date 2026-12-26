"""Paired, post-issue clocks only. Keep the original expiry separate from shifted expiry."""
from decimal import Decimal as D
import gzip
import json
from pathlib import Path
import sys
import pandas as pd
from freeze import ROOT, STAGE, H, CUTOFF, verify, read, save

BASES=['d1','d2','d3','up','down','trend','fade']
GROUPS=['all','clock','aligned','first','spaced','strong']
SCENARIOS=['quote','post','s15','s89','roll15','roll89']


def records(name):
    with gzip.open(STAGE/(name+'.jsonl.gz'),'rt') as f:
        return [json.loads(s) for s in f]


def boundary(due,x):
    assert x['previous_t']<due<=x['t']<=due+15000
    assert x['previous_trade_id']+1==x['trade_id']
    return x['t'],D(str(x['price']))


def ticks():
    results={}
    for line in (ROOT/'evidence/ticks.jsonl').read_text().splitlines():
        r=json.loads(line)
        t=r['due']
        assert t not in results and t+15000<=CUTOFF
        results[t]=None
        if 'error' not in r:
            a,b=r['trades'][2:4]
            assert a==r['anchor'] and a[0]+1==b[0] and a[1]<t<=b[1]
            if b[1]<=t+15000:
                results[t]=b[1],D(b[2])
    return results


def amounts(p,q,sign,fees):
    start,x=p
    end,y=q
    assert x>0 and y>0 and end>start
    gross=(y-x)*sign*10000/x
    cash=sum(v for t,v in fees.items() if start<t<=end)*sign*10000/x
    return dict(entry_ms=start,exit_ms=end,entry=x,exit=y,gross=gross,fund=cash,
                net=gross-cash-7*(1+y/x),stress=gross-cash-15*(1+y/x))


def detail():
    extra=ticks()
    rates=json.loads((ROOT/'evidence/funding.json').read_text())['events']
    fees={r['until']:D(r['rate'])*D(r['history'][0][4]) for r in rates}
    pages={r['key']:r for r in records('trade-pages')}
    answers={(r['sha256'],r['horizon']):r for r in records('answers')}
    assert len(answers)==399 and len(pages)==541
    free=0
    cases=[]
    for r in read(ROOT/'frozen.csv'):
        t=int(r['issued'])
        clock=int(t>=free)
        if clock:
            free=t+3615000
        head=pages['okx-'+r['bar']+'-0']
        assert head['sha256']==r['sha256']
        post=boundary(t,head['open'])
        # Charge exposure from issue itself when referring to the last published trade.
        quote=(t,D(r['quote']))
        for h in H:
            due=t+h*60000
            z=answers.get((r['sha256'],h))
            if not z:
                assert due>CUTOFF
                continue
            assert z['due']==due<=CUTOFF
            end=boundary(due,z['trade'])
            sign=int(r['d4_'+str(h)])
            ref=int(r['trend'])
            comp={k:int(r[k+'_'+str(h)]) for k in BASES[:3]}
            comp.update(up=1,down=-1,trend=ref,fade=-ref)
            old=int((end[1]-quote[1])*sign>0)
            pairs=[('quote',quote,end),('post',post,end)]
            for d in (15,89):
                start=extra[t+d*1000]
                pairs.append(('s'+str(d),start,end))
                if h==60:
                    shifted=due+d*1000
                    pairs.append(('roll'+str(d),start,extra[shifted] if shifted+15000<=CUTOFF else None))
            for label,p,q in pairs:
                good=bool(p and q)
                y=int(q[1]>p[1])-int(p[1]>q[1]) if good else 0
                right=int(sign==y)
                line=dict(slot=r['slot'],issued=t,bar=r['bar'],horizon=h,scenario=label,
                          side=sign,clock=clock,aligned=r['aligned'],first=r['first'],
                          spaced=r['spaced'],strong=r['strong_'+str(h)],verified=int(good),
                          flat=int(good and not y),actual=y if good else '',correct=right,
                          gained=int(good and right and not old),lost=int(good and old and not right))
                line.update({k:int(y!=0 and c==y) for k,c in comp.items()})
                cash={key:'' for key in 'entry_ms exit_ms entry exit gross fund net stress'.split()}
                if good:
                    cash.update(amounts(p,q,sign,fees))
                line.update(cash)
                cases.append(line)
    return cases


def ratio(a,b):
    return a/b if b else None


def summarize(frame):
    rows=[]
    for (h,clock),base in frame.groupby(['horizon','scenario']):
        for period in (['all','early','later'] if h==60 else ['all']):
            a=base if period=='all' else base[(base.slot<=72)==(period=='early')]
            for side in (0,1,-1):
                f=a if not side else a[a.side==side]
                for group in GROUPS:
                    z=f if group=='all' else f[f[group]==1]
                    got=int(z.verified.sum())
                    right=int(z.correct.sum())
                    rivals={k:int(z[k].sum()) for k in BASES}
                    record=dict(horizon=h,scenario=clock,period=period,side=side,group=group,
                                eligible=len(f),n=len(z),verified=got,missing=len(z)-got,flat=int(z.flat.sum()),
                                correct=right,rate=ratio(right,got),conservative=ratio(right,len(z)),
                                coverage=ratio(len(z),len(f)),missed_right=int(f.correct.sum())-right,
                                gained=int(z.gained.sum()),lost=int(z.lost.sum()),**rivals,
                                vs_best=ratio(right-max(rivals.values()),got))
                    for k in ('gross','fund','net','stress'):
                        record[k]=z[k].mean() if got else None
                    rows.append(record)
    return rows


def stability(frame):
    rows=[]
    for (h,slot),g in frame.groupby(['horizon','slot']):
        d=g.set_index('scenario')
        assert d.index.is_unique
        row=dict(horizon=h,slot=slot,side=g.side.iloc[0],first=g['first'].iloc[0])
        for c in SCENARIOS:
            row[c]=int(d.at[c,'correct']) if c in d.index and d.at[c,'verified'] else ''
        rows.append(row)
    return rows


if __name__=='__main__':
    verify('INPUTS.sha256','FROZEN.sha256','EVIDENCE.sha256')
    out=Path(sys.argv[1])
    rows=detail()
    out.mkdir(exist_ok=False)
    save(out/'ledger.csv',rows)
    table=pd.read_csv(out/'ledger.csv')
    save(out/'summary.csv',summarize(table))
    save(out/'stability.csv',stability(table))
    print('Ledger rows',len(rows))
