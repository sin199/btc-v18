"""Sensitivity only. Keep all original scores and show which were externally seen before expiry."""
import argparse
from collections import Counter
import csv
from pathlib import Path
from ledger import require, HORIZONS
from score import pct


def read(p):
    with p.open() as f:
        return list(csv.DictReader(f))


def early(item, h):
    """Use end of the Git/HTTP second. A missing readback can never qualify."""
    if not item or item.get('status')!='issued' or not item.get('http_date'):
        return False
    start = int(item['issued'])
    due = start+h*60_000
    return all(start <= int(item[key])+slack < due
               for key,slack in [('committed',999),('confirmed',0),('http_date',999)])


def add_flags(lines, pins):
    index = {x['bar']:x for x in pins}
    require(len(index)==len(pins), 'duplicate publication')
    seen = set()
    for r in lines:
        key = r['bar'],int(r['horizon'])
        require(key not in seen and key[1] in HORIZONS, 'duplicate or unknown horizon')
        seen.add(key)
        item = index.get(r['bar'])
        if item and item['status']=='missed':
            require(r['state']=='missed', 'committed gap overwritten')
        if not r.get('issued'):
            require(not item or item['status']=='missed', 'unexpected evidence for gap')
            continue
        if item:
            require(item['status']=='issued' and r['issued']==item['issued']
                    and r['sha256']==item['sha256'], 'publication does not match issue')
        require(int(r['due'])==int(r['issued'])+key[1]*60000, 'inconsistent time')
        r.update(before_30=early(item,30),before_own=early(item,key[1]))
    require(all((bar,h) in seen for bar in index for h in HORIZONS), 'pinned slot absent')
    return lines


def summarize(lines, pins, models):
    add_flags(lines,pins)
    results = []
    for h in HORIZONS:
        signed = [r for r in lines if int(r['horizon'])==h and r.get('issued')]
        for rule in ('all_signed','before_30','before_own','outside_before_30'):
            part = [r for r in signed if rule=='all_signed' or
                    (not r['before_30'] if rule=='outside_before_30' else r[rule])]
            samples = [r for r in part if r['state']=='verified']
            n = len(samples)
            c = Counter(int(r['actual']) for r in samples)
            require(c[-1]+c[1]+c[0]==n, 'direction value')
            row = dict(horizon=h, rule=rule, issued=len(part), verified=n, up=c[1], down=c[-1],
                       flat=c[0],missing=sum(r['state']=='missing' for r in part),
                       pending=sum(r['state']=='pending' for r in part))
            for k in models:
                require(all(int(r[k]) in (-1,1) for r in part), 'direction required')
                right = sum(int(r[k])==int(r['actual']) for r in samples)
                require(right==sum(int(r['hit_'+k]) for r in samples), 'outcome mismatch')
                row[k+'_correct'] = right
                row[k+'_accuracy'] = pct(right,n)
            results.append(row)
    return results


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('paired',type=Path)
    ap.add_argument('publication',type=Path)
    ap.add_argument('out',type=Path)
    args = ap.parse_args()
    rows = read(args.paired)
    models = ('d1','d2','d3') if 'd3' in rows[0] else ('d1','d2')
    results = summarize(rows,read(args.publication),models)
    with args.out.open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=list(results[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(results)
    for r in results:
        if r['rule']=='before_30':
            print(r['horizon'],'strict',r['verified'],*(r[k+'_correct'] for k in models),
                  'fixed',r['up'],r['down'])
