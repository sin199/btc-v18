"""Reapply the frozen candidate and verify adjacent settlement trades without fetching."""
import argparse
import csv
from decimal import Decimal
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import subprocess

from observe import (HERE, HORIZONS, ISSUE_MS, OFFSETS, digest, early_shape, once, read, times)
from feed import SYMBOL, insist, now_ms

MARKET='https://www.okx.com/api/v5/market/history-trades?instId='+SYMBOL+'&type='
CLOCKS={'quote':0,'first':0,'late2':2,'late5':5}
METHODS=('book','flow','mid','price_only','g2','d1','always_up','always_down','hour_trend','hour_fade')


def get_trade(raw):
    fields=(int(raw['tradeId']),int(raw['ts']),Decimal(raw['px']))
    insist(raw['instId']==SYMBOL and fields[0]>0 and fields[1]>0 and
           fields[2].is_finite() and fields[2]>0 and Decimal(raw['sz'])>0,'invalid instrument or trade')
    return fields


def reported_trade(raw):
    return raw['id'],raw['t'],Decimal(str(raw['price']))


def verify_pair(blob, issue, receipt, offset, asof):
    # Check raw responses in addition to the parsed trade objects.
    due=issue['issueAt']+offset*60_000
    insist(blob['issueSha256']==receipt['issueSha256'] and blob['bar']==issue['bar'] and
           blob['issueAt']==issue['issueAt'] and blob['offset']==offset and blob['due']==due,'unbound pair')
    a,b=map(reported_trade,(blob['previous'],blob['next']))
    insist(a[0]+1==b[0] and a[1]<due<=b[1]<=due+15000 and b[0]>=issue['start']['trade_id'],
           'invalid settlement boundary')
    if b[0]==issue['start']['trade_id']:
        insist((b[1],b[2])==(issue['start']['t'],Decimal(str(issue['start']['price']))),'origin conflict')
    pages=blob['pages']
    insist(len(pages)==3,'page count')
    urls=(MARKET+f'2&after={due}&limit=1',MARKET+f'1&after={b[0]+1}&limit=2',
          MARKET+f'1&before={a[0]-1}&after={b[0]+1}&limit=2')
    expected=([a],[a,b],[a,b])
    t=due+19000
    for i,(p,url,trades) in enumerate(zip(pages,urls,expected)):
        insist(p['url']==url and p['status']==200 and p['sha256']==digest(p['body'].encode()) and
               t<=p['requested']<=p['received']<=asof,'bad captured trade page')
        doc=json.loads(p['body'])
        insist(doc['code']=='0' and sorted(map(get_trade,doc['data']))==trades,'raw adjacent proof differs')
        t=p['received']
    return dict(id=b[0],t=b[1],price=float(b[2]),previous_id=a[0],previous_t=a[1],previous_price=float(a[2]))


