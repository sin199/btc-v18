"""Fetch only the older comparison's 592 public perp days if its checked slices are absent."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import csv
import sys
from .files import PARENT,check,jobs
from .pace.recheck import inventories
from .tape import program_ok
from spot.prints.collect import ensure,FORMAT
from spot.prints.source import partitions


def run(program,path):
    program_ok()
    first,_,_=inventories()
    plan=partitions()
    path.mkdir(exist_ok=True,parents=True)
    with (PARENT/'spot/prints/archives.csv').open() as f:
        items=[tuple(row) for row in csv.reader(f) if row[0]=='perp']
    check([r[1] for r in items]==first.date.tolist(),'H dates')
    def one(row):
        return ensure(program,path,row,plan[row[:2]])
    with ThreadPoolExecutor(jobs()) as pool:
        for i,(v,r) in enumerate(zip(pool.map(one,items),first.to_dict('records'),strict=True),1):
            check(all(str(v[key])==str(r[key]) for key in FORMAT),('H mismatch',r['date']))
    print('Verified prior decoded U-margined futures days',i)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
