"""Register a historical BTC Lab experiment, or replay the original receipt unchanged."""
from pathlib import Path
import argparse
import gzip
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
PACKAGE = HERE/'models/nyopen'


def run(lab,dest,receipt):
    assert __debug__ and not dest.exists()
    for folder,manifest in [(HERE,'INPUTS.sha256'),(lab,'LAB.sha256')]:
        subprocess.run(['sha256sum','--quiet','-c',str(HERE/manifest)],cwd=folder,check=True)
    sys.path.insert(0,str(lab))
    import data,registry,runner,evaluate
    from core import DAY,ARCHIVE_END,VENUES,read
    dest.mkdir(parents=True)
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        dataset = base/'snapshot'
        m = data.archive(HERE.parents[1],dataset)
        spec = dict(experiment_id='w12-ny-01',participant='codex-b',model_id='nyopen-v1',
                    mode='historical',start=ARCHIVE_END-90*DAY,end=ARCHIVE_END,
                    venues=list(VENUES),lookback=13,cooldown=6,command=['python','model.py'],
                    hypothesis='NY 09:15 ET weekday 60min momentum if abs return >=14bp, W12-NY-01',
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
