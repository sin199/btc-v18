"""Independently computed records were produced blind to method names."""
import sys
import json
import hashlib
import subprocess
from pathlib import Path
import numpy as np
import pandas as pd

here=Path(__file__).resolve().parent
out=Path(sys.argv[1])
out.mkdir(exist_ok=True,parents=True)
def run(name,*args):
    subprocess.run([sys.executable,'-B',here/name,*args],check=True)

masked=out/'masked.csv'
run('test_blind.py')
run('mask.py',here.parent/'locked.csv.gz',here/'names.json',masked)
assert hashlib.sha256(masked.read_bytes()).hexdigest()=='16c226cf120e143ad17fa1f3b0dc54674ab62474b81946c5730cf1e84dd70a6e'
run('blind.py',masked,out)
a=pd.read_csv(here.parent/'results/ledger.csv.gz')
a['method']=a.method.map(json.loads((here/'names.json').read_text()))
keys=['period','venue','method','t','delay']
a=a.set_index(keys).sort_index()
assert a.index.is_unique
for name in ('audit.csv','cash.csv'):
    assert (out/name).read_bytes()==(here/name).read_bytes()
    b=pd.read_csv(out/name).set_index(keys).sort_index()
    pd.testing.assert_index_equal(a.index,b.index)
    if name=='audit.csv':
        pd.testing.assert_frame_equal(a[b.columns],b,check_dtype=False,check_exact=True)
    else:
        np.testing.assert_allclose(a[b.columns],b,atol=1e-7,rtol=0,equal_nan=True)
    print(name,len(b),'rows verified')
