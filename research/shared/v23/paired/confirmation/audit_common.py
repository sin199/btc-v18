"""Verify 48 positions from raw prices, decisions, clocks and the first-version CSV."""
import argparse
import csv
import json
from pathlib import Path
import sys
from decimal import Decimal

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/'d3'))
from recheck import decision, totals
from audit import source_file, first, check, digest

SLOTS = range(1798161000000,1798175100000+1,300000)
H = (30,45,60)
MODELS = ('d1','d2','d3')


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def audit(folder,publication,report):
    lock = digest(HERE/'LOCK.sha256')
    params = json.loads((HERE.parent/'d3/projection.json').read_text())
    summary = json.loads((report/'summary.json').read_text())
    rows = read(report/'paired.csv')
    table = {(int(r['bar']),int(r['horizon'])):r for r in rows}
    check(len(rows)==len(table)==144,'row count')
    versions = read(publication)
    pins = {int(r['bar']):r for r in versions}
    check(len(versions)==len(pins) and set(pins)<=set(SLOTS),'publication rows')
    last = 0
    until = {h:0 for h in H}
    issues,answers = set(),set()
    groups = {h:[] for h in H}
    early = 0
    for i,bar in enumerate(SLOTS):
        path = folder/'issues'/f'okx-{bar}.json'
        pin = pins.get(bar)
        if not path.exists():
            check(not pin or pin['status']=='missed','missing committed call')
            check(all(table[bar,h]['state'] in ('upcoming','missed') and not table[bar,h]['issued']
                      for h in H),'unissued time misclassified')
            continue
        r = source_file(path,lock,slots=SLOTS,version='V23-confirmation-34740a5')
        issues.add(path)
        decision(r,r,params)
        q = r['quote']
        stamp = r['issued']
        check(max(r['source']['received'].values())<=r['requested']<q['received']
              and q['trade_id']>last,'stale or reused quote')
        last = q['trade_id']
        if pin:
            check(pin['sha256']==digest(path) and int(pin['issued'])==stamp,'commit binding')
        strict = bool(pin and pin['http_date'] and all(stamp<=t<stamp+1800000 for t in
                      (int(pin['committed'])+999,int(pin['confirmed']),int(pin['http_date'])+999)))
        early += int(strict)
        d = r['bars'][-1][4]-r['bars'][-13][4]
        trend = (d>0)-(d<0)
        for j,h in enumerate(H):
            line = table[bar,h]
            choices = {k:r[k]['directions'][j] for k in MODELS}
            due = stamp+h*60000
            keep = stamp>=until[h]
            if keep:
                until[h] = due+15000
            check(int(line['slot'])==i+1 and int(line['block'])==i//24+1
                  and int(line['issued'])==stamp and int(line['start_id'])==last
                  and Decimal(line['price'])==r['price'] and line['sha256']==digest(path)
                  and int(line['due'])==due and int(line['spaced'])==keep
                  and int(line['trend'])==trend and line['before_30']==str(strict)
                  and all(int(line[k])==choices[k] for k in MODELS),'incorrect source or clock')
            answer = folder/'answers'/f'okx-{bar}-{h}.json'
            if not answer.exists():
                check(line['state'] in ('pending','missing'),'unverified target')
                continue
            answers.add(answer)
            actual,tick = first(r,h,answer,digest(path))
            check(line['state']=='verified' and int(line['actual'])==actual
                  and int(line['end_id'])==tick['trade_id'] and int(line['end_t'])==tick['t']
                  and int(line['previous_id'])==tick['previous_trade_id']
                  and Decimal(line['end_price'])==tick['price']
                  and all(int(line['hit_'+k])==(choices[k]==actual) for k in MODELS),
                  'incorrect expiry')
            groups[h].append(dict(i=i,trend=trend,keep=keep,strict=strict,actual=actual,**choices))
    check(set((folder/'issues').glob('*.json'))==issues
          and set((folder/'answers').glob('*.json'))==answers,'unbound file')
    for h,group in groups.items():
        s = summary[str(h)]
        check(s['issued']==len(issues) and s['strict']['issued']==early,'wrong issuance count')
        totals(group,s)
        totals([x for x in group if x['keep']],s['spaced'])
        totals([x for x in group if x['strict']],s['strict'])
        for b in (0,1):
            totals([x for x in group if x['i']//24==b],s['blocks'][b])
        if h==60 and 'improvement' in s:
            check(set(pins)==set(SLOTS),'missing first versions')
            best = max(s['up'],s['down'],s['trend_hits'],s['fade_hits'],
                       s['d1']['correct'],s['d2']['correct'])
            gain = s['d3']['correct']>best and all(t['rescued']>t['broken']
                                                  for t in [s['strict'],*s['blocks']])
            check(gain==s['improvement'],'confirmation criterion')
    return dict(signed=len(issues),before_30=early,verified=len(answers))


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    for arg in ('folder','publication','report'):
        ap.add_argument(arg,type=Path)
    a = ap.parse_args()
    print(json.dumps(audit(a.folder,a.publication,a.report),indent=2))
