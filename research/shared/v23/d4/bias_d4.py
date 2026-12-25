"""Describe signed direction persistence and errors. No extra forecasts and no model selection."""
import csv
from pathlib import Path
from verify_d4 import H,STEP,check
from export_d4 import fmt


def streak(a,side):
    """Consecutive five-minute positions only. A missed bar breaks every run."""
    current=[]
    best=[]
    for r in a:
        if current and int(r['bar'])!=int(current[-1]['bar'])+STEP:
            current=[]
        if r['d4']==side:
            current.append(r)
            if len(current)>len(best):
                best=current.copy()
        else:
            current=[]
    return best


def summarize(a):
    check(a==sorted(a,key=lambda r:int(r['bar'])),'unordered observations')
    check(len({r['bar'] for r in a})==len(a),'duplicate observation')
    verified=[r for r in a if r['state']=='verified']
    def by_hour(trend):
        rows=[r for r in verified if r['trend']==trend]
        return dict(n=len(rows),up=sum(r['d4']=='1' for r in rows),
                    actual_up=sum(r['actual']=='1' for r in rows),
                    down=sum(r['d4']=='-1' for r in rows),actual_down=sum(r['actual']=='-1' for r in rows),
                    flat=sum(r['actual']=='0' for r in rows),
                    wrong_up=sum(r['d4']=='1' and r['actual']=='-1' for r in rows),
                    wrong_down=sum(r['d4']=='-1' and r['actual']=='1' for r in rows),
                    right=sum(r['d4']==r['actual'] for r in rows))
    def run(side):
        z=streak(a,side)
        scored=[r for r in z if r['state']=='verified']
        return dict(n=len(z),start=fmt(z[0]['issued']) if z else '',end=fmt(z[-1]['issued']) if z else '',
                    verified=len(scored),correct=sum(r['actual']==side for r in scored))
    return dict(up=by_hour('1'),down=by_hour('-1'),flat=by_hour('0'),
                streak_up=run('1'),streak_down=run('-1'))


def analyze(folder,summary):
    with (folder/'comparison.csv').open() as f:
        data=[r for r in csv.DictReader(f) if r.get('issued')]
    result={}
    for h in H:
        a=[r for r in data if int(r['horizon'])==h]
        q=summary[str(h)]
        out=summarize(a)
        groups=[out[tag] for tag in ('up','down','flat')]
        check(len(a)==q['issued'] and sum(g['n'] for g in groups)==q['verified']
              and sum(g['right'] for g in groups)==q['d4']['correct']
              and sum(g['wrong_up']+g['wrong_down']+g['flat'] for g in groups)==
              q['verified']-q['d4']['correct'],'unmatched bias counts')
        result[h]=out
    return result
