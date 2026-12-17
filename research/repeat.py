from pathlib import Path
import sys,subprocess,hashlib
if not __debug__:raise RuntimeError('assertions required')
for f in ['CHECKSUMS','plan.sha']:
 for line in Path(f).read_text().splitlines():
  a,n=line.split('  ',1)
  assert hashlib.sha256(Path(n).read_bytes()).hexdigest()==a,n
for cmd in ['simulate','evaluate','extra','verify']:
 subprocess.run([sys.executable,cmd+'.py'],check=True)
import pandas as pd
from pandas.testing import assert_frame_equal
for f in sorted(Path('ref').glob('*.csv')):
 assert_frame_equal(pd.read_csv(f),pd.read_csv(f.name),rtol=1e-7,atol=1e-7)
print('PASS',len(list(Path('ref').glob('*.csv'))),'tables')
