"""Reconstruct the additional consecutive-bar analysis from issued signs and published trades."""
from audit import decisions,price_book,table,STAGE,RIVALS
from pathlib import Path
import csv
import gzip
import json
import sys


def run():
    _,ticks=price_book()
    issued=decisions()
    with gzip.open(STAGE/'comparison.csv.gz','rt') as stream:
        report={int(q['slot']):q for q in csv.DictReader(stream)
                if int(q['slot'])<=145 and q['horizon']=='60' and q['state']=='verified'}
    control={(int(r['slot']),r['scenario']):r for r in table('results/ledger.csv') if r['horizon']=='60'}
    pairs=table('confirmation/events.csv')
    assert len(pairs)==len({(r['slot'],r['scenario']) for r in pairs})==42
    for r in pairs:
        i=int(r['slot'])
        issue=issued[i]
        delay={'s89':89000,'s15':15000}[r['scenario']]
        side=int(r['side'])
        assert issue['selectors']['first'] and side==issue['d4']['directions'][2]
        yes=i+1 in issued and issued[i+1]['d4']['directions']==[side]*3
        assert int(r['confirmed'])==yes
        if i not in report:
            assert r['state']=='original_pending' and not r['original']
            continue
        old=float(report[i]['end_price'])
        start=ticks[issue['issued']+delay][1]
        assert int(r['original'])==((old-start)*side>0)
        if not yes:
            assert r['state']==('not_confirmed' if i+1 in issued else 'gap')
            continue
        assert i+1 in report and r['state']=='paired' and int(r['next_slot'])==i+1
        new=float(report[i+1]['end_price'])
        p=ticks[issued[i+1]['issued']+delay][1]
        assert int(r['new_start'])==((old-p)*side>0)
        assert int(r['new_both'])==((new-p)*side>0)
        assert all(r[k]==control[i+1,r['scenario']][k] for k in (*RIVALS,'net','stress'))
    summaries=table('confirmation/summary.csv')
    assert len(summaries)==6
    for item in summaries:
        q=[r for r in pairs if r['scenario']==item['scenario'] and item['side'] in ('0',r['side'])]
        joint=[r for r in q if r['state']=='paired']
        assert len(q)==int(item['n']) and len(joint)==int(item['paired'])
        for flag in ('original_pending','gap','window_end','not_confirmed','next_pending','price_missing'):
            assert int(item[flag])==sum(r['state']==flag for r in q)
        assert int(item['rejected_right'])==sum(r['original']=='1' and r['state']=='not_confirmed' for r in q)
        for key in RIVALS:
            assert int(item[key])==sum(int(r[key]) for r in joint)
        for key in ('net','stress'):
            assert abs(float(item[key])-sum(float(r[key]) for r in joint)/len(joint))<1e-10
        a,b,c=([int(r[k]) for r in joint] for k in ('original','new_start','new_both'))
        for name,x in zip(('prior_hit','start_hit','next_hit'),(a,b,c)):
            assert sum(x)==int(item[name])
        for kind,x,y in [('start',a,b),('end',b,c)]:
            assert sum(i<j for i,j in zip(x,y))==int(item[kind+'_gain'])
            assert sum(i>j for i,j in zip(x,y))==int(item[kind+'_loss'])
    return dict(events=len(pairs),summaries=len(summaries))


if __name__=='__main__':
    with Path(sys.argv[1]).open('x') as f:
        print(json.dumps(run(),sort_keys=True),file=f)
