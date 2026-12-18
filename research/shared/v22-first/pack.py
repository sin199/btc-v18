"""Optional. Compress public minute archives, retaining just the missing fields."""
import sys
from pathlib import Path
import json
from hashlib import sha256
import pandas as pd
import numpy as np

T, M, MAIN, EXTRA = 1765843200000,60000,365*1440,2400


def ok(data):
    assert data['code']=='0' and all(r[-1]=='1' for r in data['data'])
    return np.array(data['data'][::-1],float)[:,:5]


def pack(src,out):
    manifest = pd.read_csv(src/'sources.csv')
    bn, a, gaps = [],[],[]
    for r in manifest.itertuples():
        f = src/r.file
        assert sha256(f.read_bytes()).hexdigest()==r.sha256
        if f.suffix=='.zip':
            bn.append(pd.read_csv(f,usecols=[0,1,2,3,4,5,9]).to_numpy(float))
        elif f.name.startswith('gap'):
            gaps.append(ok(json.loads(f.read_text())))
        elif f.name.startswith('bn'):
            tail = np.array(json.loads(f.read_text()),float)[:,[0,1,2,3,4,5,9]]
        else:
            a.append(ok(json.loads(f.read_text())))
    original = np.vstack(bn)
    original = original[original[:,0]>=T]
    np.testing.assert_array_equal(original[:,0],T+np.arange(MAIN)*M)
    with np.load(Path(__file__).resolve().parents[2]/'minute.npz') as z:
        for col,name in zip((4,5,6),('c','v','buy')):
            np.testing.assert_array_equal(original[:,col],z[name].ravel())
    # Store O/H/L as signed 0.1 USDT increments relative to each minute close.
    increments = np.rint((original[:,1:4]-original[:,4:5])*10).astype('<i4')
    np.testing.assert_allclose(increments/10+original[:,4:5],original[:,1:4],rtol=0,atol=1e-8)
    out.mkdir(parents=True)
    np.savez_compressed(out/'minutes.npz',bn=increments,bn_tail=tail,okx_tail=np.vstack(a[::-1]),
                        okx_gaps=np.vstack(gaps))
    (out/'sources.csv').write_bytes((src/'sources.csv').read_bytes())


if __name__=='__main__':
    pack(*map(Path,sys.argv[1:]))
