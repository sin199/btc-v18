"""Alternative arithmetic for the paired D3 ledger. Never uses the decision or scoring code."""
from pathlib import Path
import argparse
import csv
from decimal import Decimal
import json
import math
import sys
import time

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from audit import source_file, first, check, numeric, digest, read

START = 1798093200000
END = 1798157100000
SLOTS = range(START,END+1,300000)
HORIZONS = (30,45,60)
MODELS = ('d1','d2','d3')


def move(bars, n, lag=0):
    # Accumulate only the n changes belonging to this window.
    stop = len(bars)-lag
    prices = [10000*math.log(float(b[4])) for b in bars[stop-n-1:stop]]
    squares = math.fsum((b-a)**2 for a,b in zip(prices,prices[1:]))
    value = (prices[-1]-prices[0])/math.sqrt(max(n,squares))
    return round(min(4.,max(-4.,value)),6)


def decision(src,r,params):
    x = [move(src['bars'],n) for n in (1,3,6,12,36,72,288)]
    a,b = x[3],move(src['bars'],12,12)
    sustained = min(a,b) if a>0 and b>0 else max(a,b) if a<0 and b<0 else 0
    v = r['d3']
    check([float(x) for x in v['hours']]==[a,b], 'trailing hourly inputs')
    for j in range(3):
        p = float(src['d2']['scores'][j])
        base = math.log(p)-math.log1p(-p)
        removed = math.fsum(z*t[j] for z,t in zip(x,params['projection']))
        added = sustained*params['scales'][j]
        z = base-removed+added
        for k,ref in (('base',base),('removed',removed),('added',added),('logits',z)):
            numeric(float(v[k][j]),ref)
        actual = v['logits'][j]
        side = 1 if actual>0 else -1 if actual<0 else src['d2']['directions'][j]
        check(v['directions'][j]==side,'D3 signed decision')


def totals(group, stats):
    n = len(group)
    check(n==stats['verified'],'denominator')
    counts = {y:sum(r['actual']==y for r in group) for y in (-1,0,1)}
    for y,side in ((1,'up'),(-1,'down'),(0,'flat')):
        check(stats[side]==counts[y],'true direction')
    for k in MODELS:
        hit = sum(r[k]==r['actual'] for r in group)
        check(stats[k]['correct']==hit,'correct count')
        numeric(stats[k]['accuracy'],hit/n if n else None)
        for y,side in ((1,'up'),(-1,'down')):
            right = sum(r[k]==r['actual']==y for r in group)
            check(stats[k][side+'_correct']==right,'side count')
            numeric(stats[k][side+'_recall'],right/counts[y] if counts[y] else None)
    check(stats['trend_hits']==sum(r['trend']==r['actual']!=0 for r in group)
          and stats['fade_hits']==sum(r['trend']==-r['actual']!=0 for r in group),
          'benchmark counts')
    check(stats['rescued']==sum(r['d3']==r['actual']!=r['d2'] for r in group)
          and stats['broken']==sum(r['d2']==r['actual']!=r['d3'] for r in group),
          'paired switches')


