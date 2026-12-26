"""Independently price from raw IDs and released comparison rows. No measure or freeze import."""
from replay import ROOT,STAGE,signed_issues
from bisect import bisect_left
import csv
import gzip
import json
from math import fsum
from pathlib import Path
import sys
from urllib.parse import urlparse,parse_qs

CUT=1798245122513
RIVALS=('d1','d2','d3','up','down','trend','fade')
METHODS=('all','clock','aligned','first','spaced','strong')
CASH=('gross','fund','net','stress')


def table(f):
    with (ROOT/f).open() as reader:
        return list(csv.DictReader(reader))


def decode(uri,requested):
    u=urlparse(uri)
    assert u.scheme=='https' and u.netloc=='www.okx.com' and u.path=='/api/v5/'+requested
    params=parse_qs(u.query,strict_parsing=True)
    assert all(len(a)==1 for a in params.values()) and params.pop('instId')==['BTC-USDT-SWAP']
    return {k:v[0] for k,v in params.items()}


def price_book():
    rates=json.loads((ROOT/'evidence/funding.json').read_text())
    assert decode(rates['url'],'public/funding-rate-history')=={'after':str(CUT),'limit':'4'}
    amounts={}
    for ev in rates['events']:
        t=ev['until']
        charge,=[i for i in rates['history'] if int(i['fundingTime'])==t]
        assert charge['instId']=='BTC-USDT-SWAP' and ev['rate']==charge['realizedRate']
        assert decode(ev['url'],'market/history-mark-price-candles')=={'bar':'1m','limit':'2','after':str(t)}
        mark,=[c for c in ev['history'] if int(c[0])+60000==t and c[-1]=='1']
        assert 0<float(mark[3])<=float(mark[4])<=float(mark[2])
        amounts[t]=float(mark[4])*float(charge['realizedRate'])
    assert sorted(amounts)==[1798214400000,1798243200000]
    book={}
    for ln in (ROOT/'evidence/ticks.jsonl').read_text().splitlines():
        d=json.loads(ln)
        t=d['due']
        assert t not in book and t+15000<=CUT
        if 'error' in d:
            book[t]=None
            continue
        a=d['trades']
        ids,stamps,px=zip(*a)
        assert list(ids)==list(range(ids[0],ids[0]+6)) and list(stamps)==sorted(stamps)
        assert all(float(p)>0 for p in px)
        i=bisect_left(stamps,t)
        assert 0<i<len(a) and d['anchor']==a[i-1]
        assert decode(d['by_time'],'market/history-trades')=={'type':'2','after':str(t),'limit':'1'}
        assert decode(d['by_id'],'market/history-trades')=={'type':'1','after':str(ids[-1]+1),'limit':'6'}
        book[t]=(stamps[i],float(px[i])) if stamps[i]-t<=15000 else None
    return amounts,book


def decisions():
    rows={int(r['slot']):r for r in table('frozen.csv')}
    signed={}
    used,spaced=[],[]
    for slot,digest,issue in signed_issues():
        signed[slot]=issue
        k=rows[slot]
        sides=issue['d4']['directions']
        aligned=len(set(sides))==1
        prev=signed.get(slot-1)
        first=bool(prev and aligned and sides!=prev['d4']['directions'])
        t=issue['issued']
        if first and (not spaced or t-spaced[-1]>=3615000):
            spaced.append(t)
        if not used or t-used[-1]>=3615000:
            used.append(t)
        for label,value in [('aligned',aligned),('first',first),('spaced',t in spaced)]:
            assert int(k[label])==value
        assert int(k['issued'])==t and k['sha256']==digest
        issue['selectors']=dict(all=True,aligned=aligned,first=first,spaced=t in spaced,clock=t in used)
    assert set(signed)==set(rows)
    return signed


