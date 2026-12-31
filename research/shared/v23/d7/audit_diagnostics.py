"""Cross-check diagnostic rows and aggregate counts from audited clock CSVs.

Deliberately does not import the model, primary scorer or diagnostics functions.
Use after independent.py on this exact, complete snapshot.
"""
import argparse
import csv
from decimal import Decimal as D
from itertools import groupby
import json
import math
from pathlib import Path

import numpy as np


def same(actual, expected, why):
    error = f'{why} got {actual!r}, expected {expected!r}'
    if expected is None or actual is None:
        equal = expected is actual
    elif isinstance(expected, (float,D)):
        equal = math.isclose(float(actual), float(expected), rel_tol=1e-10, abs_tol=1e-8)
    else:
        equal = actual == expected
    if not equal:
        raise ValueError(error)


def lines(path):
    with path.open('r', encoding='utf8', newline='') as f:
        yield from csv.DictReader(f)


def nullable(x):
    return None if x in ('',None) else int(x)


def raw_hour(folder, bar):
    issue=json.loads((folder/'issues'/f'okx-{bar}.json').read_bytes())
    candles=json.loads(issue['source'][1]['body'])['data']
    closes={int(c[0]):D(c[4]) for c in candles}
    return (closes[bar-300000]/closes[bar-13*300000]-1)*10000


def check_line(display, delayed, audit, hour, model):
    # No post-issue price enters the hour or the forecast vote.
    side=nullable(display[model])
    actual=nullable(display['actual'])
    for key, expected in [
        ('slot',int(display['slot'])), ('bar',int(display['bar'])), ('issued',int(display['issued'])),
        ('horizon',int(display['horizon'])), ('id',int(display['entry_id'])),
        ('side',side), ('actual',actual)]:
        same(nullable(audit[key]), expected, key)
    same(audit['model'],model,'model')
    same(audit['hour'],hour,'hour bp')
    same(audit['price'],D(display['entry']),'entry price')
    same(audit['correct'],str(side==actual) if side and actual is not None else '', 'correct')
    clocks=(display,*delayed)
    three=None
    if side and all(r['status']=='verified' for r in clocks):
        three=[int(r['actual'])==side for r in clocks]
    same(json.loads(audit['triple']),three,'paired clocks')
    legs=(None,None)
    if side and delayed[1]['entry'] and display['exit']:
        a,b,c=D(display['entry']), D(delayed[1]['entry']), D(display['exit'])
        legs=((b-a)*side*10000/a,(c-b)*side*10000/b)
    for label,num in zip(('firstLegBp','remainingBp'),legs):
        same(D(audit[label]) if audit[label] else None, num, label)
    k=''
    if side and display['unoriented_path_bp']:
        path=json.loads(display['unoriented_path_bp'],parse_float=D)
        indices=[j for j,v in enumerate(path) if abs(D(v))>=D('13.99999999')]
        k=('favourable' if side*path[indices[0]]>0 else 'adverse') if indices else 'neither'
    same(audit['firstTouch'],k,'first touch')


def run_length(slots, mask):
    filtered=slots[mask].tolist()
    groups=[list(g) for _,g in groupby(enumerate(filtered), key=lambda pair:pair[1]-pair[0])]
    pick=max(groups,key=len, default=[])
    return {'n':len(pick),'start':pick[0][1] if pick else None,'end':pick[-1][1] if pick else None}


