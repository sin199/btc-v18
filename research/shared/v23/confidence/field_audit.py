"""Second-pass C1 accounting from immutable issue bytes. Standard library, no fitting or networking."""
from argparse import ArgumentParser
from collections import Counter
import csv
from datetime import datetime, timezone
import gzip
from hashlib import sha256, sha1
import json
import math
from pathlib import Path
import subprocess

ROOT = '3d63d9654854da9095491b991b1cbcef3ff19258'
LOCK = 'ba573bf9a764ace1569edb0ce4d21105e01b8700d24391dbe518ad4d786887b8'
REF = 'research/v23-c1-evidence-d2a22c0'
URL = 'https://github.com/sin199/btc-v18.git'
PREFIX = 'research/shared/v23/confidence/'
T = 300000
FIRST = int(datetime(2026, 12, 30, 17, tzinfo=timezone.utc).timestamp())*1000
GRID = tuple(range(FIRST, FIRST+240*T, T))
TERMS = (30, 45, 60)
LAST = GRID[-1]+70*60000
EPS = 1e-8
MODELS = ('c1', 'q1', 'original')


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def load(path):
    raw = path.read_bytes()
    return json.loads(gzip.decompress(raw) if path.suffix == '.gz' else raw)


def sign(v):
    return int(v > 0)-int(v < 0)


def near(x, y):
    return math.isclose(x, y, rel_tol=0, abs_tol=EPS)


def git(work, *args):
    return subprocess.check_output(['git', '-C', str(work), *args], text=True, timeout=60).strip()


def check_chain(work, summary, partial=False):
    """Pin one immutable commit, verify parents, blobs, batch partition and receipt attribution."""
    stream = work/'stream'
    tip = summary['tip']
    require(summary['root'] == ROOT and summary['lock'] == LOCK and
            summary['slots'] == len(GRID) and (summary['first'], summary['last']) == (GRID[0], GRID[-1])
            and len(tip) == 40 and all(c in '0123456789abcdef' for c in tip), 'wrong evidence window')
    require(git(work,'rev-parse','--show-prefix') == PREFIX and
            git(work,'branch','--show-current') == REF and
            git(work,'rev-parse','--is-shallow-repository') == 'false' and
            git(work,'remote','get-url','--all','origin') == URL and
            git(work,'remote','get-url','--push','--all','origin') == URL and
            sha256((work/'OBSERVE.sha256').read_bytes()).hexdigest() == LOCK, 'wrong checkout')
    if not partial:
        require(git(work,'rev-parse','HEAD') == tip and not git(work,'status','--porcelain'),
                'final evidence checkout is not clean at reviewed tip')
    commits = git(work,'rev-list','--reverse','--parents',ROOT+'..'+tip).splitlines()
    require(commits and (partial or len(commits) >= 2), 'no proof history')
    previous = ROOT
    for c in commits:
        child, parent = c.split()
        require(parent == previous, 'disconnected proof chain')
        previous = child
    require(previous == tip, 'tip mismatch')
    paths = set()
    for row in git(work,'ls-tree','-r',tip,'--','stream').splitlines():
        meta, relative = row.split('\t')
        mode, kind, digest = meta.split()
        file = work/relative
        require(mode == '100644' and kind == 'blob' and not file.is_symlink()
                and file.resolve().is_relative_to(stream.resolve()), 'unexpected proof path')
        buf = file.read_bytes()
        require(sha1(('blob '+str(len(buf))+'\0').encode()+buf).hexdigest() == digest,
                'changed proof file '+relative)
        paths.add(relative)
    closure = None if partial else load(stream/'closed.json')
    batches = commits if partial else commits[:-1]
    if closure:
        require(closure['batches'] == len(batches) and closure['issued'] == summary['observed']
                and (closure['root'],closure['lock']) == (ROOT,LOCK)
                and (closure['first'],closure['last'],closure['slots']) == (GRID[0],GRID[-1],240)
                and closure['closed'] >= GRID[-1] and
                (not closure['missing_results'] or closure['closed'] >= LAST), 'closure mismatch')
    prior = dict(commit=ROOT)
    items, receipts, ids = {}, [], set()
    for i, c in enumerate(batches, 1):
        head, parent = c.split()
        batch = load(stream/'batches'/f'{i:03}.json')
        ack = load(stream/'acks'/f'{i:03}.json')
        require(batch['prior'] == prior and batch['batch'] == i == ack['batch'] and
                parent == prior['commit'] and head == ack['commit'] and batch['lock'] == LOCK,
                'receipt mismatch')
        ts = ack.get('activity_ms')
        event = ack.get('activity_id')
        if ts is not None:
            require(ts % 1000 == 0 and ack['git_ms'] <= ts+1000 <= ack['http_date_ms']+2000
                    and type(event) is int and event > 0 and event not in ids, 'activity time')
            ids.add(event)
        prior = ack
        slots = batch['slots']
        require(1 <= len(slots) <= 5, 'unexpected batch length')
        for ix, slot in enumerate(slots):
            t = slot['t']
            require(t == GRID[len(items)], 'duplicate or out-of-order slot')
            end = ix+1 == len(slots)
            plan = any(slot.get(k) for k in MODELS)
            require(end == (ix == 4 or t == GRID[-1] or plan), 'batch cut does not match plan')
            issue = stream/'issues'/f'{t}.json.gz'
            if slot.get('missing'):
                require(not issue.exists() and ack['git_ms']+999 >= t+90000, 'premature missing')
            else:
                require(sha256(issue.read_bytes()).hexdigest() == slot['sha256']
                        and slot['issued'] <= ack['git_ms']+999 and
                        (ts is None or slot['issued'] <= ts+999), 'bad issue or push')
            items[t] = (slot, ack)
        receipts.append(dict(batch=i,commit=head,event=event,push=ts,
                             first=slots[0]['t'],last=slots[-1]['t'],n=len(slots)))
    if not partial:
        require(tuple(items) == GRID and closure['missing_issues'] ==
                [t for t,(s,_) in items.items() if s.get('missing')], 'issue gaps')
        require(paths == {str(path.relative_to(work)) for path in stream.rglob('*') if path.is_file()},
                'unknown proof file')
    return items, receipts, closure


