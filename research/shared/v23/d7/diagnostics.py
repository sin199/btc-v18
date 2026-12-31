"""Descriptive diagnostics for D7. Inputs must be previously issued and verified.
No model creation, voting, completion, trade signals or gate selection.
"""
import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path

import independent
import score

HERE = Path(__file__).resolve().parent
CLOCKS = ('display', 'delay2', 'delay5')
TOL_BP = 1e-8


def require(test, message):
    if not test:
        raise ValueError(message)


def check_anchors(folder):
    """Check exactly the four primary files and four receipts committed before first expiry."""
    with (HERE/'initial-digests.tsv').open(encoding='utf8', newline='') as f:
        rows = list(csv.DictReader(f, delimiter='\t'))
    require([int(r['slot']) for r in rows] == [1, 2, 3, 4], 'missing anchors')
    for i, r in enumerate(rows):
        require(int(r['bar']) == score.SLOTS[i], 'bar')
        name = f"okx-{r['bar']}.json"
        for key, sub in [('receipt_sha256', 'receipts'), ('issue_sha256', 'issues')]:
            data = (folder/sub/name).read_bytes()
            require(sha256(data).hexdigest() == r[key], 'anchor '+sub)
            require(json.loads(data)['issued'] == int(r['issued']), 'anchor issue time')
        receipt = score.read(folder/'receipts'/name)
        require(receipt['savedExchange'] == int(r['saved_exchange']), 'anchor receipt time')
    return len(rows)


def stage(hour):
    return 'rising' if hour >= 20-TOL_BP else 'falling' if hour <= -20+TOL_BP else 'middle'


def outcome(x):
    return {1: 'up', -1: 'down', 0: 'flat', None: 'unknown'}[x]


def event(path, side):
    """Chronological sample, no intraminute interpolation."""
    if path is None or not side:
        return None
    for x in path:
        if side*x >= 14-TOL_BP:
            return 'favourable'
        if side*x <= -14+TOL_BP:
            return 'adverse'
    return 'neither'


def observations(items, groups, h, model):
    """Return original observations only; an absent slot breaks all runs."""
    index = {c: {row['bar']: row for row in groups[h,c]} for c in CLOCKS}
    require(all(set(idx) == set(items) for idx in index.values()), 'inconsistent observation scope')
    rows = []
    for k in sorted(items):
        asset = items[k]
        raw = asset.issue
        q = raw['quote']
        first, late2, late5 = [index[c][k] for c in CLOCKS]
        side = first['votes'][model]
        require(all(side == r['votes'][model] for r in [late2,late5]), 'changed decision')
        five = asset.points.get(5)
        truth = first['actual']
        hit = None if not side or truth is None else truth == side
        triple = None
        if side and all(x['state']=='verified' for x in (first,late2,late5)):
            triple = [bool(x['actual']==side) for x in (first,late2,late5)]
        early = rest = None
        if side and five and first['state']=='verified':
            require(five['t'] < first['end']['t'] and five['id'] < first['end']['id'], 'five vs end')
            early = 10000*side*(five['price']/q['price']-1)
            rest = 10000*side*(first['end']['price']/five['price']-1)
        rows.append(dict(slot=raw['slot'], bar=k, issued=raw['issued'], price=q['price'], id=q['trade_id'],
                         side=side, actual=truth, correct=hit, hour=raw['context']['hour'],
                         firstLegBp=early, remainingBp=rest, triple=triple,
                         firstTouch=event(first['path'],side)))
    return rows


def longest(rows, include):
    best = 0
    last = previous = None
    running = 0
    for r in rows:
        if include(r):
            running = running+1 if previous == r['slot']-1 else 1
            if running > best:
                best, last = running, r['slot']
        else:
            running = 0
        previous = r['slot']
    return dict(n=best, start=last-best+1 if best else None, end=last)


def counts(rows):
    opposed = [r for r in rows if r['side'] and r['hour']*r['side'] < 0]
    return dict(n=len(rows), up=sum(r['side']==1 for r in rows), down=sum(r['side']==-1 for r in rows),
                watch=sum(r['side']==0 for r in rows), absent=sum(r['side'] is None for r in rows),
                checked=sum(r['correct'] is not None for r in rows),
                correct=sum(r['correct'] is True for r in rows), opposed=len(opposed),
                opposedChecked=sum(r['correct'] is not None for r in opposed),
                opposedCorrect=sum(r['correct'] is True for r in opposed))


