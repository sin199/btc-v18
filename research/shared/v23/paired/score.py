"""Count only signed forecasts. Replaying frozen inputs is an optional consistency check."""
import argparse
import csv
import json
from pathlib import Path
from statistics import mean
import d2
import ledger
from ledger import SLOTS, HORIZONS, require
from d2 import d1
from observe import now, WINDOW, GRACE
import numpy as np

MODELS = ('d1','d2')
SEED = 23047
BLOCK = 24
RESAMPLES = 10000


def collect(folder, replay=False):
    require((folder/"issues").is_dir(), "missing source ledger")
    models = (d1.load(d2.VENUE),d2.load()) if replay else None
    issues = {r['bar']:r for r in ledger.originals(folder,models)}
    wanted = {ledger.answer_path(folder,r,h) for r in issues.values() for h in HORIZONS}
    require(set((folder/'answers').glob('*.json')) <= wanted, 'orphaned answers')
    cutoff = now()
    data = []
    for i,t in enumerate(SLOTS):
        r = issues.get(t)
        src = folder/'issues'/(ledger.name(t)+'.json')
        sha = d1.digest(src) if r else None
        for j,h in enumerate(HORIZONS):
            item = dict(slot=i+1, block=i//BLOCK+1, bar=t, horizon=h)
            data.append(item)
            if r is None:
                item['state'] = 'missed' if cutoff>=t+WINDOW else 'upcoming'
                continue
            # All decisions below were present in the original file at issue time.
            x,y = (r[k]['directions'][j] for k in MODELS)
            p1 = mean(r['d1']['scores'][j])
            p2 = r['d2']['scores'][j]
            col = r['columns'].index('close')
            delta = r['bars'][-1][col] - r['bars'][-13][col]
            q = r['quote']
            due = ledger.due(r,h)
            item.update(issued=r['issued'], sha256=sha, start_id=q['trade_id'], start_t=q['t'],
                        price=r['price'], quote_age_ms=r['issued']-q['t'], lag_ms=r['issued']-t,
                        d1=x, d2=y, prob_d1=p1, prob_d2=p2, trend=int(np.sign(delta)), due=due)
            dest = ledger.answer_path(folder,r,h)
            if not dest.exists():
                item['state'] = 'missing' if cutoff>due+GRACE else 'pending'
                continue
            a = json.loads(dest.read_text())
            proof = ledger.verify_answer(folder,r,h,a)
            if proof['cross_received'] > cutoff:  # a live collection may progress mid-read
                item['state'] = 'missing' if cutoff>due+GRACE else 'pending'
                continue
            change = proof['price'] - r['price']
            actual = int(np.sign(change))
            item.update(state='verified', previous_id=proof['previous_trade_id'],
                        previous_t=proof['previous_t'], previous_price=proof['previous_price'],
                        end_id=proof['trade_id'], end_t=proof['t'], end_price=proof['price'],
                        end_delay_ms=proof['t']-due, checked=proof['cross_received'],
                        actual=actual, hit_d1=int(x*actual>0), hit_d2=int(y*actual>0))
    return data


def subset(rows):
    """Select from issuance times before consulting any outcomes, including missing ones."""
    next_allowed = 0
    selected = []
    for row in rows:
        if row.get('issued',-1)>=next_allowed:
            selected.append(row)
            next_allowed = row['due']+GRACE
    return selected


def pct(n,d):
    return n/d if d else None


def summarize(rows):
    verified = [r for r in rows if r['state']=='verified']
    n = len(verified)
    res = {s:sum(r['state']==s for r in rows)
           for s in ['verified','pending','missing','missed','upcoming']}
    require(sum(res.values())==len(rows),'inconsistent coverage')
    res.update(slots=len(rows),issued=n+res['pending']+res['missing'])
    res.update(up=sum(r['actual']==1 for r in verified),down=sum(r['actual']==-1 for r in verified),
               flat=sum(r['actual']==0 for r in verified),
               trend_hits=sum(r['trend']*r['actual']>0 for r in verified),
               fade_hits=sum(r['trend']*r['actual']<0 for r in verified))
    res['fixed_best'] = max(res['up'],res['down'])
    for model in MODELS:
        hits = sum(r['hit_'+model] for r in verified)
        errs = [(r['prob_'+model]-int(r['actual']==1))**2 for r in verified if r['actual']!=0]
        out = dict(correct=hits, accuracy=pct(hits,n), brier_n=len(errs),
                   brier=mean(errs) if errs else None, worst=pct(hits,len(rows)),
                   best=pct(hits+len(rows)-n,len(rows)))
        for side,name in ((1,'up'),(-1,'down')):
            count = sum(r[model]==side for r in verified)
            right = sum(r[model]==side==r['actual'] for r in verified)
            issued = sum(r.get(model)==side for r in rows)
            out.update({name+'_issued':issued,name+'_verified':count,name+'_correct':right,
                        name+'_precision':pct(right,count),name+'_recall':pct(right,res[name])})
        require(out['up_correct']+out['down_correct']==hits,'inconsistent direction counts')
        res[model] = out
    same = [r for r in verified if r['d1']==r['d2']]
    gain = sum(r['hit_d2']>r['hit_d1'] for r in verified)
    loss = sum(r['hit_d2']<r['hit_d1'] for r in verified)
    common_hits = sum(r['hit_d2'] for r in same)
    res.update(same=len(same),same_correct=common_hits,same_accuracy=pct(common_hits,len(same)),
               same_coverage=pct(len(same),n),changed=n-len(same),rescued=gain,broken=loss,
               changed_flat=n-len(same)-gain-loss,lift=pct(gain-loss,n))
    require(res['d1']['correct']==common_hits+loss and res['d2']['correct']==common_hits+gain,
            'paired changes do not sum')
    return res


def intervals(rows):
    """Paired, non-overlapping 2-hour block resamples. Keep all 11 blocks in the frame."""
    blocks = len(SLOTS)//BLOCK
    require(blocks*BLOCK==len(SLOTS),'unexpected block count')
    a = np.zeros((blocks,5),dtype=np.int64)
    for r in rows:
        if r['state']=='verified':
            a[(r['slot']-1)//BLOCK] += [1,r['hit_d1'],r['hit_d2'],r['actual']==1,r['actual']==-1]
    rng = np.random.default_rng(SEED)
    ix = rng.integers(0,blocks,size=(RESAMPLES,blocks))
    totals = a[ix].sum(axis=1)
    n,old,new,up,down = totals[totals[:,0]>0].T
    if not len(n):
        return dict(draws=0)
    def ci(values):
        return np.quantile(values,[.025,.975]).tolist()
    return dict(draws=len(n),d1=ci(old/n),d2=ci(new/n),lift=ci((new-old)/n),
                vs_best_fixed=ci((new-np.maximum(up,down))/n))


def report(data, finished):
    output = {}
    for h in HORIZONS:
        rows = [r for r in data if r['horizon']==h]
        require([r['slot'] for r in rows]==list(range(1,len(SLOTS)+1)),'wrong slot order')
        selected = subset(rows)
        chosen = {r['slot'] for r in selected}
        for r in rows:
            r['spaced'] = int(r['slot'] in chosen)
        res = summarize(rows)
        res['spaced'] = summarize(selected)
        if finished:
            require(not (res['upcoming'] or res['pending']),'unfinished window')
            res['intervals'] = intervals(rows)
            if h==60:
                res['improvement'] = bool(res['verified']
                    and res['d2']['correct']>max(res['d1']['correct'],res['fixed_best'])
                    and res['intervals']['lift'][0]>0)
        output[str(h)] = res
    return output


def save(out,data,summary):
    out.mkdir(parents=True,exist_ok=False)
    (out/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
    keys = list(dict.fromkeys(k for row in data for k in row))
    with (out/'paired.csv').open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=keys,lineterminator='\n')
        w.writeheader()
        w.writerows(data)
    by_block = []
    for h in HORIZONS:
        for b in range(1,len(SLOTS)//BLOCK+1):
            rows = [r for r in data if r['horizon']==h and r['block']==b]
            s = summarize(rows)
            by_block.append(dict(horizon=h,block=b,bar=rows[0]['bar'],issued=s['issued'],
                                 verified=s['verified'],up=s['up'],down=s['down'],
                                 d1=s['d1']['correct'],d2=s['d2']['correct'],
                                 rescued=s['rescued'],broken=s['broken']))
    with (out/'blocks.csv').open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=list(by_block[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(by_block)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('folder',type=Path)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--replay',action='store_true',help='check every original against frozen weights')
    args = parser.parse_args()
    data = collect(args.folder,args.replay)
    done = now()>SLOTS[-1]+WINDOW+max(HORIZONS)*60000+GRACE
    summary = report(data,done)
    if args.out:
        save(args.out,data,summary)
    for h,r in summary.items():
        print(h, 'signed',r['issued'],'missed',r['missed'],'waiting',r['pending'],
              'missing',r['missing'],'verified',r['verified'],'D1',r['d1']['correct'],
              'D2',r['d2']['correct'],'up',r['up'],'down',r['down'],'switch +/−',
              r['rescued'],r['broken'])


if __name__=='__main__':
    main()
