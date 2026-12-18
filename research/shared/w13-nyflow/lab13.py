"""Register a historical BTC Lab experiment, or replay the original receipt unchanged."""
from pathlib import Path
import argparse
import gzip
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
from source13 import flows,flow_sha,np,F,W12
PACKAGE = HERE/'models/absorb'


def enriched(data,base,dataset):
    from core import digest,canonical
    original = base/'original'
    meta = data.archive(HERE.parents[1],original)
    _,rows,funding = data.load(original)
    x = flows()
    src = {k:flow_sha(a) for k,a in x.items()}
    mixed = {}
    for r in rows:
        k = r['venue']
        a = x[k]
        j = (r['t']-int(a[0,0]))//F
        assert r['t']==a[j,0] and abs(r['v']-a[j,5])<=1e-6
        if k=='bn':
            assert abs(a[j,6]-r['buy'])<=1e-6
        r['buy'] = float(a[j,6]) if np.isfinite(a[j,6]) else None
        if k not in mixed:
            mixed[k] = digest(canonical([r['source_sha'],src[k]]))
        r['source_sha'] = mixed[k]
    return data.snapshot(dataset,rows,funding,dict(original=meta['dataset_id'],flow_arrays=src))



def run(lab,dest,receipt):
    assert __debug__ and not dest.exists()
    for folder,manifest in [(HERE,'INPUTS.sha256'),(lab,W12/'LAB.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',str(HERE/manifest)],cwd=folder,check=True)
    sys.path.insert(0,str(lab))
    import data,registry,runner,evaluate
    from core import DAY,ARCHIVE_END,VENUES,read
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        dataset = base/'snapshot'
        m = enriched(data,base,dataset)
        spec = dict(experiment_id='w13-ny-01',participant='codex-b',model_id='nyflow-v1',
                    mode='historical',start=ARCHIVE_END-90*DAY,end=ARCHIVE_END,
                    venues=list(VENUES),lookback=14,cooldown=6,command=['python','model.py'],
                    hypothesis='NY 09:15/10:15 ET weekdays, lagged 60min price momentum opposing local net taker flow, W13-NY-01',
                    training_last_label_ms=None,training_sources=read(PACKAGE/'provenance.json')['training_sources'],
                    dataset_id=m['dataset_id'],valid_until=None)
        if receipt is None:
            root = registry.register(base,spec,PACKAGE)
        else:
            root = base/'reuse'
            shutil.copytree(PACKAGE,root/'model',ignore=shutil.ignore_patterns('__pycache__'))
            shutil.copyfile(receipt,root/'registration.json')
        r = registry.open_registration(root)
        assert r['spec']==spec and r['spec']['mode']=='historical'
        shutil.copyfile(root/'registration.json',dest/'registration.json')
        shutil.copyfile(dataset/'manifest.json',dest/'manifest.json')
        print(r['registration_id'],flush=True)
        stream = base/'decisions.jsonl'
        assert runner.replay(root,dataset,stream)==2*90*288
        with stream.open('rb') as inp, gzip.GzipFile(str(dest/'decisions.jsonl.gz'),'wb',mtime=0) as out:
            shutil.copyfileobj(inp,out)
        result = evaluate.evaluate(root,dataset,stream,dest/'result.json')
        print(result['result_id'],flush=True)


if __name__=='__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('lab',type=Path)
    ap.add_argument('output',type=Path)
    ap.add_argument('--receipt',type=Path)
    args = ap.parse_args()
    run(args.lab.resolve(),args.output,args.receipt)
