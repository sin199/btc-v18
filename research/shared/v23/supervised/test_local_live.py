"""Compare L1 to Python in both directions, including isolated, flat and mirrored inputs."""
import json
import subprocess
import numpy as np
import pandas as pd
from test_d6 import HERE, samples, d6
import local

JS = r"""
import {loadLocal, predictLocal} from './live/local.mjs';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const {windows, venue} = JSON.parse(readFileSync(0,'utf8'));
const model = readFileSync('../d6/local_weights/'+venue+'.json');
const m=await loadLocal(venue,async url=>{
  assert(url.pathname.endsWith('/local-'+venue+'.json'));
  return new Response(model);
});
const other=venue==='bn'?'okx':'bn';
await assert.rejects(loadLocal(other,async()=>new Response(model)));
await assert.rejects(loadLocal(venue,async()=>new Response(model.toString()+' ')));
const b=windows[0].slice(-13), t=b.at(-1).t;
const score=(a,now=t)=>predictLocal(venue,a,now,m).scores;
assert.throws(()=>score(b,t-1));
assert.throws(()=>score(b,t+300000));
assert.throws(()=>score(b.slice(1)));
for (const edit of [{t:b[0].t+1},{venue:other},{symbol:'other'},{volume:0},{open:NaN},{high:0}])
  assert.throws(()=>score(b.with(0,{...b[0],...edit})));
const rows=windows.map(w=>score(w.slice(-13),w.at(-1).t+4400));
assert.deepEqual(rows.at(-4),[0,0,0]);
assert.deepEqual(rows[0],score(windows[0]));
console.log(JSON.stringify(rows));
"""

for venue in ('okx','bn'):
    windows,_=samples(venue,d6.load(venue))
    model=local.load(venue)
    expected=[local.predict(pd.DataFrame(b[-13:]),model)[-1] for b in windows]
    out=subprocess.check_output(['node','--input-type=module','-e',JS],cwd=HERE,
        input=json.dumps(dict(venue=venue,windows=windows),allow_nan=False),text=True)
    np.testing.assert_array_equal(json.loads(out),expected)
    print(venue,len(expected),'L1 windows match exactly')
