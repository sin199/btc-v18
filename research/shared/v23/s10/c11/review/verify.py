"""Rebuild masked inputs and compare independent Decimal counts with all 30m reports."""
from pathlib import Path
import subprocess
from hashlib import sha256
import gzip
import sys
import tempfile
import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
key=['period','venue','h','delay','model']


def run():
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'blind.csv.gz'
        f=pd.read_csv(ROOT/'locked/decisions.csv.gz')
        b=f[['period','venue','h','t','strong','axis','C','w','L','A']].copy()
        b.columns=['period','venue','h','t','strong','axis','u','v','x','y']
        b.to_csv(path,index=False,compression={'method':'gzip','mtime':0})
        # Match the uncompressed original. Gzip headers include write time.
        with gzip.open(path,'rb') as inp:
            assert sha256(inp.read()).hexdigest()=='33023549621ede3c85023bec6fc34190df4c8a8645ca68f233ef2fa85fc1d33a'
        subprocess.run([sys.executable,'-B',str(HERE/'recount.py'),str(path),'--out',tmp],check=True)
        assert (Path(tmp)/'recount.csv').read_bytes()==(HERE/'recount.csv').read_bytes()
    r=pd.read_csv(HERE/'recount.csv')
    r['model']=r.pair.map({'v_to_u':'C','x_to_y':'A'})
    a=r.set_index(key).sort_index()
    assert len(a)==16 and a.index.is_unique
    z=pd.read_csv(ROOT/'summary.csv')
    for name,metrics in [('all',{'n':'n','old_hits':'old','new_hits':'new','fixed':'fixed',
                                 'broken':'broken','new_calls':'issued','old_calls':'issued',
                                 'missing':'missing','old_net14':'old14','new_net14':'new14'}),
                         ('strong',{'strong_n':'n','continue_old':'old_cont','continue_new':'new_cont',
                                    'reverse_new':'new_rev','reverse_old':'old_rev',
                                    'continue_n':'cont','reverse_n':'rev'})]:
        p=z[(z.h==30)&(z.group==name)].set_index(key).sort_index()
        assert a.index.equals(p.index)
        for k,v in metrics.items():
            np.testing.assert_allclose(a[k],p[v],rtol=0,atol=1e-7)
    print("16 matched groups, both full and strong-move metrics agree")


if __name__=='__main__':
    run()