def verify_counts(rows, values):
    slots=np.array([int(r['slot']) for r in rows])
    ids=np.array([int(r['id']) for r in rows],dtype=np.int64)
    prices=np.array([float(r['price']) for r in rows])
    hour=np.array([float(r['hour']) for r in rows])
    vote=np.array([int(r['side']) if r['side'] else np.nan for r in rows])
    actual=np.array([int(r['actual']) if r['actual'] else np.nan for r in rows])
    active=np.abs(vote)==1
    check=active & np.isfinite(actual)
    right=check & (vote==actual)
    against=active & (vote*hour<0)
    rising, falling=hour>=19.99999999,hour<=-19.99999999
    def n(mask):
        return int(np.count_nonzero(mask))
    def count(mask):
        return dict(n=n(mask),up=n(mask & (vote==1)),down=n(mask & (vote==-1)),
                    watch=n(mask & (vote==0)),absent=n(mask & np.isnan(vote)),
                    checked=n(mask & check),correct=n(mask & right),opposed=n(mask & against),
                    opposedChecked=n(mask & check & against),opposedCorrect=n(mask & right & against))
    same(values['all'],count(slots>0),'overall')
    for label,mask in [('rising',rising), ('falling',falling), ('middle',~(rising|falling))]:
        same(values['hour'][label],count(mask),'regime '+label)
    for label,mask in [('up',actual==1),('down',actual==-1),('flat',actual==0),('unknown',np.isnan(actual))]:
        same(values['realised'][label],count(mask),'realised '+label)
    consecutive=np.diff(slots)==1
    both=consecutive & active[1:] & active[:-1]
    repeated=both & (vote[1:]==vote[:-1])
    stable=np.diff(prices)==0
    same(values['consecutive'],dict(n=n(consecutive),samePrice=n(consecutive&stable),
         sameId=n(consecutive&(np.diff(ids)==0)),bothCalled=n(both),sameSide=n(repeated),
         repeatedPrice=n(stable&repeated)),'consecutive')
    for label,mask in [('up',vote==1), ('down',vote==-1), ('wrong',check & ~right)]:
        same(values['longest'][label],run_length(slots,mask),'longest '+label)
    columns=np.array([json.loads(r['triple']) for r in rows if r['triple']!='null'],dtype=bool).reshape(-1,3)
    same(values['matched'],dict(n=len(columns),correct=columns.sum(0).tolist(),allCorrect=n(columns.all(1)),
         firstOnly=n(columns[:,0]&~columns[:,1:].any(1))),'three clocks')
    early=np.array([float(r['firstLegBp'] or 'nan') for r in rows])
    late=np.array([float(r['remainingBp'] or 'nan') for r in rows])
    mask=np.isfinite(late)
    legs=values['legs']
    for k,v in [('n',n(mask)),('correct',n(right&mask)),('positive',n(late>0)),
                ('correctSpent',n(right & (late<=0))),('early14Spent',n((early>=13.99999999) & (late<=0))),
                ('firstLegBp',float(early[mask].mean()) if n(mask) else None),
                ('remainingBp',float(late[mask].mean()) if n(mask) else None)]:
        same(legs[k],v,k)
    touches=[r['firstTouch'] for r in rows if r['firstTouch']]
    same(values['firstTouch'],dict(n=len(touches),favourable=touches.count('favourable'),
        adverse=touches.count('adverse'),neither=touches.count('neither')),'touch counts')


def audit(folder,primary,output):
    clocks={}
    for row in lines(primary/'observations.csv'):
        key=(int(row['bar']), int(row['horizon']), row['clock'])
        if key in clocks:
            raise ValueError('repeated observation')
        clocks[key]=row
    diag=json.loads((output/'diagnostics.json').read_bytes())
    report=json.loads((primary/'report.json').read_bytes())
    for field in ['asOf','final']:
        same(diag[field],report['summary'][field],field)
    aux={}
    for row in lines(output/'directions.csv'):
        key=(int(row['bar']),int(row['horizon']),row['model'])
        if key in aux:
            raise ValueError('repeated diagnosis')
        aux[key]=row
    bars=sorted({b for b,_,_ in clocks})
    same(len(bars),report['summary']['issues'],'bars')
    same(len(clocks),len(bars)*12,'clocks')
    same(len(aux),len(bars)*12,'directions')
    same(diag['rows'],len(aux),'diagnostic rows')
    hours={b:raw_hour(folder,b) for b in bars}
    for minutes in (30,45,60):
        for name in ('d1','g2','d7','g3'):
            selected=[]
            for b in bars:
                r=aux.pop((b,minutes,name))
                late=[clocks[b,minutes,k] for k in ('delay2','delay5')]
                check_line(clocks[b,minutes,'display'],late,r,hours[b],name)
                selected.append(r)
            verify_counts(selected,diag['metrics'][str(minutes)][name])
    same(len(aux),0,'unused observations')
    return {'matched_diagnostics':len(clocks), 'metrics':12, 'bars':len(bars)}


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ledger',type=Path)
    p.add_argument('primary',type=Path)
    p.add_argument('diagnostics',type=Path)
    args=p.parse_args()
    print(json.dumps(audit(args.ledger,args.primary,args.diagnostics)))