def load_issues(root, asof):
    slots,cutoff=times()
    manifest=read(root/'release.json')
    insist(manifest['sampleSha256']==digest((HERE/'sample.json').read_bytes()),'protocol digest differs')
    rows={}
    faults={}
    files=[]
    for bar in slots:
        name=f'{bar}.json'
        orig= root/'issues'/name
        sign= root/'receipts'/name
        bad= root/'missing'/name
        if not orig.is_file() or not sign.is_file():
            if orig.exists():
                faults[bar]='issue without receipt'
            elif bad.is_file():
                m=read(bad)
                insist(m['bar']==bar,'missing position mismatch')
                faults[bar]=m['reason']
            elif asof>=bar+ISSUE_MS:
                faults[bar]='no recorded issue in window'
            continue
        insist(not bad.exists(),'contradictory status')
        data=orig.read_bytes()
        r=read(sign)
        item=json.loads(data)
        issue=item['issueAt']
        insist(digest(data)==r['issueSha256'] and item['bar']==r['bar']==bar and
               item['release']==manifest['release'] and item['symbol']==SYMBOL and
               item['deviceIssueMs']<=r['deviceSavedMs']<=asof and item['sourceEnd']<=item['deviceIssueMs'] and
               r['savedExchangeMs']==issue+r['deviceSavedMs']-item['deviceIssueMs'],'wrong receipt')
        if not r['valid']:
            faults[bar]='late durable receipt'
            continue
        insist(bar<=item['deviceIssueMs']<=r['deviceSavedMs']<bar+ISSUE_MS and
               bar<=issue<=r['savedExchangeMs']<bar+ISSUE_MS,'invalid durable time')
        b=(root/'streams'/f'{bar}.json.gz').read_bytes()
        insist(digest(b)==item['streamSha256'],'stream digest')
        source=json.loads(gzip.decompress(b))
        insist(source['bar']==bar and source['end']==item['sourceEnd'],'source time')
        insist(early_shape(source)==item['candidate'],'candidate replay mismatch')
        files.append(str(orig))
        points={}
        for offset in OFFSETS:
            path=root/'pairs'/f'{bar}-{offset:02}.json'
            if path.is_file():
                pair=read(path)
                if pair['pages'][-1]['received']<=asof:
                    points[offset]=verify_pair(pair,item,r,offset,min(cutoff,asof))
        rows[bar]={'origin':item,'receipt':r,'points':points}
    allowed={str(t)+'.json' for t in slots}
    for name in ['issues','receipts','missing']:
        insist({p.name for p in (root/name).glob('*.json')}<=allowed,'out of study range')
    if files:
        subprocess.run(['node',str(HERE/'baseline.mjs'),'verify',*files],check=True,timeout=35)
    return rows,faults


def prediction(frame,h):
    original=frame['origin']
    candidate=original['candidate']
    c=candidate['controls']
    b=original['baseline']
    i=HORIZONS.index(h)
    return dict(zip(METHODS,[candidate['direction'],c['flow'],c['trend'],c['price_only'],b['g2'][i],b['d1'][i],
                            1,-1,b['hourSide'],-b['hourSide']]))


def rescope(items,h):
    """Choose issue slots before reading votes or target prices."""
    next_at=0
    out=set()
    for bar,f in items.items():
        t=f['origin']['issueAt']
        if t>=next_at:
            out.add(bar)
            next_at=t+h*60000+15000
    return out


def conditional_return(points, frame, h):
    a=frame['origin']['start']['price']
    path=[points.get(m) for m in range(5,h+1,5)]
    movement=lambda x: (x['price']/a-1)*10000
    return ([0]+[movement(x) for x in path] if all(path) else None,
            movement(points[15]) if 15 in points else None)


def observation(frame, h, clock, at, spaced):
    o=frame['origin']
    step=CLOCKS[clock]
    target=o['issueAt']+(h+step)*60000
    points=frame['points']
    a=o['start'] if clock=='quote' else points.get(step)
    b=points.get(h+step)
    x={'bar':o['bar'],'issued':o['issueAt'],'horizon':h,'clock':clock,'due':target,'spaced':spaced,
       'vote':prediction(frame,h),'entry':a,'exit':b,'actual':None,'move':None,
       'outcome':'missing' if at>=target+19000 else 'pending'}
    if a and b:
        insist(a['t']<b['t'] and a.get('trade_id',a.get('id'))<b['id'],'terminal price not later')
        p,q=a['price'],b['price']
        x.update(actual=int(q>p)-int(q<p),move=(q/p-1)*10000,outcome='verified')
    if clock=='quote':
        x['path'],x['exit15']=conditional_return(points,frame,h)
    return x


def mean(values):
    return sum(values)/len(values) if values else None


