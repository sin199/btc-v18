"""Read-only discrimination and continuation checks on actually signed predictions."""
import argparse
from bisect import bisect_left, bisect_right
from datetime import datetime, timezone, timedelta
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import time

MODELS = ('d1','d2','d3')
H = (30,45,60)
STEP = 300_000
TZ = timezone(timedelta(hours=8))


def utc(s):
    return int(datetime.fromisoformat(s+'+00:00').timestamp()*1000)


REVIEW = utc('2026-12-24T14:10')
D3 = range(utc('2026-12-24T06:20'),utc('2026-12-25T00:10'),STEP)
COMMON = range(utc('2026-12-25T01:10'),utc('2026-12-25T05:10'),STEP)
FUTURE = D3[D3.index(REVIEW):]
BEFORE = D3[:D3.index(REVIEW)]
RULE = {1:'涨',-1:'跌',0:'平'}


def check(ok,msg):
    if not ok:
        raise ValueError(msg)


def read(p):
    return json.loads(p.read_bytes(),parse_float=Decimal)


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def sign(x):
    return int(x>0)-int(x<0)


def div(n,d):
    return n/d if d else None


def auc(pairs):
    positive = [s for s,y in pairs if y==1]
    negative = sorted(s for s,y in pairs if y==-1)
    # The sum of the two ranks gives twice the wins plus each tie.
    twice = sum(bisect_left(negative,x)+bisect_right(negative,x) for x in positive)
    return div(twice,2*len(positive)*len(negative))


def load(folder,source=None):
    slots = D3 if source else COMMON
    ready = {}
    proofs = set()
    for path in sorted((folder/'issues').glob('*.json')):
        r = read(path)
        t = r['bar']
        check(t in slots and t not in ready and path.name==f'okx-{t}.json','slot mismatch')
        check(r['venue']=='okx' and r['symbol']=='BTC-USDT-SWAP' and
              t<=r['issued']<t+90_000 and r['price']==r['quote']['price'],'source')
        if source:
            p = source/'issues'/path.name
            b = read(p)
            check(r['source_sha256']==digest(p) and b['issued']==r['source_issued']<r['issued']
                  and b['bar']==t and r['d1']==b['d1'] and r['d2']==b['d2'],'parent link')
        else:
            b = r
        check(b['columns'][4]=='close' and len(b['bars'])==289 and
              all(z[0]==t+(n-288)*STEP for n,z in enumerate(b['bars'])),'bar history')
        px = [b['bars'][-i][4] for i in (1,13,25)]
        a,c = sign(px[0]-px[1]), sign(px[1]-px[2])
        by_h = {}
        for j,h in enumerate(H):
            sides = [r[k]['directions'][j] for k in MODELS]
            check(all(v in (-1,1) for v in sides),'missing prediction')
            scores = [sum(r['d1']['scores'][j])/2,r['d2']['scores'][j],r['d3']['logits'][j]]
            due = r['issued']+h*60000
            p = folder/'answers'/f'okx-{t}-{h}.json'
            actual = None
            if p.is_file():
                proof = read(p)
                q = proof['trade']
                check(proof['sha256']==digest(path) and proof['horizon']==h and proof['due']==due
                      and q['previous_t']<due<=q['t']<=due+15_000
                      and q['trade_id']==q['previous_trade_id']+1 and q['price']>0,'expiry')
                actual = sign(q['price']-r['price'])
                proofs.add(p)
            by_h[h] = dict(bar=t,issued=r['issued'],due=due,recent=a,prior=c,
                           sides=sides,scores=scores,actual=actual)
        ready[t] = by_h
    check(proofs==set((folder/'answers').glob('*.json')),'orphaned expiry')
    return ready


def spaced(rows):
    boundary = 0
    for r in rows:
        if r['issued']>=boundary:
            yield r
            boundary = r['due']+15000


def continuation(rows):
    table = {}
    for side,label in ((1,'recent_up'),(-1,'recent_down')):
        by_prior = {}
        for prev,name in ((side,'persistent'),(-side,'alternating')):
            group = [r for r in rows if r['recent']==side and r['prior']==prev and r['actual']]
            same = sum(r['actual']==side for r in group)
            by_prior[name] = dict(continued=same,n=len(group),rate=div(same,len(group)))
        p,q = by_prior['persistent']['rate'],by_prior['alternating']['rate']
        by_prior['difference'] = None if p is None or q is None else p-q
        table[label] = by_prior
    changes = [s['difference'] for s in table.values()]
    table['equal_weight_difference'] = None if None in changes else sum(changes)/2
    return table


def measure(signed):
    rows = [r for r in signed if r['actual'] is not None]
    up = [r for r in rows if r['actual']==1]
    down = [r for r in rows if r['actual']==-1]
    continuation_rows = [r for r in rows if r['actual']*r['recent']>0]
    reversed_rows = [r for r in rows if r['actual']*r['recent']<0]
    result = dict(issued=len(signed),verified=len(rows),up=len(up),down=len(down),
                  flat=len(rows)-len(up)-len(down),recent_flat=sum(not r['recent'] for r in rows),
                  previous_flat=sum(not r['prior'] for r in rows),
                  follow=len(continuation_rows),reverse=len(reversed_rows),
                  condition=continuation(rows))
    for i,k in enumerate(MODELS):
        def correct(group):
            return sum(r['sides'][i]==r['actual'] for r in group)
        a,b = correct(up),correct(down)
        result[k] = dict(correct=a+b,accuracy=div(a+b,len(rows)),up_correct=a,down_correct=b,
                         up_recall=div(a,len(up)),down_recall=div(b,len(down)),
                         balanced=(a/len(up)+b/len(down))/2 if up and down else None,
                         auc=auc([(r['scores'][i],r['actual']) for r in rows]),
                         followed=correct(continuation_rows),reversed=correct(reversed_rows),
                         false_reversals=len(continuation_rows)-correct(continuation_rows))
    for old,new,name in ((1,1,'up_up'),(1,-1,'up_down'),(-1,-1,'down_down'),(-1,1,'down_up')):
        group = [r for r in rows if r['recent']==old and r['actual']==new]
        result[name] = dict(n=len(group),**{k:sum(r['sides'][i]==new for r in group)
                                           for i,k in enumerate(MODELS)})
    check(sum(result[k]['n'] for k in ('up_up','down_down'))==result['follow'] and
          sum(result[k]['n'] for k in ('up_down','down_up'))==result['reverse'],'direction partition')
    return result


