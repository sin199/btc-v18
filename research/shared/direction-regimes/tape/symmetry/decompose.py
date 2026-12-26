"""Algebraic sign decomposition. No test outcomes, model fitting or threshold search."""
from hashlib import sha256
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd
from tape.source import ROOT
from tape.predict import features


def split(model,x):
    beta=np.array(model['coef'])
    diff=beta[0]-beta[1]
    slopes=diff[1:]/np.array(model['sd'])
    offset=diff[0]-slopes@np.array(model['mean'])
    variable=x@slopes
    return offset,variable,slopes


def run(locked,out):
    for row in (ROOT/'TAPE_LOCK.sha256').read_text().splitlines():
        digest,file=row.split()
        assert sha256((locked/Path(file).name).read_bytes()).hexdigest()==digest
    weights=json.loads((locked/'weights.json').read_text())
    original=pd.read_csv(locked/'calls.csv')
    raw=pd.read_csv(locked/'inputs.csv')
    predictors=original[['t']].merge(raw,how='left',validate='one_to_one')
    assert len(predictors)==665 and (predictors.ready==1).all()
    np.testing.assert_array_equal(predictors.G,original.G)
    x=features(predictors)
    tagged=original[['t']].copy()
    tagged['G']=np.sign(original.G)
    parts={}
    for k in ('C','F'):
        w=weights[k]
        a=x[w['columns']].to_numpy()
        b,odd,slopes=split(w,a)
        check,rev,_=split(w,-a)
        assert b==check
        np.testing.assert_array_equal(odd,-rev)
        old=np.sign(original[k])
        np.testing.assert_array_equal(np.sign(b+odd),old)
        tagged[k]=old
        tagged[k+'0']=np.sign(odd).astype(int)
        tagged[k+'_odd']=odd
        parts[k]=dict(offset=float(b),raw_slopes=slopes.tolist(),
                      closest_to_zero=float(np.min(np.abs(odd))),
                      original_longs=int((old>0).sum()),projected_longs=int((odd>0).sum()),
                      projected_ties=int((odd==0).sum()))
    out.mkdir()
    tagged.to_csv(out/'directions.csv',index=False,float_format='%.16g')
    (out/'terms.json').write_text(json.dumps(parts,sort_keys=True,indent=2,allow_nan=False)+'\n')
    print({k:{j:s for j,s in v.items() if j!='raw_slopes'} for k,v in parts.items()})


if __name__=='__main__':
    assert __debug__
    run(*map(Path,sys.argv[1:]))