def score(rows, model):
    calls=[x for x in rows if x['vote'][model] in (-1,1)]
    matched=[x for x in calls if x['outcome']=='verified']
    def right(row, which):
        return row['vote'][which] in (-1,1) and row['actual']==row['vote'][which]
    hits=sum(right(x,model) for x in matched)
    stats={'calls':len(calls),'checked':len(matched),'correct':hits,
           'accuracy':hits/len(matched) if matched else None,
           'pending':sum(r['outcome']=='pending' for r in calls),
           'missing':sum(r['outcome']=='missing' for r in calls),
           'watch':sum(r['vote'][model]==0 for r in rows),
           'no_source':sum(r['vote'][model] is None for r in rows)}
    stats['sides']={}
    for side,label in ((1,'up'),(-1,'down')):
        group=[x for x in matched if x['vote'][model]==side]
        stats['sides'][label]=dict(checked=len(group),correct=sum(right(x,model) for x in group),
                         calls=sum(x['vote'][model]==side for x in calls))
    stats['same']={}
    for other in METHODS:
        if other==model:
            continue
        both=[x for x in matched if x['vote'][other] in (-1,1)]
        stats['same'][other]={'n':len(both),'model':sum(right(x,model) for x in both),
            'control':sum(right(x,other) for x in both),
            'repaired':sum(right(x,model) and not right(x,other) for x in both),
            'damaged':sum(not right(x,model) and right(x,other) for x in both)}
    for col,name in (('move','expiry'),('exit15','fixed15')):
        moves=[x[col]*x['vote'][model] for x in calls if x.get(col) is not None]
        stats[name]=dict(n=len(moves),gross=mean(moves),net14=mean([r-14 for r in moves]),
                         net30=mean([r-30 for r in moves]))
    sampled=[[v*x['vote'][model] for v in x['path']] for x in calls if x.get('path')]
    stats['path']={'n':len(sampled),'favourable':mean([max(p) for p in sampled]),
                   'adverse':mean([-min(p) for p in sampled])}
    return stats


def evidence_round(root, output, at):
    slots,cutoff=times()
    insist(at<=min(now_ms(),cutoff),'audit time beyond cutoff')
    rows,faults=load_issues(root,at)
    totals={}
    raw=[]
    for h in HORIZONS:
        spaced=rescope(rows,h)
        totals[str(h)]={}
        for clock in CLOCKS:
            tab=[observation(frame,h,clock,at,bar in spaced) for bar,frame in rows.items()]
            raw.extend(tab)
            totals[str(h)][clock]={'all':{m:score(tab,m) for m in METHODS},
               'spaced':{m:score([r for r in tab if r['spaced']],m) for m in METHODS}}
    meta=dict(asOf=at, planned=len(slots), issued=len(rows), elapsed=sum(at>=b+ISSUE_MS or b in rows for b in slots),
              signedPairs=sum(len(r['points']) for r in rows.values()), faults=faults,
              candidateInputs=sum(r['origin']['candidate']['direction'] is not None for r in rows.values()),
              complete=at>=slots[-1]+67*60000 and all(r['outcome']!='pending' for r in raw))
    output.mkdir(parents=True,exist_ok=False)
    report={'summary':meta,'comparisons':totals}
    once(output/'report.json',report)
    once(output/'rows.json',raw)
    with (output/'observations.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['bar','beijing','signed_ms','horizon','clock','due_ms','entry_trade','entry_price',
                         'exit_trade','exit_price','outcome','actual',*METHODS])
        for v in raw:
            a,b=v['entry'] or {},v['exit'] or {}
            bj=datetime.fromtimestamp(v['issued']/1000,timezone(timedelta(hours=8)))
            writer.writerow([v['bar'],bj.isoformat(timespec='milliseconds'),v['issued'],v['horizon'],v['clock'],
                             v['due'],a.get('id',a.get('trade_id')),a.get('price'),b.get('id'),b.get('price'),
                             v['outcome'],v['actual'],*(v['vote'][m] for m in METHODS)])
    print(json.dumps(meta,ensure_ascii=False))
    for h,clocks in totals.items():
        for clock,data in clocks.items():
            g=data['all']
            print(h,clock,*[f"{m} {g[m]['correct']}/{g[m]['checked']}缺{g[m]['missing']}" for m in ('book','g2','d1')])
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--as-of',type=int,default=min(now_ms(),times()[1]))
    args=parser.parse_args()
    evidence_round(args.ledger.resolve(),args.out,args.as_of)