def aggregate(rows):
    require(all(b['slot']>a['slot'] and b['id']>a['id'] and b['issued']>a['issued']
                for a,b in zip(rows,rows[1:])), 'reused or unordered origin')
    neighbours = [(a,b) for a,b in zip(rows, rows[1:]) if b['slot']==a['slot']+1]
    paired = [(a,b) for a,b in neighbours if a['side'] and b['side']]
    same = [(a,b) for a,b in paired if a['side']==b['side']]
    adjacent = dict(n=len(neighbours), samePrice=sum(a['price']==b['price'] for a,b in neighbours),
                    sameId=sum(a['id']==b['id'] for a,b in neighbours),
                    bothCalled=len(paired), sameSide=len(same),
                    repeatedPrice=sum(a['price']==b['price'] for a,b in same))
    streaks = dict(up=longest(rows,lambda r:r['side']==1), down=longest(rows,lambda r:r['side']==-1),
                   wrong=longest(rows,lambda r:r['correct'] is False))
    context = {x: counts([r for r in rows if stage(r['hour'])==x]) for x in ('rising','falling','middle')}
    realised = {x: counts([r for r in rows if outcome(r['actual'])==x]) for x in ('up','down','flat','unknown')}
    clock = [r['triple'] for r in rows if r['triple'] is not None]
    matched = dict(n=len(clock), correct=[sum(t[i] for t in clock) for i in range(3)],
                   allCorrect=sum(all(t) for t in clock),
                   firstOnly=sum(t==[True,False,False] for t in clock))
    split = [r for r in rows if r['remainingBp'] is not None]
    legs = dict(n=len(split), correct=sum(r['correct'] for r in split),
                positive=sum(r['remainingBp']>0 for r in split),
                correctSpent=sum(r['correct'] and r['remainingBp']<=0 for r in split),
                early14Spent=sum(r['firstLegBp']>=14-TOL_BP and r['remainingBp']<=0 for r in split),
                firstLegBp=score.mean(r['firstLegBp'] for r in split),
                remainingBp=score.mean(r['remainingBp'] for r in split))
    paths = [r['firstTouch'] for r in rows if r['firstTouch'] is not None]
    touch = dict(n=len(paths), **{k:paths.count(k) for k in ['favourable','adverse','neither']})
    return dict(all=counts(rows), consecutive=adjacent, longest=streaks, hour=context,
                realised=realised, matched=matched, legs=legs, firstTouch=touch)


def create(obs, groups):
    details = []
    data = {}
    for h in score.HORIZONS:
        data[str(h)] = {}
        for model in score.MODELS:
            rows = observations(obs,groups,h,model)
            data[str(h)][model] = aggregate(rows)
            details.extend(dict(horizon=h, model=model, **r) for r in rows)
    return data, details


def run(folder, result, target):
    anchors = check_anchors(folder)
    core = score.read(result/'report.json')
    meta = core['summary']
    verified = score.verify(folder)
    audit = independent.audit(folder, result)
    obs, defects = score.inputs(folder,meta['asOf'])
    require(len(obs)==verified['verified']==meta['issues']==audit['verified'], 'input hash or time')
    groups = score.table(obs,score.funding(folder,obs,meta['asOf']),meta['asOf'])
    metrics, rows = create(obs,groups)
    for h in score.HORIZONS:
        for model in score.MODELS:
            main = core['comparisons'][str(h)]['display']['all'][model]
            extra = metrics[str(h)][model]
            require(main['checked']==extra['all']['checked'] and main['correct']==extra['all']['correct']
                    and main['calls']==extra['all']['up']+extra['all']['down']
                    and main['economics']['path']['n']==extra['firstTouch']['n'], 'main totals')
    target.mkdir(parents=True, exist_ok=False)
    with (target/'directions.csv').open('x', encoding='utf8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator='\n')
        w.writeheader()
        for row in rows:
            w.writerow({**row, 'triple':json.dumps(row['triple'], separators=(',',':'))})
    doc = dict(scope='diagnostics only',asOf=meta['asOf'], final=meta['final'],
               anchored=anchors, verified=verified, rows=len(rows), metrics=metrics)
    (target/'diagnostics.json').write_text(json.dumps(doc, indent=2,sort_keys=True,
                                                       allow_nan=False)+'\n', encoding='utf8')
    print(json.dumps({k:v for k,v in doc.items() if k!='metrics'}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger', type=Path)
    parser.add_argument('score', type=Path)
    parser.add_argument('new_output', type=Path)
    args = parser.parse_args()
    run(args.ledger, args.score, args.new_output)
