"""Same D3 clock for all three decisions. Results always come from stored records."""
import argparse
import csv
import json
from pathlib import Path
from collections import Counter

import follow
from follow import d1, ledger, np, observe, require, SLOTS
import score

MODELS = ('d1','d2','d3')
BLOCKS = (len(SLOTS)+score.BLOCK-1)//score.BLOCK
HORIZONS = ledger.HORIZONS


def collect(source, folder, replay=False):
    require((folder/'issues').is_dir(), 'missing D3 originals')
    signed = {r['bar']:r for r in follow.originals(source,folder,
                                                follow.models() if replay else None)}
    wanted = {ledger.answer_path(folder,r,h) for r in signed.values() for h in HORIZONS}
    require(set((folder/'answers').glob('*.json')) <= wanted, 'orphaned D3 answer')
    cutoff = observe.now()
    data = []
    for i,bar in enumerate(SLOTS):
        r = signed.get(bar)
        if r:
            src, digest = follow.parent(source,bar,r['issued'])
            require(digest == r['source_sha256'], 'changed D2 input')
            col = src['columns'].index('close')
            delta = src['bars'][-1][col] - src['bars'][-13][col]
            sha = d1.digest(follow.path(folder,bar))
        for j,h in enumerate(HORIZONS):
            out = dict(slot=i+1, parent_slot=i+51, bar=bar, block=i//score.BLOCK+1, horizon=h)
            data.append(out)
            if not r:
                out['state'] = 'missed' if cutoff >= bar+observe.WINDOW else 'upcoming'
                continue
            due, q, v = ledger.due(r,h), r['quote'], r['d3']
            out.update(issued=r['issued'], sha256=sha, parent_issued=src['issued'],
                       parent_sha256=digest, parent_price=src['price'], requested=r['requested'],
                       received=q['received'], price=r['price'], start_t=q['t'], start_id=q['trade_id'],
                       quote_age_ms=r['issued']-q['t'], since_parent_ms=r['issued']-src['issued'],
                       trend=int(np.sign(delta)), recent=v['hours'][0], previous=v['hours'][1],
                       base=v['base'][j], removed=v['removed'][j], added=v['added'][j],
                       logit=v['logits'][j], due=due)
            for k in MODELS:
                out[k] = r[k]['directions'][j]
            dest = ledger.answer_path(folder,r,h)
            out['state'] = 'missing' if cutoff>due+observe.GRACE else 'pending'
            if not dest.exists():
                continue
            proof = ledger.verify_answer(folder,r,h,json.loads(dest.read_text()))
            if proof['cross_received'] > cutoff:
                continue
            actual = int(np.sign(proof['price']-r['price']))
            out.update(state='verified',actual=actual,previous_id=proof['previous_trade_id'],
                       previous_t=proof['previous_t'], previous_price=proof['previous_price'],
                       end_id=proof['trade_id'], end_t=proof['t'], end_price=proof['price'],
                       checked=proof['cross_received'], end_delay_ms=proof['t']-due)
            for k in MODELS:
                out['hit_'+k] = int(out[k]*actual>0)
    return data


def summarize(rows):
    count = Counter(r['state'] for r in rows)
    stats = {k:count[k] for k in ('verified','pending','missing','missed','upcoming')}
    require(sum(stats.values()) == len(rows), 'inconsistent states')
    issued = [r for r in rows if 'issued' in r]
    known = [r for r in rows if r['state']=='verified']
    n = len(known)
    stats.update(slots=len(rows), issued=len(issued),
                 up=sum(r['actual']==1 for r in known), down=sum(r['actual']==-1 for r in known),
                 flat=sum(r['actual']==0 for r in known),
                 trend_hits=sum(r['actual']*r['trend']>0 for r in known),
                 fade_hits=sum(r['actual']*r['trend']<0 for r in known))
    for k in MODELS:
        hit = sum(r['hit_'+k] for r in known)
        d = dict(correct=hit,accuracy=score.pct(hit,n), worst=score.pct(hit,len(rows)),
                 best=score.pct(hit+len(rows)-n,len(rows)))
        for side,label in ((1,'up'),(-1,'down')):
            right = sum(r['actual']==r[k]==side for r in known)
            pred = sum(r[k]==side for r in known)
            d.update({label+'_issued':sum(r[k]==side for r in issued),
                      label+'_verified':pred,label+'_correct':right,
                      label+'_recall':score.pct(right,stats[label]),
                      label+'_precision':score.pct(right,pred)})
        require(d['up_correct']+d['down_correct']==hit, 'D3 side count')
        stats[k] = d
    changed = [r for r in known if r['d3']!=r['d2']]
    gain = sum(r['hit_d3'] for r in changed)
    loss = sum(r['hit_d2'] for r in changed)
    require(stats['d3']['correct']-stats['d2']['correct']==gain-loss,'D3 switch count')
    stats.update(changed=len(changed),rescued=gain,broken=loss,
                 changed_flat=len(changed)-gain-loss,lift=score.pct(gain-loss,n))
    return stats


def intervals(rows):
    """Nine fixed blocks, including the final 22 slots. Same draw for every paired arm."""
    a = np.zeros((BLOCKS,4),np.int64)
    for r in rows:
        if r['state']=='verified':
            a[r['block']-1] += [1, r['hit_d1'], r['hit_d2'],r['hit_d3']]
    ids = np.random.default_rng(score.SEED).integers(0,BLOCKS,size=(score.RESAMPLES,BLOCKS))
    counts = a[ids].sum(axis=1)
    n, one, two, three = counts[counts[:,0]>0].T
    if not len(n):
        return dict(draws=0)
    def ci(x):
        return np.quantile(x/n,[.025,.975]).tolist()
    return dict(draws=len(n),d1=ci(one),d2=ci(two),d3=ci(three),lift=ci(three-two))


def report(data, finished):
    result = {}
    for h in HORIZONS:
        rows = [r for r in data if r['horizon']==h]
        require([r['slot'] for r in rows]==list(range(1,len(SLOTS)+1)), 'slot order')
        chosen = score.subset(rows)
        keep = {r['slot'] for r in chosen}
        for r in rows:
            r['spaced'] = int(r['slot'] in keep)
        s = summarize(rows)
        s['spaced'] = summarize(chosen)
        s['by_hour'] = {label:summarize([r for r in rows if r.get('trend')==sign])
                        for sign,label in ((1,'up'),(-1,'down'),(0,'flat'))}
        if finished:
            require(not (s['upcoming'] or s['pending']), 'unfinished D3 window')
            s['intervals'] = intervals(rows)
            if h==60:
                best = max(s['d1']['correct'],s['d2']['correct'],s['up'],s['down'],
                           s['trend_hits'],s['fade_hits'])
                s['improvement'] = bool(s['verified'] and s['d3']['correct']>best
                                        and s['intervals']['lift'][0]>0)
        result[str(h)] = s
    return result


def csv_save(path,rows):
    fields = list(dict.fromkeys(k for row in rows for k in row))
    with path.open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=fields,lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def save(out, data, result):
    out.mkdir(parents=True,exist_ok=False)
    (out/'summary.json').write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    csv_save(out/'paired.csv',data)
    blocks = []
    for h in HORIZONS:
        for b in range(1,BLOCKS+1):
            rows = [r for r in data if r['horizon']==h and r['block']==b]
            s = summarize(rows)
            blocks.append(dict(horizon=h,block=b,bar=rows[0]['bar'],issued=s['issued'],
                               verified=s['verified'],up=s['up'],down=s['down'],
                               d1=s['d1']['correct'],d2=s['d2']['correct'],d3=s['d3']['correct'],
                               rescued=s['rescued'],broken=s['broken']))
    csv_save(out/'blocks.csv',blocks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('source',type=Path,help='D2 study folder')
    ap.add_argument('folder',type=Path,help='D3 study folder')
    ap.add_argument('--replay',action='store_true',help='verify the signed components and directions')
    ap.add_argument('--out',type=Path)
    args = ap.parse_args()
    data = collect(args.source,args.folder,args.replay)
    done = observe.now()>SLOTS[-1]+observe.WINDOW+max(HORIZONS)*60_000+observe.GRACE
    summary = report(data,done)
    if args.out:
        save(args.out,data,summary)
    for h,r in summary.items():
        print(h,'signed',r['issued'],'missed',r['missed'],'waiting',r['pending'],
              'missing',r['missing'],'verified',r['verified'],'D1/2/3',*(r[k]['correct'] for k in MODELS),
              'up/down',r['up'],r['down'],'switch +/−',r['rescued'],r['broken'])


if __name__=='__main__':
    main()
