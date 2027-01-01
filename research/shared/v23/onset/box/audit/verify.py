from pathlib import Path
import sys
import subprocess
import hashlib
import json
import pandas as pd

here = Path(__file__).resolve().parent
b = here.parent
dst = Path(sys.argv[1])
dst.mkdir(exist_ok=True,parents=True)
calls = dst/'b13-masked.csv'
subprocess.run([sys.executable,'-B',here/'mask.py',b/'locked.csv.gz',here/'names.json',calls],check=True)
assert hashlib.sha256(calls.read_bytes()).hexdigest()=='a14490e1f2ef9100884b17981f86f5ce178711012d7b65b2dbece313e9eb0ef6'
subprocess.run([sys.executable,'-B',here/'blind.py',calls,dst/'audit.csv'],check=True)
assert (dst/'audit.csv').read_bytes()==(here/'audit.csv').read_bytes()
a = pd.read_csv(here/'audit.csv')
x = pd.read_csv(b/'results/ledger.csv.gz').query('delay == 5').copy()
x['method'] = x.method.map(json.loads((here/'names.json').read_text()))
key = ['period','venue','method','t']
pd.testing.assert_frame_equal(a.set_index(key).sort_index(),
     x[a.columns].set_index(key).sort_index(),check_dtype=False,check_exact=True)
print('verified',len(a),'rows')
