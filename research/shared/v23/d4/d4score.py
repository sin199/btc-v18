"""Read D4 originals and adjacent real trades. This module cannot issue a forecast."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path

import study as s
from study import d1, ledger, model, np, observe, require, SLOTS, H, MODELS
import certify

ROOT = '4ba414b2350f33deaddfbb4f992f4c03b422c90b'
BRANCH = 'research/v23-d4-ledger-5432a04'
CONTROLS = ('d1','d2','d3','up','down','trend','fade')
ALL = ('d4',)+CONTROLS
STATES = ('upcoming','missed','pending','missing','verified')
DAYS = 14
SEED = 23048
DRAW = 10000


def published(folder,receipts,complete):
    """First committed bytes, parent chain, batch membership, remote readback and HTTP time."""
    if receipts is None or (receipts.is_dir() and not list(receipts.glob('*.json'))):
        require(not complete,'missing final publication evidence')
        return {}
    acks = certify.load_receipts(receipts)
    pins = certify.verify(folder,acks,complete,study=s,root=ROOT,keys=MODELS)
    for a in acks:
        f = folder/'batches'/f"{a['batch']:03}.json"
        for item in json.loads(f.read_text())['forecasts']:
            if not item.get('missing'):
                src = s.source_path(folder,item['bar'])
                require(item['strong']==json.loads(src.read_text())['d4']['strong'],'wrong score band')
    return {r['bar']:r for r in pins}


def sign(z):
    return int(z>0)-int(z<0)


def outcome(row,side):
    trend = row['trend']
    row.update(state='verified',actual=side,
               regime=('flat_end' if not side else 'flat_hour' if not trend else
                       'continuation' if trend==side else 'reversal'))
    for k in ALL:
        # Ties are misses. The two trend baselines get no credit for a flat reference.
        row['hit_'+k] = int(side*row[k]>0)


def read_issue(folder,r,pin,asof):
    t,q = r['bar'],r['quote']
    i = SLOTS.index(t)
    src = s.source_path(folder,t)
    digest = d1.digest(src)
    trend = sign(r['bars'][-1][4]-r['bars'][-13][4])
    published = before = False
    if pin:
        require(pin['status']=='issued' and pin['sha256']==digest and pin['issued']==r['issued'],
                'wrong published original')
        published = pin['confirmed']<=asof
        before = published and pin.get('http_date') is not None and pin['http_date']<=asof and all(
            pin[key]==1 for key in ('before_git','before_readback','before_http'))
    for j,h in enumerate(H):
        due = ledger.due(r,h)
        row = dict(slot=i+1,day=i//model.DAY+1,bar=t,horizon=h,issued=r['issued'],due=due,
                   sha256=digest,requested=r['requested'],received=q['received'],start_id=q['trade_id'],
                   start_t=q['t'],price=r['price'],lag_ms=r['issued']-t,quote_age_ms=r['issued']-q['t'],
                   feed_last=max(r['source']['received'].values()),taker_at=r['source']['received']['taker'],
                   state='missing' if asof>due+observe.GRACE else 'pending',up=1,down=-1,
                   trend=trend,fade=-trend,reference=r['d4']['reference'],
                   score=r['d4']['continuation_logits'][j],strong=r['d4']['strong'][j],
                   published=published,before_30=before)
        if published:
            row.update(batch=pin['batch'],commit=pin['commit'],committed=pin['committed'],
                       confirmed=pin['confirmed'],http_date=pin['http_date'],
                       readback_lead_ms=pin['lead_ms'])
        for k in MODELS:
            row[k]=r[k]['directions'][j]
        p=ledger.answer_path(folder,r,h)
        if p.is_file():
            a=json.loads(p.read_text())
            proof=ledger.verify_answer(folder,r,h,a)
            if proof['cross_received']<=asof:
                row.update(previous_id=proof['previous_trade_id'],previous_t=proof['previous_t'],
                           previous_price=proof['previous_price'],end_id=proof['trade_id'],
                           end_t=proof['t'],end_price=proof['price'],end_delay_ms=proof['t']-due,
                           checked=proof['cross_received'],received_at_expiry=proof['received'])
                outcome(row,sign(proof['price']-q['price']))
        yield row


def collect(folder,asof,pins=None,replay=False):
    require(folder.is_dir() and asof<=observe.now(),'no ledger or future cutoff')
    pins=pins or {}
    found={}
    # Only flag actual orphans present at the start. Concurrent writes may complete later.
    stray=set((folder/'answers').glob('*.json'))
    for r in s.originals(folder,s.models() if replay else None):
        for h in H:
            stray.discard(ledger.answer_path(folder,r,h))
        if r['issued']<=asof:
            t=r['bar']
            require(t not in found,'duplicate observation')
            found[t]=list(read_issue(folder,r,pins.get(t),asof))
    require(not stray,'orphaned answers')
    result=[]
    for i,t in enumerate(SLOTS):
        if t in found:
            result.extend(found[t])
            continue
        state='missed' if asof>=t+observe.WINDOW else 'upcoming'
        require(t not in pins or pins[t]['status']=='missed' or pins[t]['issued']>asof,
                'missing published record')
        for h in H:
            result.append(dict(slot=i+1,day=i//model.DAY+1,bar=t,horizon=h,state=state))
    return result


def ratio(n,d):
    return n/d if d else None


def fraction(a,k='d4'):
    n=len(a)
    hits=sum(r['hit_'+k] for r in a)
    return dict(correct=hits,n=n,accuracy=ratio(hits,n))


def group(rows):
    counts=Counter(r['state'] for r in rows)
    require(set(counts)<=set(STATES),'unexpected record state')
    signed=[r for r in rows if 'issued' in r]
    a=[r for r in rows if r['state']=='verified']
    strong=[r for r in a if r['strong']]
    n=len(a)
    only=sum(r['strong'] for r in signed)
    fields={k:counts[k] for k in STATES}
    fields.update(issued=len(signed),published=sum(r.get('published',False) for r in signed),
                  early=sum(r.get('before_30',False) for r in signed),
                  signed_coverage=ratio(len(signed),len(signed)+counts['missed']),
                  verified_coverage=ratio(n,n+counts['missing']),
                  strong_issued=only,strong_share=ratio(only,len(signed)),strong_verified_share=ratio(len(strong),n),
                  strong=fraction(strong),strong_controls={k:fraction(strong,k) for k in CONTROLS},
                  strong_up=sum(r['d4']==1 for r in strong),strong_down=sum(r['d4']==-1 for r in strong),
                  called_up=sum(r['d4']==1 for r in signed),called_down=sum(r['d4']==-1 for r in signed),
                  scored_up=sum(r['d4']==1 for r in a),scored_down=sum(r['d4']==-1 for r in a),
                  flat=sum(r['actual']==0 for r in a),flat_reference=sum(r['trend']==0 for r in a),
                  up_recall=fraction([r for r in a if r['actual']==1]),
                  down_recall=fraction([r for r in a if r['actual']==-1]),
                  up_precision=fraction([r for r in a if r['d4']==1]),
                  down_precision=fraction([r for r in a if r['d4']==-1]))
    for k in ALL:
        fields[k]=fraction(a,k)
    top=max(fields[k]['correct'] for k in CONTROLS)
    fields['best']=[k for k in CONTROLS if fields[k]['correct']==top] if n else []
    fields['gain']=fields['d4']['correct']-top
    fields['gain_rate']=ratio(fields['gain'],n)
    fields['changes']={}
    for k in MODELS[:3]:
        fields['changes'][k]=dict(
            switched=sum(r[k]!=r['d4'] for r in a),
            rescued=sum(r['hit_d4']>r['hit_'+k] for r in a),
            broken=sum(r['hit_d4']<r['hit_'+k] for r in a))
    fields['disagreement']={k:fraction([r for r in a if r['d2']!=r['d3']],k) for k in MODELS}
    fields['regime']={kind:{k:fraction([r for r in a if r['regime']==kind],k) for k in MODELS}
                      for kind in ('continuation','reversal','flat_hour','flat_end')}
    return fields


def block_interval(days):
    """Keep all paired outcomes in a day together. Choose the top rival in each draw."""
    require(len(days)==DAYS,'day count')
    raw=np.asarray([[d['verified']]+[d[k]['correct'] for k in ALL] for d in days],dtype=np.int64)
    if not raw[:,0].sum():
        return None
    draws=np.random.default_rng(SEED).integers(DAYS,size=(DRAW,DAYS))
    totals=raw[draws].sum(axis=1)
    if (totals[:,0]==0).any():
        return None
    diff=(totals[:,1]-totals[:,2:].max(axis=1))/totals[:,0]
    return np.quantile(diff,[.025,.975]).tolist()


def report(rows,finished=False):
    require(len(rows)==len(SLOTS)*len(H),'incomplete grid')
    output={}
    for h in H:
        window=[r for r in rows if r['horizon']==h]
        require([r['bar'] for r in window]==list(SLOTS),'wrong grid')
        next_allowed=0
        for i,r in enumerate(window):
            require(r['slot']==i+1 and r['day']==i//model.DAY+1,'wrong order')
            r['spaced']=False
            if 'issued' in r:
                require(r['due']==r['issued']+h*60000,'expiry time')
                if r['issued']>=next_allowed:
                    r['spaced']=True
                    next_allowed=r['due']+observe.GRACE
        q=group(window)
        output[str(h)]=q
        q['strict']=group([r for r in window if r.get('before_30')])
        q['spaced']=group([r for r in window if r['spaced']])
        q['days']=[group(window[i:i+model.DAY]) for i in range(0,len(window),model.DAY)]
        if not finished:
            continue
        require(not q['pending'] and not q['upcoming'] and q['issued']==q['published'],
                'final decision requires a fully accounted window')
        q['interval']=block_interval(q['days'])
        q['criteria']=dict(
            issued=(q['signed_coverage'] or 0)>=.95,verified=(q['verified_coverage'] or 0)>=.95,
            target=(q['d4']['accuracy'] or 0)>=.60,up=(q['up_recall']['accuracy'] or 0)>.50,
            down=(q['down_recall']['accuracy'] or 0)>.50,
            ahead=q['gain']>0,stronger_lower_bound=bool(q['interval'] and q['interval'][0]>0),
            strict_ahead=q['strict']['gain']>0,spaced_ahead=q['spaced']['gain']>0)
        q['worthy_of_replication']=all(q['criteria'].values())
        q['strong_reaches_target']=(q['strong']['accuracy'] or 0)>=.70
    return output


def save_csv(path,records):
    keys=list(dict.fromkeys(k for r in records for k in r))
    with path.open('x',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=keys,lineterminator='\n')
        w.writeheader()
        w.writerows(records)


def run(folder,receipts=None,out=None,replay=False,asof=None):
    asof=observe.now() if asof is None else asof
    finished=asof>=s.END
    pins=published(folder,receipts,finished)
    rows=collect(folder,asof,pins,replay)
    summary=report(rows,finished)
    if out is not None:
        out.mkdir(parents=True,exist_ok=False)
        save_csv(out/'comparison.csv',rows)
        save_csv(out/'publication.csv',list(pins.values()))
        payload=dict(asof=asof,finished=finished,lock=s.frozen(),results=summary)
        (out/'summary.json').write_text(json.dumps(payload,indent=2,allow_nan=False)+'\n')
    for h,q in summary.items():
        print(h,'issued',q['issued'],'verified',q['verified'],'missing',q['missing'],
              'pending',q['pending'],'missed',q['missed'],'D1-4',*[q[k]['correct'] for k in MODELS],
              'up/down',q['up']['correct'],q['down']['correct'],'strong',q['strong']['correct'],
              '/',q['strong']['n'],'early',q['strict']['verified'],'spaced',q['spaced']['verified'])
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('--receipts',type=Path,help='directory or JSON array of remote confirmations')
    p.add_argument('--asof',type=int,help='UTC cutoff in ms, never later than the current time')
    p.add_argument('--out',type=Path)
    p.add_argument('--replay',action='store_true',help='also recompute and compare archived scores')
    args=p.parse_args()
    run(args.folder,args.receipts,args.out,args.replay,args.asof)
