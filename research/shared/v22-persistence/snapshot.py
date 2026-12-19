"""Append a contiguous slice of public data only. Never overwrite an existing snapshot."""
import csv
from datetime import datetime
import importlib.util
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT.parent/'v22-hold/collect.py'
EPOCH = 1797638400000


def fetch(end,dest):
    assert __debug__
    stop = int(datetime.strptime(end,'%Y-%m-%dT%H:%M%z').timestamp()*1000)
    dest.mkdir(parents=True)
    files = sorted(dest.parent.glob('*/sources.csv'))
    start = EPOCH
    for old in files:
        with old.open() as fp:
            start = max(start,max(int(r['end']) for r in csv.DictReader(fp)))
    assert start<stop<time.time()*1000 and stop%300000==0
    spec = importlib.util.spec_from_file_location('archive03',SOURCE)
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    c.START,c.STOP = start,stop
    groups = [c.one((k,kind,step,dest)) for k in ('bn','okx')
              for kind,step in [('swap',1),('swap',5),('idx',5),('mark',5)]]
    with (dest/'sources.csv').open('x') as f:
        w = csv.writer(f,lineterminator='\n')
        w.writerow(['venue','kind','minutes','end','count','file','url','sha256'])
        for g in groups:
            w.writerows(g)


if __name__=='__main__':
    fetch(sys.argv[1],Path(sys.argv[2]))