def check_ledger():
    f=decisions()
    fees,book=price_book()
    with gzip.open(STAGE/'trade-pages.jsonl.gz','rt') as stream:
        pages={d['key']:d for d in map(json.loads,stream)}
    rows=table('results/ledger.csv')
    ledger={(int(r['slot']),int(r['horizon']),r['scenario']):r for r in rows}
    assert len(ledger)==len(rows)
    seen,requests=set(),set()
    maxerr=0.
    with gzip.open(STAGE/'comparison.csv.gz','rt') as stream:
        for raw in csv.DictReader(stream):
            slot=int(raw['slot'])
            if slot>145 or raw['state']!='verified':
                continue
            r=f[slot]
            h=int(raw['horizon'])
            j=(30,45,60).index(h)
            t=r['issued']
            due=t+h*60000
            assert t==int(raw['issued']) and due==int(raw['due'])<=CUT
            assert all(int(raw[k])==r[k]['directions'][j] for k in ('d1','d2','d3','d4'))
            sign=int(raw['d4'])
            origin=pages[f"okx-{r['bar']}-0"]
            assert [r['quote']['trade_id'],r['quote']['t'],r['price']] in origin['page']['ticks']
            end_page=pages[f"okx-{r['bar']}-{h}"]['page']['ticks']
            neighbours=[(a,b) for a,b in zip(end_page,end_page[1:]) if a[1]<due<=b[1] and a[0]+1==b[0]]
            (pre,hit),=neighbours
            assert hit==[int(raw['end_id']),int(raw['end_t']),float(raw['end_price'])] and hit[1]<=due+15000
            post=origin['open']
            assert post['previous_t']<t<=post['t']<=t+15000 and post['previous_trade_id']+1==post['trade_id']
            selection=dict(r['selectors'],strong=r['d4']['strong'][j])
            for name in (['quote','post','s15','s89']+(['roll15','roll89'] if h==60 else [])):
                key=(slot,h,name)
                seen.add(key)
                g=ledger[key]
                assert int(g['issued'])==t and int(g['bar'])==r['bar'] and int(g['side'])==sign
                assert all(int(g[k])==v for k,v in selection.items() if k!='all')
                end=tuple(hit[1:])
                if name=='quote':
                    p=(t,r['price'])
                elif name=='post':
                    p=(post['t'],post['price'])
                else:
                    d=int(name[-2:])*1000
                    requests.add(t+d)
                    p=book[t+d]
                    if name.startswith('roll'):
                        if due+d+15000<=CUT:
                            requests.add(due+d)
                        end=book.get(due+d)
                assert int(g['verified'])==bool(p and end)
                if not p or not end:
                    assert g['correct']=='0' and not g['gross']
                    continue
                a,x=p
                b,y=end
                assert (int(g['entry_ms']),int(g['exit_ms']),float(g['entry']),float(g['exit']))==(a,b,x,y)
                truth=(y>x)-(y<x)
                ok=sign==truth
                original=int(raw['hit_d4'])
                assert original==((hit[2]-r['price'])*sign>0)
                assert int(g['correct'])==ok and int(g['actual'])==truth and int(g['flat'])==(truth==0)
                assert int(g['gained'])==max(ok-original,0) and int(g['lost'])==max(original-ok,0)
                for k in RIVALS:
                    assert int(g[k])==(int(raw[k])*(y-x)>0)
                gross=sign*(y/x-1)*10000
                funding=sign*sum(v for s,v in fees.items() if a<s<=b)/x*1e4
                exp=[gross,funding]+[gross-funding-cost*(x+y)/x for cost in (7,15)]
                maxerr=max(maxerr,max(abs(float(g[k])-v) for k,v in zip(CASH,exp)))
    assert seen==set(ledger) and requests==set(book) and maxerr<1e-8
    paired=table('results/stability.csv')
    assert len(paired)==399 and {(int(z['slot']),int(z['horizon'])) for z in paired}=={key[:2] for key in ledger}
    for z in paired:
        for method in ['quote','post','s15','s89','roll15','roll89']:
            g=ledger.get((int(z['slot']),int(z['horizon']),method))
            assert z[method]==(g['correct'] if g and int(g['verified']) else '')
    return rows,dict(boundaries=len(book),missing=sum(v is None for v in book.values()),cash_error_bp=maxerr,
                     forecasts=len(f),pairs=len(paired),rows=len(rows))


def check_summary(rows):
    reports=table('results/summary.csv')
    unique=set()
    for record in reports:
        h=int(record['horizon'])
        s=int(record['side'])
        period=record['period']
        group=record['group']
        unique.add((h,s,period,group,record['scenario']))
        assert s in (1,0,-1) and group in METHODS and period in ('all','early','later')
        pool=[g for g in rows if int(g['horizon'])==h and g['scenario']==record['scenario']
              and (s==0 or s==int(g['side'])) and (period=='all' or (int(g['slot'])<73)==(period=='early'))]
        sub=[g for g in pool if group=='all' or int(g[group])]
        valid=[g for g in sub if int(g['verified'])]
        def count(k):
            return sum(int(g[k]) for g in valid)
        n,v,total=len(sub),len(valid),len(pool)
        hits=count('correct')
        checks=dict(n=n,eligible=total,verified=v,missing=n-v,missed_right=sum(int(g['correct']) for g in pool)-hits)
        checks.update({k:count(k) for k in ('flat','correct','gained','lost',*RIVALS)})
        assert all(int(record[k])==value for k,value in checks.items())
        def rate(k,numer,denom):
            if denom:
                assert abs(float(record[k])-numer/denom)<1e-9
            else:
                assert record[k]==''
        rate('rate',hits,v)
        rate('conservative',hits,n)
        rate('coverage',n,total)
        rate('vs_best',hits-max(count(k) for k in RIVALS),v)
        for k in CASH:
            rate(k,fsum(float(g[k]) for g in valid),v)
    assert len(unique)==len(reports)==468
    return len(reports)


if __name__=='__main__':
    data,report=check_ledger()
    report['summaries']=check_summary(data)
    print(report)
    with Path(sys.argv[1]).open('x') as out:
        print(json.dumps(report,sort_keys=True),file=out)
