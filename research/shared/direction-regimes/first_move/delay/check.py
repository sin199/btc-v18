"""Independent per-clock scan with integer price tests and a separate direction source."""
import csv
import gzip
from collections import Counter,defaultdict
from itertools import groupby
from pathlib import Path
import sys
from premium.files import check,dump,require_files
from ..train import ROOT,OLD,verify

CONDS=['O','J','E','long','short','move15','move1','reverse15','reverse1']
SECONDS=range(180,361)


def rows(file):
    method=gzip.open if file.name.endswith('.gz') else open
    with method(file,'rt',newline='') as f:
        yield from csv.DictReader(f)


def labels(q):
    a=int(q['entry'])
    b=int(q['end'])
    d=(b>a)-(b<a) if a and b else 0
    first=int(q['side']) if a and 0<=int(q['hit_sec'])<1800 else 0
    return d,first


def audit(out):
    verify('RESULTS','DELAY_RESULTS')
    require_files('ARRIVAL_RESULTS','ARRIVAL_GRID')
    root=ROOT/'delay/results'
    plan=defaultdict(dict)
    for r in rows(ROOT/'results/ledger.csv.gz'):
        if r['lag']=='180':
            plan[r['t']][r['model']]=int(r['direction'])
            plan[r['t']]['stratum']=(r['window'],r['panel'])
    seen=set()
    trace=defaultdict(Counter)
    report=defaultdict(Counter)
    feed=rows(OLD/'premium/arrival/grid.csv.gz')
    for t,group in groupby(feed,lambda r:r['t']):
        if t not in plan:
            continue
        check(t not in seen,'repeated time')
        seen.add(t)
        part=plan[t]
        w,p=part['stratum']
        block=sorted(group,key=lambda r:int(r['lag']))
        check([int(v['lag']) for v in block]==list(SECONDS),'delay support')
        outcomes=[labels(v) for v in block]
        for i,name in enumerate(['end','first']):
            seq=[q[i] for q in outcomes]
            freq=Counter(seq)
            for j,m in enumerate(SECONDS):
                tally=trace[w,p,name,m]
                realized=seq[j]
                tally['n']+=1
                if realized:
                    tally.update(c for c in CONDS if part[c]==realized)
            for c in CONDS:
                stats=report[w,p,name,c]
                d=part[c]
                both=bool(d and seq[0]==d==seq[-1])
                throughout=bool(d and freq[d]==len(SECONDS))
                stats.update(n=1,both=int(both),robust=int(throughout),
                             interior_loss=int(both)-int(throughout),
                             oracle=int(max(freq[1],freq[-1])==len(SECONDS)))
    check(len(seen)==len(plan)==2302,'all timestamps')
    deltas=defaultdict(list)
    for (w,p,metric,m),r in trace.items():
        r['best']=max(r[c] for c in CONDS[3:])
        for c in ['E','O','best']:
            deltas[w,p,metric,c].append(r['J']-r[c])
    for (w,p,metric,c),r in report.items():
        nums=[trace[w,p,metric,lag][c] for lag in SECONDS]
        r.update(low=min(nums),high=max(nums))
    for k,arr in deltas.items():
        deltas[k]=dict(wins=sum(x>0 for x in arr),ties=arr.count(0),losses=sum(x<0 for x in arr),
                       min_delta=min(arr),max_delta=max(arr),n=trace[(*k[:3],180)]['n'])
    for table,key,expected in [('seconds.csv.gz','lag',trace),('stability.csv','model',report),
                               ('contrasts.csv','against',deltas)]:
        found=set()
        for r in rows(root/table):
            ident=(r['window'],r['panel'],r['metric'],int(r[key]) if key=='lag' else r[key])
            check(ident in expected and ident not in found,'expected row')
            found.add(ident)
            a=expected[ident]
            for col,num in r.items():
                if col not in (key,'window','panel','metric'):
                    check(int(num)==a[col],f'{table} {ident} {col}')
        check(found==set(expected),'row set')
    original=0
    for r in rows(OLD/'premium/arrival/results/trace.csv.gz'):
        if r['model'] in ('H','P') and r['side']=='all':
            for metric,target in [('end','right'),('first','same')]:
                data=trace[r['window'],r['model'],metric,int(r['lag'])]
                check(data['n']==int(r['n']) and data['O']==int(r[target]),'old time trace')
                original+=1
    edges=0
    for r in rows(ROOT/'results/summary.csv'):
        if r['side']=='all':
            for metric,target in [('end','right'),('first','same')]:
                u=(r['window'],r['panel'],metric)
                check(trace[(*u,int(r['lag']))][r['model']]==int(r[target]),'anchor score')
                check(report[(*u,r['model'])]['both']==int(r['both_'+metric]),'both scores')
                edges+=1
    check(original==1810==len(trace) and edges==180 and len(report)==90 and len(deltas)==30,'totals')
    summary=dict(anchors=len(seen),prices=len(seen)*len(SECONDS),ledger_edges=edges,old_trace=original,
                 stability=len(report),contrasts=len(deltas))
    dump(summary,out)
    print(summary)


if __name__=='__main__':
    audit(Path(sys.argv[1]))
