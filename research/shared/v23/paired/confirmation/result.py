"""Separate confirmation scores, frozen thresholds and both 2-hour blocks."""
import argparse
from pathlib import Path
import json

import capture as c
from capture import ledger, require, observe, d1, SLOTS, H, MODELS
import publication_windows
from scoring import summarize, csv_save
from score import subset


def collect(folder, replay=False):
    require((folder/'issues').is_dir(),'missing evidence')
    signed = {r['bar']:r for r in c.originals(folder,c.follow.models() if replay else None)}
    answers = {ledger.answer_path(folder,r,h) for r in signed.values() for h in H}
    require(set((folder/'answers').glob('*.json'))<=answers,'orphaned answer')
    now = observe.now()
    out = []
    for i,t in enumerate(SLOTS):
        r = signed.get(t)
        for j,h in enumerate(H):
            row = dict(slot=i+1,bar=t,horizon=h,block=i//24+1)
            out.append(row)
            if not r:
                row['state'] = 'missed' if now>=t+observe.WINDOW else 'upcoming'
                continue
            q = r['quote']
            delta = r['bars'][-1][4]-r['bars'][-13][4]
            due = ledger.due(r,h)
            row.update(sha256=d1.digest(c.source_path(folder,t)),issued=r['issued'],due=due,
                       requested=r['requested'],received=q['received'],start_t=q['t'],
                       start_id=q['trade_id'],price=r['price'],quote_age_ms=r['issued']-q['t'],
                       lag_ms=r['issued']-t,trend=(delta>0)-(delta<0),
                       state='missing' if now>due+observe.GRACE else 'pending')
            for k in MODELS:
                row[k] = r[k]['directions'][j]
            file = ledger.answer_path(folder,r,h)
            if not file.is_file():
                continue
            proof = ledger.verify_answer(folder,r,h,json.loads(file.read_text()))
            if proof['cross_received']>now:
                continue
            d = proof['price']-q['price']
            side = (d>0)-(d<0)
            row.update(state='verified',actual=side,previous_id=proof['previous_trade_id'],
                       previous_t=proof['previous_t'],previous_price=proof['previous_price'],
                       end_id=proof['trade_id'],end_t=proof['t'],end_price=proof['price'],
                       end_delay_ms=proof['t']-due,checked=proof['cross_received'])
            for k in MODELS:
                row['hit_'+k] = int(row[k]==side)
    return out


def better(s):
    return s['d3']['correct']>s['d2']['correct']


def report(data,finished):
    report = {}
    for h in H:
        rows = [r for r in data if r['horizon']==h]
        require([r['bar'] for r in rows]==list(SLOTS), 'wrong slot order')
        keep = subset(rows)
        chosen = {r['slot'] for r in keep}
        for r in rows:
            r['spaced'] = int(r['slot'] in chosen)
        s = summarize(rows)
        s['spaced'] = summarize(keep)
        s['strict'] = summarize([r for r in rows if r.get('before_30')])
        s['blocks'] = [summarize(rows[:24]),summarize(rows[24:])]
        if finished:
            require(not s['upcoming'] and not s['pending'],'unfinished confirmation')
            if h==60:
                best = max(s['up'],s['down'],s['trend_hits'],s['fade_hits'],
                           s['d1']['correct'],s['d2']['correct'])
                s['improvement'] = (s['d3']['correct']>best and better(s['strict'])
                                    and all(better(b) for b in s['blocks']))
        report[str(h)] = s
    return report


def run(folder,publication,out,replay):
    rows = collect(folder,replay)
    pins = publication_windows.read(publication)
    finished = observe.now()>SLOTS[-1]+observe.WINDOW+max(H)*60000+observe.GRACE
    if finished:
        require(len(pins)==len(SLOTS),'missing publication evidence')
    for pin in pins:
        pin['bar'] = int(pin['bar'])
        if pin['status']=='issued':
            pin['issued'] = int(pin['issued'])
    evidence = publication_windows.summarize(rows,pins,MODELS)
    summary = report(rows,finished)
    if out:
        out.mkdir(parents=True,exist_ok=False)
        (out/'summary.json').write_text(json.dumps(summary,indent=2,allow_nan=False)+'\n')
        csv_save(out/'paired.csv',rows)
        csv_save(out/'sensitivity.csv',evidence)
    for h,r in summary.items():
        print(h,'issued',r['issued'],'missed',r['missed'],'waiting',r['pending'],
              'missing',r['missing'],'verified',r['verified'],'D1/2/3',*(r[k]['correct'] for k in MODELS),
              'up/down',r['up'],r['down'],'2h lift',*[b['rescued']-b['broken'] for b in r['blocks']])


if __name__=='__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('publication',type=Path,help='verified first-commit table')
    ap.add_argument('--out',type=Path)
    ap.add_argument('--replay',action='store_true')
    a = ap.parse_args()
    run(a.folder,a.publication,a.out,a.replay)
