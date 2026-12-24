"""Feed signed inputs or disjoint training windows to the frozen Python and JS runtimes."""
import json
from pathlib import Path
import subprocess
import sys
HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import d2
import ledger
import numpy as np
import pandas as pd
from d2 import d1,VENUE


def runtime():
    return '\n'.join(p.read_text() for p in (d1.HERE/'features.js',
                    d1.HERE/'direction.js',HERE/'pair.js'))


def verify(frames):
    models = dict(d1=d1.load(VENUE),d2=d2.load())
    script = runtime()+"""
const {models, frames} = JSON.parse(require('fs').readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(frames.map(bars => ({
  z: signedFeatures(bars,models.d2.features), ...predictBoth(models,bars)
}))));
"""
    inp = json.dumps(dict(models=models,frames=[b.to_dict('records') for b in frames]),
                     allow_nan=False)
    rows = json.loads(subprocess.check_output(['node','-e',script],text=True,input=inp))
    errors = np.zeros(3)
    for b,out in zip(frames,rows,strict=True):
        ref = d2.compare(b,models['d1'],models['d2'])
        z = d2.inputs(b).iloc[-1].to_numpy()
        errors[0] = max(errors[0],np.max(np.abs(z-out['z'])))
        for i,k in enumerate(['d1','d2'],1):
            if ref[k]['directions'] != out[k]['directions']:
                raise ValueError('prediction mismatch')
            err = np.max(np.abs(np.array(ref[k]['scores'])-out[k]['scores']))
            errors[i] = max(errors[i],err)
    print(len(rows),'windows, max absolute difference for D2 inputs, D1 and D2 scores:', errors)
    if not frames or np.any(errors>np.array([1.1e-6,1e-9,1e-7])):
        raise ValueError('numerical mismatch')


if __name__=='__main__':
    if len(sys.argv)==1:
        b = d2.training_frame()
        verify([b.iloc[i:i+289].reset_index(drop=True)
                for i in np.linspace(0,len(b)-289,48,dtype=int)])
    else:
        verify([pd.DataFrame(r['bars'],columns=r['columns'])
                for r in ledger.originals(Path(sys.argv[1]))])
