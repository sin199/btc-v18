"""Independent run grouping from locked clocks, without loading the score or first tables."""
from collections import defaultdict
from csv import DictReader
import gzip
from itertools import groupby
from pathlib import Path
import sys
from ...files import HERE,WINDOWS,require_files,check,dump
from spot.source import pinned


def records(path):
    op=gzip.open if path.suffix=='.gz' else open
    with op(path,'rt') as stream:
        yield from DictReader(stream)


def recover():
    choices=defaultdict(dict)
    def item(t,name,y,w=None):
        window,= [k for k,(i,j) in WINDOWS.items() if i<=t<j]
        check((w is None or w==window) and abs(y)==1 and name not in choices[t],'clock')
        choices[t][name]=(window,y)
    for x in records(HERE/'locked/selected.csv'):
        t=int(x['t'])
        p,d=int(x['P']),int(x['D'])
        if int(x['P_act'])==1:
            check(p,'P direction')
            item(t,'P',1 if p>0 else -1,x['window'])
            item(t,'F',1 if (d or p)>0 else -1,x['window'])
        if int(x['R_act'])==1:
            check(d,'R direction')
            item(t,'R',1 if d>0 else -1,x['window'])
    for x in records(pinned('tape/locked/inputs.csv')):
        if int(x['screen'])==1:
            item(int(x['t']),'H',int(x['direction']))
    for x in records(HERE/'pace/merged.csv'):
        if x['reason']=='send' and x['rule'] in ['K_R','K_P']:
            item(int(x['t']),x['rule'],int(x['direction']),x['window'])
    return choices


def longest(path):
    return max((sum(1 for _ in run) for state,run in groupby(path) if state),default=0)


def audit(out):
    require_files('BUFFER_SCOPE','BUFFER_RESULTS','ARRIVAL_GRID','LOCK','PACE_LOCK')
    groups=defaultdict(list)
    clocks=recover()
    seen=set()
    for k,points in groupby(records(HERE/'arrival/grid.csv.gz'),lambda x:int(x['t'])):
        check(k not in seen,'time order')
        seen.add(k)
        first=[]
        end=[]
        for n,x in enumerate(points):
            check(n+180==int(x['lag']),'delay order')
            a=int(x['entry'])
            b=int(x['end'])
            first.append(int(x['side']) if a>0 and int(x['hit_sec'])!=-1 else 0)
            end.append((b>a)-(b<a) if min(a,b)>0 else 0)
        check(len(first)==181,'complete row')
        for name,(window,side) in clocks.get(k,{}).items():
            tests={'first':[v==side for v in first],'end':[v==side for v in end],
                   'joint':[i==j==side for i,j in zip(first,end,strict=True)]}
            for m,bits in tests.items():
                for label in ('all','long' if side>0 else 'short'):
                    groups[(window,name,label,m)].append(bits)
    check(seen>=clocks.keys(),'missing locked observations')
    def key(x):
        return tuple(x[i] for i in ['window','model','side','test'])
    table=list(records(HERE/'arrival/buffer/results/bounds.csv'))
    check(len(table)==len(groups) and {key(v) for v in table}==set(groups),'score groups')
    detail={}
    for row in records(HERE/'arrival/buffer/results/widths.csv.gz'):
        k=(key(row),int(row['width']))
        check(k not in detail,'duplicate width')
        detail[k]=(int(row['n']),int(row['need70']),int(row['upper']))
    total=len(detail)
    for row in table:
        k=key(row)
        paths=groups[k]
        n=len(paths)
        needed=next(j for j in range(n+1) if j*10>=n*7)
        best=max(map(sum,zip(*paths,strict=True)))
        runs=sorted(map(longest,paths),reverse=True)
        keep=runs[needed-1]
        check((n,needed,best,keep)==tuple(int(row[v]) for v in ['n','need70','constant_max','width70']),
              'common clock or tolerance')
        for w in range(1,182):
            cap=sum(r>=w for r in runs)
            check(detail.pop((k,w))==(n,needed,cap),'every width')
            if w in [1,31,181]:
                up,miss={1:('any_second','short_any'),31:('plus_minus_15','short_pm15'),
                         181:('all_seconds','short_all')}[w]
                check(int(row[up])==cap and int(row[miss])==max(0,needed-cap),'gap')
    check(not detail,'extra entries')
    info=dict(price_anchors=len(seen),used_anchors=len(clocks),delay_rows=len(seen)*181,
              unique_calls_by_method=sum(map(len,clocks.values())),summary_rows=len(table),widths=total)
    dump(info,out)
    print(info)


if __name__=='__main__':
    audit(Path(sys.argv[1]))