def guard(record):
    """Recover the published G2 side and the ordinal from the individual heads."""
    d = record['decision']
    bars = record['bars']
    close = bars[-1][4]
    guard = d['guard']
    vol = sum((b[2]-b[3])/b[4] for b in bars[-12:])*10000/12
    limit = max(15,min(45,math.floor(vol*10+.5)/10))
    require(near(limit,guard['limitBp']), 'range threshold')
    changes = [(close / bars[-1-n][4]-1)*10000 for n in (1,3,12)]
    quoted = (record['q']['price']/close-1)*10000
    out = []
    for i,h in enumerate(TERMS):
        side = sign(guard['local']['scores'][i])
        alt = sign(guard['d6']['scores'][i])
        d1 = d['d1'][i]
        l,q,w = (side*x <= -limit+EPS for x in changes)
        reason = ('split' if not side else 'quote' if side*quoted <= -limit+EPS else
                  'trend' if l or (q and w) else 'agree' if side in (d1,alt) else 'split')
        direction = side if reason == 'agree' else 0
        require(reason == guard['reasons'][i] and direction == guard['shown'][i], 'side veto')
        score = d['c1']['scores'][i]
        rank = d['c1']['levels'][i]
        group = ('quiet' if not direction else 'split' if direction*score <= 0 else
                 'select' if rank >= 3 else 'aligned' if rank == 2 else 'weak')
        require(rank in range(5) and group == d['c1']['groups'][i], 'group mismatch')
        out.append(dict(h=h,g2=direction,reason=reason,level=rank,group=group,
                        d1=d1,c1=sign(score),reverse=-sign(changes[-1])))
    return limit, out


def fee(side, entry, exit_price, cost=7):
    # Algebraically independent formulation, charge both actual notionals.
    return (10000*side-cost)*(exit_price/entry) - (10000*side+cost)


def binding(record, key):
    d = record['decision'][key]
    p, side, b = d['plan'], d['side'], record['bars'][-3:]
    ref = b[-1][4]
    edge = min(side*row[3 if side > 0 else 2] for row in b)
    risk = min(max(side*ref-edge,.0015*ref),.0045*ref)
    stop = ref-side*risk
    t = record['t']
    require(p['side'] == side and side in (-1,1) and p['reference'] == ref
            and near(stop,p['stop']) and near(ref*.9985,p['lower']) and near(ref*1.0015,p['upper'])
            and p['entry_open_ms'] == t+T and p['deadline_ms'] == t+12*T, 'plan levels')
    if key in ('c1','q1'):
        require(side == record['decision']['guard']['shown'][0], 'unconfirmed plan')
    if key == 'c1':
        require(d['reason'] == 'admitted' and d['levels'][0] == 4 and d['scores'][1]*side > 0
                and d['groups'][0] == 'select' and 1 <= d['used'] <= 3,'ineligible C1')
    return dict(t=t,model=key,side=side,reference=ref,lower=p['lower'],upper=p['upper'],stop=p['stop'],
                open_at=t+T,deadline=t+12*T,price=record['q']['price'])


