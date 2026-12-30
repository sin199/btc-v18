"""Recheck C1 starting trades and compare with the first post-issue print on the same denominator."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import median
from math import ceil
import time
from field_audit import (GRID,TERMS,ROOT,REF,T,LOCK,git,require,load,fee,costs,sign)
from capture import (feeds,market,save_once,SYMBOL,now,digest)


def stats(values):
    x=sorted(values)
    if not x:
        return None
    return dict(n=len(x),minimum=x[0],median=median(x),p95=x[ceil(.95*len(x))-1],maximum=x[-1])


def confirmed(cache, name, fetch, offline):
    """Cache exactly one response per input. A refusal or mismatch stops the run."""
    path=cache/name
    if not path.is_file():
        require(not offline,'cache missing '+name)
        result=fetch()
        save_once(path,result)
        time.sleep(.18)
    return load(path)


def retrieve(row):
    trade=row['trade']
    data,received=feeds._fetch('okx','market/history-trades',instId=SYMBOL,
                               type=1,after=trade+2,limit=2)
    trades=sorted(feeds._trade('okx',item) for item in data)
    require(len(trades)==2 and trades[0][0]==trade and trades[1][0]==trade+1,
            'starting tick unavailable')
    # Use timestamp, then ID adjacency, as for the original expiry.
    post=feeds.settlement('okx',row['issued'])
    return dict(t=row['t'],issued=row['issued'],start=list(trades[0]),next=list(trades[1]),
                received=received,post=post)


def prove(row, obj):
    tid=row['trade']
    issued=row['issued']
    require(obj['t']==row['t'] and obj['issued']==issued and obj['received']>=issued and
            obj['start']==[tid,row['quoted'],row['price']] and obj['next'][0]==tid+1
            and row['quoted']<=obj['next'][1]<=obj['received'] and obj['next'][2]>0,
            'starting tick mismatch')
    p=obj['post']
    if p:
        require(0<p['price'] and p['t']<=p['received'] and
                p['previous_t']<issued<=p['t']<=issued+15000 and
                p['previous_trade_id']+1==p['trade_id'],'post-issue trade not proven')
        if row['quoted']<issued:
            require(tid<p['trade_id'] and row['quoted']<=p['previous_t'],'later trade inconsistent')
        if obj['next'][1]>=issued>row['quoted']:
            require([p['trade_id'],p['t'],p['price']]==obj['next'],'different first post-issue trade')
        if row['quoted']==issued:
            require(p['t']==issued and p['trade_id']<=tid,'tie ordering')
            if p['trade_id']==tid:
                require(p['price']==row['price'],'same trade with inconsistent price')
    return obj


def paired(items, marks, h, group):
    require(h in TERMS and group in ('g2','select'),'unknown comparison')
    heads=[]
    skipped=0
    for row in items:
        call=row['calls'][TERMS.index(h)]
        s=call['g2']
        require(call['h']==h,'term order')
        if not s or call['truth'] is None or (group=='select' and call['group']!='select'):
            continue
        post=marks[row['t']]['post']
        if not post:
            skipped+=1
            continue
        base,other,exit_px=row['price'],post['price'],call['end_price']
        require(call['truth']==sign(exit_px-base),'direction label')
        heads.append((s*(exit_px-base)>0,s*(exit_px-other)>0,fee(s,base,exit_px),
                      fee(s,other,exit_px),s*(other/base-1)*10000))
    old=sum(a for a,b,*_ in heads)
    updated=sum(b for a,b,*_ in heads)
    gained=sum(b and not a for a,b,*_ in heads)
    lost=sum(a and not b for a,b,*_ in heads)
    require(old+gained-lost==updated,'inconsistent pairing')
    return dict(n=len(heads),missing=skipped,hits=old,after_hits=updated,
                corrected=gained,spoiled=lost,
                issued=costs([r[2] for r in heads]),after=costs([r[3] for r in heads]),
                change_bp=stats([r[4] for r in heads]))


def check(field,work,cache,offline=False):
    require(field['partial'] is False and field['root']==ROOT and
            [r['t'] for r in field['observations']]==list(GRID),'requires full fixed window')
    require(git(work,'branch','--show-current')==REF and git(work,'rev-parse','HEAD')==field['tip']
            and digest(work/'OBSERVE.sha256')==LOCK and (work/'stream/closed.json').is_file(),
            'wrong price audit source')
    items=[r for r in field['observations'] if not r.get('missing')]
    require(len(items)==field['time'].get('observed',0) and items,'no observations')
    end=GRID[-1]+13*T
    require(now()>=end,'last settlement candle not closed')
    first=items[0]['t']-1151*T
    n=(end-first)//T+1
    def archive():
        bars,clocks=market(end,n)
        return dict(bars=bars,clocks=clocks)
    raw=confirmed(cache,'candles.json.gz',archive,offline)
    require(len(raw['bars'])==n and all(ts>=end for ts in raw['clocks']) and
            all(bar[0]==first+i*T for i,bar in enumerate(raw['bars'])),'wrong candle window')
    tape={b[0]:b for b in raw['bars']}
    starts=set()
    marks={}
    def bound(ts,price):
        bar=tape[(ts//T+1)*T]
        require(bar[3]<=price<=bar[2],'outside OKX candle')
    for i,row in enumerate(items):
        if i%10==0:
            print('verifying price records',i,'of',len(items),flush=True)
        t=row['t']
        recorded=load(work/'stream'/'issues'/f'{t}.json.gz')
        require(len(recorded['bars'])==1152 and all(tape[b[0]]==b for b in recorded['bars']),
                'input candles have changed '+str(t))
        starts.update(b[0] for b in recorded['bars'])
        require(recorded['issued']==row['issued'] and
                recorded['q']['trade_id']==row['trade'] and recorded['q']['price']==row['price'],
                'wrong initial price')
        data=confirmed(cache,f'{t}.json',lambda:retrieve(row),offline)
        obj=prove(row,data)
        bound(row['quoted'],row['price'])
        if obj['post']:
            bound(obj['post']['t'],obj['post']['price'])
        for call in row['calls']:
            if call['end_price'] is not None:
                bound(call['end'],call['end_price'])
        marks[t]=obj
    pushes={b['batch']:b['push'] for b in field['batches']}
    pub=[pushes[r['batch']]+999-r['issued'] for r in items if pushes[r['batch']] is not None]
    analysis={h:{group:paired(items,marks,h,group) for group in ('g2','select')} for h in TERMS}
    return dict(tip=field['tip'],verified=len(marks),verified_input_bars=len(starts),
                missing_post=sum(not x['post'] for x in marks.values()),
                age_ms=stats([r['issued']-r['quoted'] for r in items]),
                issue_ms=stats([r['issued']-r['t'] for r in items]),
                public_ms=stats(pub),post_ms=stats([x['post']['t']-x['issued'] for x in marks.values()
                                                   if x['post']]),
                totals=analysis,observations=list(marks.values()))


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('field',type=Path)
    p.add_argument('source',type=Path)
    p.add_argument('cache',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--offline',action='store_true')
    args=p.parse_args()
    require(not args.output.exists(),'use a new output file')
    report=check(load(args.field),args.source,args.cache,args.offline)
    save_once(args.output,report)
    print('verified',report['verified'],'prices and',report['verified_input_bars'],'bars',
          'missing post-issue',report['missing_post'])


if __name__=='__main__':
    main()
