"""Preserve historical original alerts and produce reviewable forward price baseline packages."""
import csv,shutil
from pathlib import Path
from core import *
from data import load
from registry import register,open_registration
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1]
def archive_package(root,output,method):
    need(method in ('R15','Neutral','Price'),'unknown baseline')
    root=Path(root);output=Path(output);output.mkdir(parents=True)
    source=root/'ref/scores.csv';alerts=root/'ref/alerts.csv'
    ready=set();calls={}
    for r in csv.DictReader(source.open()):
        if r['test']=='True':ready.add((r['k'],int(r['i'])))
    for r in csv.DictReader(alerts.open()):
        if r['method']==method:calls[r['k'],int(r['i'])]=int(r['s'])
    need(set(calls)<=ready,'unexpected baseline alert')
    table={f'{k}:{1765843200000+i*F}':calls.get((k,i),0) for k,i in sorted(ready)}
    put(output/'signals.json',table)
    put(output/'provenance.json',dict(kind='historical-replay-only',method=method,source_hashes={'scores.csv':sha(source),'alerts.csv':sha(alerts)}))
    new(output/'model.py',b"""import json,sys
table=json.load(open('signals.json'))
for l in sys.stdin:
 q=json.loads(l);key=f"{q['venue']}:{q['t']}"
 print(json.dumps(dict(side=table.get(key,0),status='ready' if key in table else 'missing')),flush=True)
""")
def deploy_package(output,neutral=False):
    output=Path(output);output.mkdir(parents=True)
    for n in ('engine.mjs','bn.json','okx.json'):shutil.copyfile(ROOT/'web'/n,output/n)
    shutil.copyfile(HERE/'models/v18/model.mjs',output/'model.mjs')
    # Checked in separately as derived historical calibration, not refitted.
    cuts=read(HERE/'neutral_cuts.json')
    for k in VENUES:need(sha(output/(k+'.json'))==cuts[k]['model_sha'],'baseline model changed')
    put(output/'settings.json',dict(neutral=neutral,cuts={k:cuts[k]['cut'] for k in VENUES}))
