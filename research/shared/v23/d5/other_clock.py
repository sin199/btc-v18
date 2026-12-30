"""Retrospective D5 replay on 794 archived OKX signing times, never counted as new D5 calls."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
from pathlib import Path
import subprocess

from d5_model import HERE, HORIZONS, d1, pd, np
from fit import load, predict
from metrics import describe
from core import COLS

# Pinned public archive of an earlier, independent study. No writes on that branch.
REV = '6cf2670e9541b6c02206bb22f58bf51455dfecf6'
PREFIX = 'research/shared/v23/d4/window/issues'
OLD = HERE.parent/'d4/stage/supplement'


def require(value,why):
    if not value:
        raise ValueError(why)


def committed_bars(pubs):
    names = [f'{REV}:{PREFIX}/okx-{p["bar"]}.json' for p in pubs]
    stream = subprocess.run(['git','cat-file','--batch'],input=('\n'.join(names)+'\n').encode(),
                            stdout=subprocess.PIPE,check=True).stdout
    pos = 0
    for p in pubs:
        end = stream.index(b'\n',pos)
        fields = stream[pos:end].split()
        require(len(fields)==3 and fields[1]==b'blob','missing D4 archive commit')
        n = int(fields[2])
        raw = stream[end+1:end+n+1]
        require(hashlib.sha256(raw).hexdigest()==p['sha256'],'mismatched D4 issue')
        pos = end+n+2
        yield json.loads(raw)
    require(pos==len(stream),'extra D4 objects')


def matched(page,key,sha,tick,prev=False):
    p = page[key]
    require(p['key']==key and p['sha256']==sha,'unlinked ID page')
    actual = p['page']['ticks']
    require([tick['trade_id'],tick['t'],tick['price']] in actual,'missing exact trade')
    if prev:
        require([tick['previous_trade_id'],tick['previous_t'],tick['previous_price']] in actual,
                'missing exact predecessor')
    require(all(x[0]+1==y[0] and x[1]<=y[1] for x,y in zip(actual,actual[1:])), 'page order')


def expiry(tick,due,lower):
    require(tick['trade_id']==tick['previous_trade_id']+1>lower and
            tick['previous_t']<due<=tick['t']<=due+15000 and 0<tick['price'] and
            tick['t']<=tick['received']<=tick['cross_received'],'invalid archived trade')


def rebuild():
    for line in (OLD/'SHA256SUMS').read_text().splitlines():
        sha,name = line.split()
        require(d1.digest(OLD/name)==sha,'changed D4 archive '+name)
    require(json.loads((OLD/'audit.json').read_bytes())['head']==REV,'wrong D4 snapshot')
    pubs = list(csv.DictReader((OLD/'publication.csv').open()))
    require(len(pubs)==1035 and sum(p['status']=='missed' for p in pubs)==237,'D4 grid')
    pubs = [p for p in pubs if p['status']=='issued']
    with gzip.open(OLD/'answers.jsonl.gz','rb') as f:
        answers = {}
        for raw in f:
            a = json.loads(raw)
            k = a['sha256'],a['horizon']
            require(k not in answers,'repeated expiry')
            answers[k] = a, hashlib.sha256(raw).hexdigest()
    require(len(answers)==794*3,'expiry denominator')
    with gzip.open(OLD/'trade-pages.jsonl.gz','rb') as f:
        pages = {v['key']:v for v in map(json.loads,f)}
    require(len(pages)==3180,'trade page count')
    prior = pd.read_csv(HERE/'results/okx/recent.csv.gz',float_precision='round_trip').set_index(['t','h'])
    one, five = d1.load('okx'), load('okx')
    differences=Counter()
    rows=[]
    for i,(pub,r) in enumerate(zip(pubs,committed_bars(pubs),strict=True)):
        t,issued,q = r['bar'],r['issued'],r['quote']
        require(t==int(pub['bar']) and t<=issued==int(pub['issued'])<t+90000 and
                t<=q['t']<=q['received']<=issued<=q['t']+5000 and r['price']==q['price']>0
                and r['columns'][:6]==COLS and r['symbol']=='BTC-USDT-SWAP','issue coordinates')
        b = pd.DataFrame([row[:6] for row in r['bars']],columns=COLS)
        require(len(b)==289 and b.t.iat[-1]==t,'closing bar')
        a = d1.predict(one,b)
        require(a['directions']==r['d1']['directions'] and a['agreement']==r['d1']['agreement'],
                'D1 decision differs')
        np.testing.assert_allclose(a['scores'],r['d1']['scores'],rtol=0,atol=1e-11)
        if i%200==0:
            print('validated D4 time',i+1,flush=True)
        prefix = 'okx-'+str(t)+'-'
        matched(pages,prefix+'0',pub['sha256'],q)
        post=pages[prefix+'0']['open']
        expiry(post,issued,q['trade_id']-1)
        trend = int(np.sign(b.close.iat[-1]-b.close.iat[-13]))
        certified = all(pub[key]=='1' for key in ('before_git','before_readback','before_http'))
        horizons = [h for h in HORIZONS if (pub['sha256'],h) in answers]
        require(horizons in ([],list(HORIZONS)),'incomplete historical triplet')
        if not horizons:
            differences['pending']+=len(HORIZONS)
            continue
        # Run on the exact original OHLCV inputs, keeping this result retrospective.
        candidate = predict(five,b)
        for j,h in enumerate(HORIZONS):
            key = pub['sha256'],h
            record,sha = answers.pop(key)
            due = issued+h*60000
            require(record['due']==due,'expiry clock')
            trade = record['trade']
            expiry(trade,due,q['trade_id'])
            matched(pages,prefix+str(h),sha,trade,True)
            before = prior.loc[t,h]
            old,new = a['directions'][j], candidate['directions'][j]
            strong = candidate['strong'][j]
            require(int(before.trend)==trend,'close trend changed')
            differences['close_d1']+=int(old!=before.d1)
            differences['close_d5']+=int(new!=before.d5)
            differences['close_strong']+=int(strong!=before.strong)
            rows.append(dict(t=t,h=h,early=certified,d1=old,d5=new,d4=r['d4']['directions'][j],
                        trend=trend,strong=strong,agree=strong and old==new,close=int(before.actual),
                        signed=int(np.sign(trade['price']-q['price'])),
                        post=int(np.sign(trade['price']-post['price']))))
    require(not answers and len(rows)==794*3 and differences['pending']==12,'unexpected missing data')
    require(not any(differences[key] for key in ('close_d1','close_d5','close_strong')),
            'historical input changed a previously reported direction or strength')
    print('Differences and pending',dict(differences))
    return pd.DataFrame(rows)


def score(out):
    frame = rebuild()
    output = []
    for h in HORIZONS:
        g = frame[frame.h==h].reset_index(drop=True).copy()
        for name in ('close','signed','post'):
            g['actual'] = g[name]
            for part,mask in (('all',np.ones(len(g),bool)),('previous_time_evidence',g.early),
                              ('agreement_strong',g.agree),('disagree',g.d1!=g.d5)):
                values = describe(g,mask)
                output.append(dict(h=h,price_basis=name,group=part,
                                   d4=(g.loc[mask,'d4']==g.loc[mask,'actual']).sum(),
                                   changed_from_close=(g.loc[mask,'actual']!=g.loc[mask,'close']).sum(),
                                   **values))
    data = pd.DataFrame(output)
    print(data[data.group=='all'][['h','price_basis','n','d1','d5','d4','fade','fixed','broken','changed_from_close']].to_string(index=False))
    data.to_csv(out,index=False,mode='x',float_format='%.9f')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out',type=Path)
    score(p.parse_args().out)
