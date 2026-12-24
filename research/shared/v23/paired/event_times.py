"""Export only public feed checks and recorded issue/expiry times from the collector log."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
from ledger import require, originals, HORIZONS, answer_path, SLOTS

KEYS=('timestamp','phase','bar','horizon','event','evidence','elapsed_ms')


def reason(s):
    for tag in ('index','mark','swap'):
        if 'duplicate or unconfirmed '+tag in s:
            return tag+'_duplicate_or_unconfirmed'
        if 'gapped '+tag in s:
            return tag+'_gap'
    if 'stale' in s or 'future start' in s:
        return 'stale_or_future'
    if 'clock' in s or 'exchange time' in s:
        return 'clock'
    if 'HTTP' in s:
        return 'http'
    return 'other_rejected'


def scrub(log):
    out=[]
    for line in log.read_text().splitlines():
        ts,op,*fields=line.split()
        t=int(ts)
        if op in ('start','finished') or (op=='D3' and fields[0] in ('start','finished')):
            continue
        if op=='issued':
            bar=int(fields[0])
            out.append([t,'issue',bar,0,'written',int(fields[1]),t-int(fields[1])])
        elif op=='verified':
            out.append([t,'expiry',int(fields[0]),int(fields[1]),'verified',int(fields[2]),''])
        elif op in ('issue','settlement') and fields[0]=='error':
            issue=op=='issue'
            out.append([t,'issue' if issue else 'expiry',int(fields[1]),0 if issue else int(fields[2]),
                        reason(line),'',''])
        elif op=='unverified':
            out.append([t,'expiry',int(fields[0]),int(fields[1]),'not_confirmed','',''])
        elif op in ('skipped','missed'):
            out.append([t,'issue',int(fields[0]),0,'skipped','',''])
        else:
            raise ValueError('unexpected log entry')
    return out


def verify(folder,path,reader=originals,slots=SLOTS):
    calls={r['bar']:r for r in reader(folder)}
    answers={}
    for bar,r in calls.items():
        for h in HORIZONS:
            p=answer_path(folder,r,h)
            if p.is_file():
                answers[bar,h]=json.loads(p.read_text())['trade']
    issued,settled=set(),set()
    initial_errors,other=Counter(),Counter()
    retries=set()
    lag=[]
    with path.open() as f:
        rows=list(csv.DictReader(f))
    for r in rows:
        bar,t,h=int(r['bar']),int(r['timestamp']),int(r['horizon'])
        check=r['event']
        require(bar in slots and t>=bar and ((r['phase']=='issue' and h==0)
                or (r['phase']=='expiry' and h in HORIZONS)),'log phase')
        if check=='written':
            require(bar not in issued and not h and t>=int(r['evidence'])==calls[bar]['issued']
                    and t-calls[bar]['issued']==int(r['elapsed_ms']),'log time')
            issued.add(bar)
            lag.append(int(r['elapsed_ms']))
        elif check=='verified':
            q=answers[bar,h]
            require((bar,h) not in settled and t>=q['cross_received'] and
                    int(r['evidence'])==q['trade_id'],'log terminal proof')
            settled.add((bar,h))
        elif h:
            other[check]+=1
        else:
            require(bar not in issued,'unexpected replacement')
            initial_errors[check]+=1
            retries.add(bar)
    require(issued==set(calls) and settled==set(answers),'collector and ledger differ')
    return dict(issues=len(issued),outcomes=len(settled),issue_problems=initial_errors,
                affected_bars=len(retries),recovered=len(retries&issued),postponed=other,
                max_signature_to_log_ms=max(lag,default=None))


def export_log(log,path):
    with path.open('x',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(KEYS)
        w.writerows(scrub(log))


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('events',type=Path)
    ap.add_argument('--from-log',type=Path)
    a=ap.parse_args()
    if a.from_log:
        export_log(a.from_log,a.events)
    print(json.dumps(verify(a.folder,a.events),indent=2))
