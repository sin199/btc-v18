"""Match independent raw-price recomputation with S10 pair table, including abstentions."""
import pandas as pd
import numpy as np
from pathlib import Path
import tempfile
import subprocess
import sys

HERE=Path(__file__).resolve().parent
with tempfile.TemporaryDirectory() as d:
    subprocess.run([sys.executable,'-B',str(HERE/'recount.py'),'--out',d],
                   check=True,stdout=subprocess.DEVNULL)
    assert (Path(d)/'recount.csv').read_bytes()==(HERE/'recount.csv').read_bytes()
z=pd.read_csv(HERE/'recount.csv')
p=pd.read_csv(HERE.parent/'results/paired.csv')
assert len(z)==16
fields=['era','venue','h','delay','new','base']
z['new']=z.candidate
z['base']=z.baseline.map({'W':'w','reverse60':'fade'})
r=z.merge(p,on=fields,validate='1:1',suffixes=['_audit','_model'])
assert len(r)==len(z)
for a,b in [('paired_audit','both'),('n','paired_model'),('fixed_audit','fixed_model'),
            ('broken_audit','broken_model'),('no_base','extra')]:
    assert (r[a]==r[b]).all()
for a,b in [('old14','base14'),('old30','base30'),('new14','net14'),('new30','net30')]:
    np.testing.assert_allclose(r[a],r[b],rtol=0,atol=.000001)
for a,b in [('acc_before','old'),('acc_after','accuracy')]:
    np.testing.assert_allclose(r[a]*100,r[b],rtol=0,atol=.000001)
print('All 16 independent comparisons agree')
