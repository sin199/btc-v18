"""Five D1-only pilot calls. Read the exact pre-maturity Git objects and raw trade IDs."""
import argparse
import csv
import json
import subprocess
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import ledger
import market
import observe
import pandas as pd
from d2 import d1,VENUE

COMMIT='2fb4c88cd2d20a5c621cac26d13eac5ac8d33bd0'
PREFIX='research/shared/v23/paired/pilot/issues/'
T=ledger.START-5*d1.STEP


def verify(folder,fresh=None):
    committed=int(subprocess.check_output(['git','show','-s','--format=%ct',COMMIT],cwd=HERE))*1000
    weights=d1.load(VENUE)
    rows=[]
    ready=set((folder/"answers").glob("*.json"))
    for bar in range(T,ledger.START,d1.STEP):
        stem=ledger.name(bar)
        p=folder/'issues'/(stem+'.json')
        frozen=subprocess.check_output(['git','show',COMMIT+':'+PREFIX+p.name],cwd=HERE)
        ledger.require(frozen==p.read_bytes(),'original changed')
        r=observe.read_call(p)
        ledger.require(r['issued']<=committed+999<r['issued']+1800000,'retrospective pilot')
        calc=d1.predict(weights,pd.DataFrame(r['bars']))
        ledger.require(all(r[k]==v for k,v in calc.items()),'pilot model changed')
        for j,h in enumerate(ledger.HORIZONS):
            due=ledger.due(r,h)
            report=folder/'answers'/f'{stem}-{h}.json'
            if report not in ready:
                continue
            item=json.loads(report.read_text())
            ledger.require(item['sha256']==d1.digest(p) and item['horizon']==h
                           and due<=observe.now(),'issue link')
            q=observe.adjudicate(r,j,item['trade'])
            receipt=(fresh or folder/'checks')/report.name
            if fresh and not receipt.exists():
                newer=market.first(due)
                if newer:
                    observe.create(receipt,dict(sha256=d1.digest(report),trade=newer))
            if receipt.exists():
                other=json.loads(receipt.read_text())
                ledger.require(other['sha256']==d1.digest(report),'check link')
                market.valid_trade(other['trade'],due,observe.now())
                ledger.require(all(other['trade'][k]==v for k,v in item['trade'].items() if k!='received'),
                               'pilot exchange conflict')
            rows.append(dict(bar=bar,issued=r['issued'],price=r['price'],minutes=h,
                             side=r['directions'][j],due=due,previous_t=q['previous_t'],
                             previous_id=q['previous_trade_id'],end_t=q['t'],end_id=q['trade_id'],
                             end_price=q['price'],hit=int(q['correct']),rechecked=int(receipt.exists())))
    ledger.require(len(rows)==len(ready),'unbound proof')
    return rows


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--source',type=Path,default=HERE)
    ap.add_argument('--fresh',type=Path,help='optional new directory for online cross-checks')
    ap.add_argument('--csv',type=Path)
    args=ap.parse_args()
    rows=verify(args.source,args.fresh)
    for h in ledger.HORIZONS:
        group=[r for r in rows if r['minutes']==h]
        print(h,len(group),'verified',sum(r['hit'] for r in group),'correct',
              sum(r['rechecked'] for r in group),'rechecked')
    if args.csv:
        with args.csv.open('x',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
            w.writeheader()
            w.writerows(rows)