def path_result(line, limit, opening, bars):
    """Fixed T+5 fill rules, preserving gap exits and uncertainty about same-candle order."""
    s,stop,ref = line['side'],line['stop'],line['reference']
    require(len(bars) == 12 and all(b[0] == line['t']+(i+1)*T for i,b in enumerate(bars)), 'bar count')
    if not near(opening, bars[1][1]):
        return dict(status='opening_mismatch',opening=opening)
    worst = bars[0][3 if s == 1 else 2]
    if s*(worst-stop) <= EPS:
        reason='wait_stop'
    elif s*(opening-stop) <= EPS:
        reason='open_stop'
    elif line['model'] != 'original' and s*(worst/line['price']-1)*10000 <= -limit+EPS:
        reason='guard_touch'
    elif abs(opening-ref) > ref*.0015+EPS:
        reason='deviation'
    else:
        reason=None
    if reason:
        return dict(status=reason,opening=opening)
    target = opening*(1+s*.0045)
    exit_px, end, why = bars[-1][4],60,'expiry'
    for i,(_,o,hi,lo,*_) in enumerate(bars[1:],1):
        start = opening if i==1 else o
        adverse,good = (lo,hi) if s==1 else (hi,lo)
        tests = [(s*(start-stop)<=EPS,start,'gap_stop',5*i),
                 (s*(start-target)>=-EPS,target,'gap_target',5*i),
                 (s*(adverse-stop)<=EPS,stop,'stop',5*(i+1)),
                 (s*(good-target)>=-EPS,target,'target',5*(i+1))]
        hit=next((x for x in tests if x[0]),None)
        if hit:
            _,exit_px,why,end = hit
            break
    net = fee(s,opening,exit_px)
    return dict(status='filled',opening=opening,exit=exit_px,exit_minutes=end,reason=why,
                target=target,first_target=why in ('target','gap_target'),
                hit30=s*(bars[6][4]-opening)>0,gross=fee(s,opening,exit_px,0),net=net,
                stress=fee(s,opening,exit_px,15),net_win=net>0)


def linked(record, expected, due, trades):
    """Check the real boundary trade. Ties are valid timestamps, but never valid hits."""
    p=expected['trade']
    require(expected['t']==record['t'] and expected['due']==due and
            record['q']['trade_id'] < p['trade_id'] == p['previous_trade_id']+1 and
            record['q']['t']<=p['previous_t']<due<=p['t']<=due+15000 and
            p['t']<=p['received']<=expected['verified'] and p['price']>0,'bad settlement')
    for ident,at in [(p['trade_id'],p['t']),(p['previous_trade_id'],p['previous_t'])]:
        require(trades.setdefault(ident,at)==at,'trade clock conflict')
    return p


def eq(expected, actual, prefix=''):
    """Compare native values, or their CSV encodings, without treating 0 or False as empty."""
    for k,v in expected.items():
        z=actual.get(k)
        key=f'{prefix} {k}: {v} != {z}'
        if v is None:
            require(z is None or z=='',key)
        elif isinstance(v,float):
            require(near(v,float(z)),key)
        else:
            require(str(v)==str(z),key)


def bar_set(ref, rows, start):
    for i,b in enumerate(rows):
        t,o,hi,lo,c,v=b
        require(t==start+i*T and lo<=min(o,c)<=max(o,c)<=hi and lo>0 and v>0 and
                ref.setdefault(t,tuple(b))==tuple(b),'inconsistent OHLC'+str(t))


def direction_report(rows):
    """Aggregate after time selection. Pending or unproven results never enter hit rates."""
    out={}
    for key in ('d1','c1','g2','select','weak','aligned','split','other','quiet'):
        calls=[r for r in rows if key in ('d1','c1') or (key=='g2' and r['g2']) or
               (key=='other' and r['g2'] and r['group']!='select') or key==r['group']]
        resolved=[r for r in calls if r['truth'] is not None]
        field=key if key in ('d1','c1') else 'g2'
        hits=None if key=='quiet' else sum(r[field]*r['truth']>0 for r in resolved)
        info=dict(hits=hits,calls=len(calls),n=len(resolved),
                  up=sum(r[field]>0 for r in resolved),down=sum(r[field]<0 for r in resolved),
                  up_hits=sum(r[field]==r['truth']==1 for r in resolved),
                  down_hits=sum(r[field]==r['truth']==-1 for r in resolved),
                  same_d1=sum(r['d1']*r['truth']>0 for r in resolved),
                  reverse_hits=sum(r['reverse']*r['truth']>0 for r in resolved),
                  rising=sum(r['truth']>0 for r in resolved),falling=sum(r['truth']<0 for r in resolved))
        out[key]=info
    return out