def group(records,slots):
    by_h = {}
    for h in H:
        signed = [records[t][h] for t in slots if t in records]
        m = measure(signed)
        m.update(expected=len(slots),spaced=measure(list(spaced(signed))))
        by_h[str(h)] = m
    return by_h


def support(later,common,ended):
    if not ended or common is None:
        return None
    diffs = [part['60']['condition'][k]['difference'] for part in (later,common)
             for k in ('recent_up','recent_down')]
    return all(v is not None and v>0 for v in diffs)


def export(groups,out,ended):
    out.mkdir(parents=True,exist_ok=False)
    present = {name:group(recs,slots) for name,(recs,slots) in groups.items()}
    status = support(present['future'],present.get('common'),ended)
    (out/'summary.json').write_text(json.dumps(dict(consistent_positive=status,groups=present),
                                               allow_nan=False,indent=2)+'\n')
    def put(name,lines):
        with (out/name).open('x',encoding='utf-8-sig',newline='') as f:
            w = csv.writer(f,lineterminator='\n')
            w.writerows(lines)
    def pct(x):
        return '' if x is None else f'{100*x:.2f}%'
    split = [['样本','范围','分钟','签发前一小时','实际到期方向','核验数','D1 对','D2 对','D3 对']]
    skill = [['样本','范围','分钟','版本','已核验','正确','准确率','实际上涨','判对上涨','上涨识别率',
              '实际下跌','判对下跌','下跌识别率','平衡准确率','ROC AUC','实际延续','误判反转','实际反转','提前判对反转']]
    cells = [['样本','分段起点（北京时间）','范围','分钟','最近一小时','再前一小时',
              '两小时方向','可核验的非平价数','随后延续数','延续率','持续减交替（百分点）']]
    labels = dict(before='副批前段',future='副批后段',common='次日复核',overall='副批全部（含前后段）')
    for name,(records,slots) in groups.items():
        parts = [('全部',slots),('非重叠',slots)]
        if name in ('future','common'):
            parts.extend((f'第{i//24+1}块',slots[i:i+24]) for i in range(0,len(slots),24))
        for label,chunk in parts:
            date = datetime.fromtimestamp(chunk[0]/1000,TZ).strftime('%Y-%m-%d %H:%M')
            for h in H:
                rows = [records[t][h] for t in chunk if t in records]
                if label=='非重叠':
                    rows = list(spaced(rows))
                m = measure(rows)
                for k,old,new in (('up_up',1,1),('up_down',1,-1),('down_down',-1,-1),('down_up',-1,1)):
                    z = m[k]
                    split.append([labels[name],label,h,RULE[old],RULE[new],z['n'],*(z[key] for key in MODELS)])
                for k in MODELS:
                    z = m[k]
                    skill.append([labels[name],label,h,k.upper(),m['verified'],z['correct'],pct(z['accuracy']),
                                  m['up'],z['up_correct'],pct(z['up_recall']),m['down'],z['down_correct'],
                                  pct(z['down_recall']),pct(z['balanced']),
                                  round(z['auc'],5) if z['auc'] is not None else '',m['follow'],
                                  z['false_reversals'],m['reverse'],z['reversed']])
                for side,cond in ((1,'recent_up'),(-1,'recent_down')):
                    v = m['condition'][cond]
                    diff = v['difference']
                    for key,prior,typ in (('persistent',side,'持续'),('alternating',-side,'交替')):
                        g = v[key]
                        cells.append([labels[name],date,label,h,RULE[side],RULE[prior],typ,
                                      g['n'],g['continued'],pct(g['rate']),
                                      round(100*diff,2) if diff is not None and key=='persistent' else ''])
    put('turns.csv',split)
    put('discrimination.csv',skill)
    put('conditions.csv',cells)
    for name,result in present.items():
        m = result['60']
        d = m['d3']
        print(name, '60m',d['correct'],m['verified'],'up/down recall',pct(d['up_recall']),pct(d['down_recall']),
              'balanced',pct(d['balanced']),'AUC',pct(d['auc']),'turns',d['reversed'],m['reverse'])
    print('persistent condition supported in both segments',status)


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('source',type=Path)
    ap.add_argument('later',type=Path)
    ap.add_argument('out',type=Path)
    ap.add_argument('--common',type=Path)
    args = ap.parse_args()
    data = load(args.later,args.source)
    groups = dict(before=(data,BEFORE),future=(data,FUTURE),overall=(data,D3))
    if args.common:
        groups['common'] = load(args.common),COMMON
    ended = time.time_ns()//1000000>COMMON[-1]+90000+3600000+15000
    export(groups,args.out,ended)
