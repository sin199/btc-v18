"""Frozen inference wrapper. Draft/fixture mode only until reviewed and preregistered."""
import argparse,json,csv,hashlib,subprocess,tempfile
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[1];F=300000
def check_freeze(history):
    f=json.loads((HERE/'freeze.json').read_text())
    for key,expected in f['sha256'].items():
        root=history if key.startswith('history/') else ROOT
        p=root/key.split('/',1)[1]
        if hashlib.sha256(p.read_bytes()).hexdigest()!=expected:raise ValueError('hash mismatch '+key)
    return f
def main():
    p=argparse.ArgumentParser();p.add_argument('bars',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--venue',choices=['bn','okx'],required=True);p.add_argument('--history',type=Path,default=ROOT.parent/'btc-history')
    p.add_argument('--mode',choices=['full','price'],required=True);p.add_argument('--extras',type=Path);p.add_argument('--fixture',action='store_true')
    a=p.parse_args();f=check_freeze(a.history);k=a.venue
    from register import registered
    if not registered(f) and not a.fixture:raise SystemExit('DRAFT: do not infer until approved; --fixture only for synthetic/replay tests')
    start=json.loads((ROOT/'web'/f'{k}.json').read_text())['start']
    h=np.fromfile(ROOT/'research'/('binance.bin' if k=='bn' else 'okx.bin'),dtype='<f8').reshape(-1,10 if k=='bn' else 9)
    # 22 days of historical bars give V15 same-slot volume and hourly warm-up.
    h=h[-22*288:]
    bars=(h[:,[0,1,2,3,4,5,6,8,9,7]] if k=='bn' else h).tolist()
    asof={};extras={}
    if a.extras:
        # External source adapter must emit validated features; not silently substitute price.
        for r in json.loads(a.extras.read_text()):
            if not r.get('verified') or r['available_ms']>r['t']+F+60000:continue
            if r['t'] in extras:raise ValueError('duplicate extras')
            if len(r['extra'])!=(22 if k=='bn' else 14) or not np.isfinite(r['extra']).all():raise ValueError('extra dimensions')
            extras[r['t']]=r['extra']
    prev=start-F
    with a.bars.open() as stream:
        for r in csv.DictReader(stream):
            t=int(r['t']);at=int(r['available_ms'])
            if not a.fixture:
                import re,time
                if not re.fullmatch('[0-9a-f]{64}',r['source_sha']) or at<t+F or at>time.time_ns()//1000000:raise ValueError('provenance/availability')
            if t<=prev or t%F or t<start:raise ValueError('bad timestamp')
            prev=t
            b=[t]+[float(r[x]) for x in ['o','h','l','c','v','q','index','mark']]
            if k=='bn':b.append(float(r['buy']))
            if not np.isfinite(b).all() or not all(x>0 for x in b[1:9]) or not b[3]<=min(b[1],b[4])<=max(b[1],b[4])<=b[2] or (k=='bn' and not 0<=b[9]<=b[5]):raise ValueError('invalid bar')
            asof[t]=at;bars.append(b)
    data=dict(venue=k,mode=a.mode,bars=bars,extras=extras,freeze=f,asof=asof,fixture=a.fixture)
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'input.json';path.write_text(json.dumps(data,allow_nan=False))
        subprocess.run(['node',str(HERE/'predict.mjs'),str(path),str(a.history.resolve()),str(a.output.resolve())],check=True)
if __name__=='__main__':main()