def costs(net):
    n=len(net)
    pos=math.fsum(x for x in net if x>0)
    loss=-math.fsum(x for x in net if x<0)
    return dict(n=n,wins=sum(x>0 for x in net),mean=math.fsum(net)/n if n else None,
                pf=pos/loss if loss else None)


def plan_report(rows):
    measures={}
    for key in MODELS:
        plans=[s for s in rows if s['model']==key]
        funded=[s for s in plans if s['status']=='filled']
        measures[key]=dict(n=len(plans),status=dict(Counter(s['status'] for s in plans)),
                           hit30=sum(s['hit30'] for s in funded),
                           target=sum(s['first_target'] for s in funded),
                           **{k:costs([p[k] for p in funded]) for k in ('gross','net','stress')})
    return measures


def audit(work, reviewed, partial=False):
    stream=work/'stream'
    summary=load(reviewed/'summary.json')
    index, receipts, closure=check_chain(work,summary,partial)
    with (reviewed/'directions.csv').open() as f:
        rows=list(csv.DictReader(f))
    export={(int(r['t']),int(r['h'])):r for r in rows}
    require(len(export)==len(rows)==3*summary['observed'],'incomplete directions export')
    with (reviewed/'plans.csv').open() as f:
        plan_csv=list(csv.DictReader(f))
    require(len(plan_csv)==len(summary['plans']),'plan export')
    timeline=[]
    results={h:[] for h in TERMS}
    bars, times, tape = {}, {}, {}
    counts=Counter()
    plans=[]
    missing=[]
    last_t=last_id=0
    for t,(slot,ack) in index.items():
        batch=ack['batch']
        item=dict(t=t,batch=batch)
        timeline.append(item)
        if slot.get('missing'):
            counts['missing']+=1
            item['missing']=True
            continue
        r=load(stream/'issues'/f'{t}.json.gz')
        d=r['decision']
        q=r['q']
        ref=r['bars'][-1][4]
        issued=r['issued']
        trade=q['trade_id']
        series=[t+5000,r['started'],*r['pages'],r['before_quote'],q['receivedAt'],issued]
        require(r['venue']==q['venue']=='okx' and r['symbol']=='BTC-USDT-SWAP' and r['lock']==LOCK
                and r['t']==t and t<=r['clock_before']<=r['clock']<t+T and series==sorted(series)
                and t<=q['t']<=q['receivedAt']<=issued<=q['t']+5000 and issued<t+90000
                and ref>0 and q['price']>0 and trade>last_id and last_t<q['t'], 'bad quote time')
        last_id=trade
        last_t=q['t']
        require(times.setdefault(trade,q['t'])==q['t'],'bad trade time')
        tape[trade]=(q['t'],q['price'])
        require(len(r['bars'])==1152,'missing historical inputs')
        bar_set(bars,r['bars'],t-1151*T)
        limit,calls=guard(r)
        eq(dict(t=t,issued=issued,price=q['price'],trade_id=trade,g2=d['guard']['shown'],
                groups=d['c1']['groups'],d1=d['d1'],**{k:d[k]['side'] for k in MODELS}),slot,'publication')
        push=ack.get('activity_ms')
        before=push is not None and push+999<t+T
        timely=push is not None and push+999<issued+30*60000
        counts.update(dict(observed=1,before_open=int(before),timely=int(timely)))
        item.update(issued=issued,ref=ref,price=q['price'],quoted=q['t'],trade=trade,limit=limit,
                    timely=timely,before=before,tag=d['c1']['reason'],calls=[])
        def outcome(kind, due):
            path=stream/'results'/f'{t}-{kind}.json'
            if not path.exists():
                missing.append([t,kind])
                return None
            record=load(path)
            require(record['t']==t and record['due']==due and record['kind']==kind and
                    record['verified']>=due,'outcome clock')
            if kind in ('open','path'):
                require(len(record['bars'])==(1 if kind=='open' else 12),'missing path')
                bar_set(bars,record['bars'],t+T)
            if kind!='path':
                p=linked(r,record,due,times)
                require(tape.setdefault(p['trade_id'],(p['t'],p['price']))==(p['t'],p['price']),
                        'one trade, different prices')
            return record
        for call in calls:
            h=call['h']
            due=issued+h*60000
            info=outcome(str(h),due)
            actual=info['trade'] if info else {}
            truth=sign(actual['price']-q['price']) if actual and timely else None
            line=dict(**call,t=t,issued=issued,due=due,price=q['price'],trade_id=trade,
                      batch=batch,push=push,commit=ack['commit'],before_open=before,in_time=timely,
                      end=actual.get('t'),end_id=actual.get('trade_id'),end_price=actual.get('price'),
                      truth=truth)
            eq(line,export[t,h],f'direction {t}-{h}')
            results[h].append(line)
            item['calls'].append(dict(**call,due=due,end=line['end'],end_id=line['end_id'],
                                      end_price=line['end_price'],truth=truth))
        candidates=[key for key in MODELS if d[key]['side']]
        if candidates:
            opening=outcome('open',t+T)
            path=outcome('path',t+12*T)
            for key in candidates:
                plan=binding(r,key)
                if not before:
                    expected=dict(status='unproven')
                elif not (opening and path):
                    expected=dict(status='missing')
                else:
                    expected=path_result(plan,limit,opening['trade']['price'],path['bars'])
                plan.update(expected)
                k=len(plans)
                eq(plan,summary['plans'][k],'plan')
                eq(plan,plan_csv[k],'plan csv')
                plans.append(plan)
    require([times[k] for k in sorted(times)]==sorted(times.values()),'trade id reversal')
    covered=0
    for ts,px in tape.values():
        active=(ts//T+1)*T
        if active in bars:
            low,high=bars[active][3],bars[active][2]
            require(low<=px<=high,'trade outside candle '+str(ts))
            covered+=1
    require(counts['observed']==summary['published'] and counts['timely']==summary['timely']
            and counts['before_open']==summary['before_open'],'timing totals')
    if not partial:
        require(len(timeline)==len(GRID) and len(plans)==len(plan_csv) and
                len(rows)==3*counts['observed'] and sorted(missing)==sorted(closure['missing_results']),
                'unexpected omission')
    comparisons={}
    for h,rows_ in results.items():
        available=summary['directions'][str(h)]
        sets={'all':rows_,'grid':[r for r in rows_ if (r['t']-FIRST)%(60000*h)==0]}
        next_free=0
        subsets=[]
        for row in rows_:
            if row['issued']>=next_free:
                next_free=row['due']
                subsets.append(row)
        sets['nonoverlap']=subsets
        detail={}
        for name,subset in sets.items():
            stats=direction_report(subset)
            saved=available[name]
            if not partial or summary['observed']==summary['published']:
                require(len(subset)==saved['observations'] and
                        sum(r['truth'] is not None for r in subset)==saved['settled'], 'sample denominators')
                for key,values in stats.items():
                    eq(values,saved[key],name+' '+key)
            extras={}
            for grp in ('select','g2'):
                chosen=[r for r in subset if r['g2'] and r['truth'] is not None and
                        (grp=='g2' or r['group']=='select')]
                net=[fee(r['g2'],r['price'],r['end_price']) for r in chosen]
                extras[grp]=dict(**costs(net),flat=sum(r['truth']==0 for r in chosen),
                                 same_g2=sum(r['g2']*r['truth']>0 for r in chosen))
            detail[name]=extras
        comparisons[h]=detail
    return dict(partial=partial,root=ROOT,tip=summary['tip'],time=dict(counts),quotes=len(tape),
                checked_ohlc=covered,candles=len(bars),batches=receipts,observations=timeline,
                plans=plans,entries=plan_report(plans),directions=comparisons)


def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument('source',type=Path,help='frozen evidence checkout, confidence directory')
    p.add_argument('reviewed',type=Path,help='verified stream_check export')
    p.add_argument('output',type=Path)
    p.add_argument('--partial',action='store_true',help='discard incomplete unpublished batches')
    a=p.parse_args()
    doc=audit(a.source.resolve(),a.reviewed.resolve(),a.partial)
    with a.output.open('x') as f:
        f.write(json.dumps(doc,sort_keys=True,separators=(',',':'),allow_nan=False)+'\n')
    print(doc['time'],len(doc['plans']),'plans',doc['checked_ohlc'],'of',doc['quotes'],'prices matched to bars')


if __name__=='__main__':
    main()
