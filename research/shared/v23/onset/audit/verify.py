"""Recreate the blind input and compare both ledgers to their committed copies."""
from pathlib import Path
import json
import hashlib
import subprocess
import sys
import pandas as pd
from mask import mask

HERE = Path(__file__).resolve().parent
O = HERE.parent


def run(file,*args,**kwargs):
    subprocess.run([sys.executable,'-B',str(HERE/file),*args],check=True,**kwargs)


def verify(out):
    out.mkdir(exist_ok=True,parents=True)
    names = json.loads((HERE/'map.json').read_text())
    src = out/'anon.csv.gz'
    mask(O/'locked.csv.gz',src,names)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == '4fcab3c22d7c8819b046e381574e31f18de135d9c2cfd920d5f280adc3a69522'
    run('blind.py',src,out/'totals.csv')
    keys = ['period','venue','method','delay']
    b = pd.read_csv(out/'totals.csv').set_index(keys).sort_index()
    a = pd.read_csv(O/'results/summary.csv')
    a['method'] = a.method.map(names)
    a = a.set_index(keys).sort_index()
    pd.testing.assert_frame_equal(b, a[b.columns], check_dtype=False, check_exact=True)
    print('timing',len(a),'groups reproduced')
    with (out/'cash.csv').open('w') as f:
        run('cash.py', stdout=f)
    for name in ('totals.csv','cash.csv'):
        assert (out/name).read_bytes()==(HERE/name).read_bytes(),name
    run('trend.py',O/'trend16',O.parents[1]/'v21-trend')


if __name__=='__main__':
    verify(Path(sys.argv[1]))