def interval(group, s):
    if not group:
        check(s['intervals']['draws']==0,'unexpected draw')
        return
    draws = np.random.default_rng(23047).integers(9,size=(10000,9))
    weights = np.array([np.bincount(x,minlength=9) for x in draws])
    columns = [[1]+[int(r[k]==r['actual']) for k in MODELS] for r in group]
    sums = weights[:,[r['index']//24 for r in group]] @ np.array(columns)
    n,a,b,c = sums[sums[:,0]>0].T
    check(len(n)==s['intervals']['draws'],'draw count')
    for k,values in dict(d1=a/n,d2=b/n,d3=c/n,lift=(c-b)/n).items():
        np.testing.assert_allclose(np.percentile(values,[2.5,97.5]),s['intervals'][k],
                                   rtol=0,atol=1e-14)


def audit(source,folder,report):
    params = json.loads((HERE/'projection.json').read_text())
    summary = json.loads((report/'summary.json').read_text())
    with (report/'paired.csv').open() as f:
        rows = list(csv.DictReader(f))
    lines = {(int(r['bar']),int(r['horizon'])):r for r in rows}
    check(len(rows)==len(lines)==len(SLOTS)*3,'unique slots')
    childlock,parentlock = digest(HERE/'LOCK.sha256'),digest(HERE.parent/'LOCK.sha256')
    wait = {h:0 for h in HORIZONS}
    groups = {h:[] for h in HORIZONS}
    issues,answers = set(),set()
    last_id = same = 0
    for index,bar in enumerate(SLOTS):
        name = f'okx-{bar}.json'
        child = folder/'issues'/name
        if not child.is_file():
            check(all(not lines[bar,h]['issued'] and lines[bar,h]['state'] in ('missed','upcoming')
                      for h in HORIZONS), 'missing original')
            continue
        issues.add(child)
        origin = source/'issues'/name
        src = source_file(origin,parentlock)
        r = read(child)
        q = r['quote']
        check(r['lock']==childlock and r['bar']==bar and r['version']=='V23-D3'
              and r['venue']=='okx' and r['symbol']=='BTC-USDT-SWAP'
              and r['source_sha256']==digest(origin) and r['source_issued']==src['issued']
              and r['d1']==src['d1'] and r['d2']==src['d2'],'source binding')
        check(src['issued']<=r['requested']<q['received']<=r['issued']<bar+90000
              and src['quote']['t']<=q['t']<=q['received']<=r['issued']<=q['t']+5000
              and r['issued']<=time.time_ns()//1000000 and q['price']==r['price']>0
              and q['trade_id']>=src['quote']['trade_id'] and q['trade_id']>last_id,
              'starting quote')
        same += int(q['trade_id']==src['quote']['trade_id'])
        last_id = q['trade_id']
        decision(src,r,params)
        delta = src['bars'][-1][4]-src['bars'][-13][4]
        trend = (delta>0)-(delta<0)
        for j,h in enumerate(HORIZONS):
            line = lines[bar,h]
            choices = {k:r[k]['directions'][j] for k in MODELS}
            due = r['issued']+h*60000
            keep = r['issued']>=wait[h]
            if keep:
                wait[h] = due+15000
            check(int(line['slot'])==index+1 and int(line['parent_slot'])==index+51
                  and int(line['issued'])==r['issued'] and int(line['due'])==due
                  and int(line['start_id'])==last_id and Decimal(line['price'])==r['price']
                  and line['sha256']==digest(child) and line['parent_sha256']==digest(origin)
                  and int(line['spaced'])==keep and int(line['trend'])==trend
                  and all(int(line[k])==choices[k] for k in MODELS),'signed outputs')
            path = folder/'answers'/f'okx-{bar}-{h}.json'
            if not path.is_file():
                check(line['state'] in ('missing','pending'),'unproved result')
                continue
            answers.add(path)
            actual,pair = first(r,h,path,digest(child))
            check(line['state']=='verified' and int(line['actual'])==actual
                  and int(line['end_id'])==pair['trade_id'] and int(line['end_t'])==pair['t']
                  and int(line['previous_id'])==pair['previous_trade_id']
                  and Decimal(line['end_price'])==pair['price']
                  and all(int(line['hit_'+k])==(choices[k]==actual) for k in MODELS),'expiry')
            groups[h].append(dict(index=index,actual=actual,trend=trend,keep=keep,**choices))
    check(issues==set((folder/'issues').glob('*.json'))
          and answers==set((folder/'answers').glob('*.json')),'orphaned evidence')
    for h,group in groups.items():
        s = summary[str(h)]
        check(len(issues)==s['issued'],'published count')
        totals(group,s)
        totals([r for r in group if r['keep']],s['spaced'])
        for y,key in ((1,'up'),(-1,'down'),(0,'flat')):
            totals([r for r in group if r['trend']==y],s['by_hour'][key])
        if 'intervals' in s:
            interval(group,s)
            if h==60:
                best = max(s['d1']['correct'],s['d2']['correct'],s['up'],s['down'],
                           s['trend_hits'],s['fade_hits'])
                check(s['improvement']==bool(group and s['d3']['correct']>best
                                              and s['intervals']['lift'][0]>0),'main decision')
    return dict(issues=len(issues),answers=len(answers),same_quote_as_parent=same,
                distinct_quote=len(issues)-same)


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    for arg in ('source','folder','report'):
        ap.add_argument(arg,type=Path)
    a = ap.parse_args()
    print(json.dumps(audit(a.source,a.folder,a.report),indent=2))
