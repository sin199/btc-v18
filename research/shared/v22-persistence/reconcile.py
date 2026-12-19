"""Validate public raw overlaps. Historical repairs are kept in a separate series."""
import csv
from hashlib import sha256
import gzip
from pathlib import Path
import json
import sys
from journal import OLD,HERE,M,BASE,read,data

FIRST = '20261219T0100Z'
A = HERE/'settled'


def raw(paths):
    result = {}
    for d in paths:
        files = read(d/'sources.csv')
        assert {r['file'] for r in files}=={p.name for p in d.glob('*.gz')}
        for r in files:
            if r['kind']=='spot':
                continue
            body = gzip.decompress((d/r['file']).read_bytes())
            assert sha256(body).hexdigest()==r['sha256']
            x = json.loads(body)
            if r['venue']=='okx':
                assert x['code']=='0' and all(p[-1]=='1' for p in x['data'])
                x = x['data'][::-1]
            assert len(x)==int(r['count'])
            step = int(r['minutes'])
            for n,v in enumerate(x):
                t = int(v[0])
                assert t==int(r['end'])-(len(x)-n)*step*M
                key = (r['venue'],r['kind'],step,t)
                assert key not in result
                result[key] = v
    return result


def compare(keys,a,b):
    conflicts = [key for key in keys if a.get(key)!=b.get(key)]
    if conflicts:
        raise ValueError(f'Unsettled bars: {conflicts[:12]}')


def validate_overlap(prior,main,repeat):
    allbars = raw([OLD/'inputs',*prior,main])
    second = raw([repeat])
    new = raw([main])
    assert new.keys()<=second.keys()
    first = min(k[-1] for k in new)
    for venue in ['bn','okx']:
        for field in ['swap','mark','idx']:
            assert (venue,field,5,first-5*M) in second
    compare(second,allbars,second)
    data([OLD/'inputs',*prior,main])


def audit(dest):
    assert __debug__
    final = A/'snapshots'/FIRST
    overlap = HERE/'revisions/overlap'
    validate_overlap([],final,overlap)
    stable = raw([OLD/'inputs',final])
    early = HERE/'revisions/early0100'
    later = HERE/'revisions/second0100'
    attempts = [('first',raw([early])),('retry',raw([later])),
                ('archive',raw(sorted((HERE/'snapshots').iterdir())))]
    changes = []
    for name,items in attempts:
        for key,v in sorted(items.items()):
            if stable[key]!=v:
                venue,field,minutes,start = key
                changes.append([name,venue,field,minutes,start+minutes*M,v[4],stable[key][4]])
    for file in ['bn0841','bn0856']:
        row, = json.loads(gzip.decompress((HERE/f'due/{file}.json.gz').read_bytes()))
        new = stable['bn','swap',1,int(row[0])]
        if row!=new:
            changes.append(['interim','bn','swap',1,int(row[0])+M,row[4],new[4]])
    old = read(HERE/'journal/20261219T0055Z.csv')
    updated = read(A/f'journal/{FIRST}.csv')
    assert len(updated)==len(old)+2
    edits = [(a['venue'],a['beijing'],k,a[k],b[k]) for a,b in zip(old,updated)
             for k in a if a[k] and a[k]!=b[k]]
    assert edits==[('bn','2026-12-19 08:40','price','46159.7','46161.5')]
    for p in (HERE/'due').glob('*.csv'):
        for mark in read(p):
            r, = [x for x in updated if x['venue']==mark['venue'] and x['t']==mark['original_ms']]
            field = mark['clock']+mark['minutes']
            assert r['side']==mark['side'] and r[field]==mark['right']
            assert float(r[field+'_close'])==float(stable[mark['venue'],'swap',1,int(mark['due_ms'])-M][4])
    for d in sorted((A/'snapshots').glob('*')):
        if d.name>FIRST:
            prev = sorted(x for x in (A/'snapshots').glob('*') if x.name<d.name)
            validate_overlap(prev,d,A/'confirm'/d.name)
    with dest.open('x') as fp:
        w = csv.writer(fp,lineterminator='\n')
        w.writerow(['source','venue','kind','minutes','close_ms','first_close','rechecked_close'])
        w.writerows(changes)
    print('Matched 75 minutes of overlapping raw data. Historical decision changes: 0')


if __name__=='__main__':
    audit(Path(sys.argv[1]))
