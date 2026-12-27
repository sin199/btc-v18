"""Independent Python re-download and event-by-event pass over RG13 days."""
from concurrent.futures import ProcessPoolExecutor,as_completed
import csv
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import sys

from near.readback import one,REPORT,DIR


def requested():
    plan={}
    with (DIR/'price/locked/selected.csv').open() as f:
        for r in csv.DictReader(f):
            stamp=int(r['t'])//60000
            for m in range(stamp,stamp+37):
                date=datetime.fromtimestamp(60*m,timezone.utc).date().isoformat()
                plan.setdefault(date,set()).add(m%1440)
    return plan


def run(folder,source,out=None):
    """A directory of completed decoder receipts allows an optional warm-up pass only."""
    plan=requested()
    folder.mkdir(exist_ok=True,parents=True)
    if source.is_dir() and out is None:
        items=[json.loads(p.read_text()) for p in sorted(source.glob('perp-????-??-??.json'))]
    elif source.is_file() and out is not None:
        with source.open() as f:
            items=list(csv.DictReader(f))
        if [r['date'] for r in items]!=sorted(plan):
            raise ValueError('date coverage')
    else:
        raise ValueError('usage: cache receipt-directory OR cache rollup.csv output.csv')
    records={r['date']:{k:str(r[k]) for k in REPORT} for r in items}
    with (DIR/'price/trades.csv').open() as f:
        hashes={r['date']:r['sha256'] for r in csv.DictReader(f)}
    if len(records)!=len(items) or set(hashes)!=set(plan):
        raise ValueError('manifest')
    if any(r['zip_sha256']!=hashes[d] for d,r in records.items()):
        raise ValueError('changed day')
    matches={}
    workers=int(os.environ.get('NEAR_JOBS','3'))
    if workers not in range(1,5):
        raise ValueError('workers')
    errors={}
    with ProcessPoolExecutor(workers) as pool:
        todo={pool.submit(one,folder,d,plan[d],expected):d for d,expected in records.items()}
        for i,task in enumerate(as_completed(todo),1):
            day=todo[task]
            try:
                matches[day]=task.result()
            except Exception as err:
                errors[day]=str(err)[:160]
                print(day,errors[day],flush=True)
            if i%20==0 or i==len(todo):
                print('decoded',i,'of',len(todo),'errors',len(errors),flush=True)
            if len(errors)>3:
                for f in todo:
                    f.cancel()
                break
    if errors or matches!=records:
        raise ValueError(errors or 'unmatched')
    if out is not None:
        with out.open('x',newline='') as f:
            w=csv.DictWriter(f,fieldnames=REPORT,lineterminator='\n')
            w.writeheader()
            w.writerows(matches[d] for d in sorted(matches))


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
