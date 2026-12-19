"""Fetch delayed public bars into a staging area and verify against overlapping queries."""
import csv
from datetime import datetime,timezone
import importlib.util
from pathlib import Path
import shutil
import sys
import time

from snapshot import SOURCE
from journal import M,run
from reconcile import validate_overlap,A


def fetch(start,stop,dest,chunk):
    """Use staggered segments on the second read to avoid identical paginated requests."""
    dest.mkdir(parents=True)
    spec = importlib.util.spec_from_file_location('collector03',SOURCE)
    c = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(c)
    log = []
    for left in range(start,stop,chunk*M):
        c.START,c.STOP = left,min(left+chunk*M,stop)
        for k in ('bn','okx'):
            for item,step in [('swap',1),('swap',5),('idx',5),('mark',5)]:
                log.extend(c.one((k,item,step,dest)))
    with (dest/'sources.csv').open('x') as f:
        writer = csv.writer(f,lineterminator='\n')
        writer.writerow(['venue','kind','minutes','end','count','file','url','sha256'])
        writer.writerows(log)


def append(checkout,work,stamp):
    assert __debug__
    work.mkdir(parents=True)
    periods = sorted(p.parent for p in (A/'snapshots').glob('*/sources.csv'))
    parse = lambda t: int(datetime.strptime(t,'%Y%m%dT%H%MZ').replace(tzinfo=timezone.utc).timestamp()*1000)
    start = parse(periods[-1].name)
    stop = parse(stamp)
    assert start<stop and stop%(5*M)==0 and stop+90000<=time.time()*1000
    for d in periods:
        shutil.copytree(d,work/'snapshots'/d.name)
    main = work/'snapshots'/stamp
    repeat = work/'confirm'/stamp
    fetch(start,stop,main,295)
    fetch(start-15*M,stop,repeat,245)
    validate_overlap(periods,main,repeat)
    run(checkout,work/'snapshots',work/'journal',A)
    artifacts = [Path('snapshots')/stamp,Path('confirm')/stamp,Path('journal')/(stamp+'.csv')]
    for rel in artifacts:
        assert not (A/rel).exists()
    for rel in artifacts:
        src,dst = work/rel,A/rel
        if src.is_dir():
            shutil.copytree(src,dst)
        else:
            shutil.copyfile(src,dst)
    print('Verified',stamp,'against two public query ranges and all earlier committed rows.')


if __name__=='__main__':
    append(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
