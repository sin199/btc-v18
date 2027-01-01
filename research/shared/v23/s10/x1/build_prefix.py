"""Construct minimal data tree containing exactly the X1 sample and no later labels."""
import x1
from x1 import R,np,END,AGE
from pathlib import Path
from shutil import copyfile
dest=Path('prefix')
dest.mkdir()
for filename,w in [('binance.bin',10),('okx.bin',9)]:
    n=END*w
    a=np.fromfile(R/filename,'<f8',count=n)
    assert len(a)==n
    a.tofile(dest/filename)
np.savez(dest/'minute.npz',**{member:x1.prefix('minute.npz',member,END)
                  for member in ('c','v','buy')})
np.savez(dest/'okx-minute.npz',a=x1.prefix('okx-minute.npz','a',END-AGE))
for filename in ('shared/v23/t9/early.csv.gz','shared/v23/t9/replication/early_ledger.csv.gz',
                 'shared/w05-absorption/history/minutes.csv.gz'):
    target=dest/filename
    target.parent.mkdir(exist_ok=True,parents=True)
    copyfile(R/filename,target)
print('Minimal development input ready.')
