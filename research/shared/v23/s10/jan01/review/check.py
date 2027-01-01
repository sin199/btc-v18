"""Rebuild anonymized input and verify independent decimal pricing."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
names=dict(a='S',b='C',c='w',d='J')
keys=['venue','h','delay','model']
with TemporaryDirectory() as tmp:
    d=Path(tmp)
    with (ROOT/'locked.csv').open() as f,(d/'masked.csv').open('w',newline='') as out:
        writer=csv.writer(out)
        writer.writerow(['venue','t','h',*names])
        for row in csv.DictReader(f):
            writer.writerow([row[k] for k in ['venue','t','h',*names.values()]])
    run([sys.executable,'-B',str(HERE/'recount.py'),str(d/'masked.csv'),'--out',str(d/'calc.csv')],check=True)
    assert (d/'calc.csv').read_bytes()==(HERE/'recount.csv').read_bytes()
z=pd.read_csv(HERE/'recount.csv')
z['model']=z.model.map(names)
z=z.set_index(keys).sort_index()
q=pd.read_csv(ROOT/'results/scores.csv')
q=q[q.model.isin(names.values())]
a=q[q['sample'].eq('same')].set_index(keys).sort_index()
b=q[q['sample'].eq('own')].set_index(keys).sort_index()
assert len(z)==48 and z.index.equals(a.index) and z.index.equals(b.index)
for old,new in [('paired','n'),('paired','issued'),('base_hits','w_hits'),('hits','hits'),
                ('extra','extra'),('dropped','dropped'),('fixed','fixed'),('broken','broken')]:
    assert (z[old]==a[new]).all()
assert (z.issued==b.issued).all()
for name in ['net14','net30']:
    np.testing.assert_allclose(z[name],a[name],rtol=0,atol=1e-7,equal_nan=True)
print('All 48 masked table comparisons agree')
