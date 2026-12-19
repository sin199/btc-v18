"""Checkpoint only point-in-time fields. Test unchanged prefixes before publishing."""
from datetime import datetime,timezone,timedelta
from hashlib import sha256
from pathlib import Path
import csv
import gzip
import json
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
OLD = HERE.parent/'v22-hold'
M = 60000
START = 1797379200000
BASE = 1797638400000
OBSERVE = BASE+60*M
END = OBSERVE+30*1440*M
ZONE = timezone(timedelta(hours=8))


def data(directories):
    raw = {}
    for d in directories:
        with (d/'sources.csv').open() as f:
            manifest = list(csv.DictReader(f))
        assert sorted(r['file'] for r in manifest)==sorted(p.name for p in d.glob('*.gz'))
        for r in manifest:
            if r['kind']=='spot':
                continue
            k,step = r['venue'],int(r['minutes'])
            with gzip.open(d/r['file']) as stream:
                blob = stream.read()
            assert sha256(blob).hexdigest()==r['sha256']
            obj = json.loads(blob)
            if k=='okx':
                assert obj['code']=='0' and all(z[-1]=='1' for z in obj['data'])
                obj = obj['data'][::-1]
            assert len(obj)==int(r['count']) and int(obj[-1][0])+step*M==int(r['end'])
            raw.setdefault((k,r['kind'],step),[]).extend(obj)
    for (k,kind,step),values in raw.items():
        values.sort(key=lambda z:int(z[0]))
        assert all(int(z[0])==START+i*step*M for i,z in enumerate(values))
    stop = START+len(raw['bn','swap',1])*M
    assert all(START+len(v)*key[-1]*M==stop for key,v in raw.items())
    feed,minute = {},{}
    for k in ['bn','okx']:
        minute[k] = {int(z[0]):list(map(float,z[1:5])) for z in raw[k,'swap',1]}
        feed[k] = []
        for z,idx,mark in zip(raw[k,'swap',5],raw[k,'idx',5],raw[k,'mark',5],strict=True):
            t = int(z[0])
            a = [minute[k][t+j*M] for j in range(5)]
            assert list(map(float,z[1:5]))==[a[0][0],max(x[1] for x in a),min(x[2] for x in a),a[-1][3]]
            feed[k].append([t,*map(float,z[1:5]),float(z[5 if k=='bn' else 6]),float(z[7]),
                            float(z[9]) if k=='bn' else None,float(idx[4]),float(mark[4])])
    return feed,minute,stop


def score(record,price,stop):
    t,s = record['t'],record['side']
    if not s:
        return
    for field,w,holds in [('d',1,(30,45,60)),('fresh',6,(30,45,60)),('later',31,(30,))]:
        start = t+w*M
        if start>=stop:
            continue
        entry = price[start][0]
        record[field+'_entry'] = entry
        for h in holds:
            if start+h*M<=stop:
                close = price[start+(h-1)*M][3]
                record[field+str(h)] = int((close-entry)*s>0)
                record[field+str(h)+'_close'] = close


def read(file):
    with file.open() as fp:
        return list(csv.DictReader(fp))


def check_archive(rows):
    old = read(OLD/'results/confirmation.csv')
    expected = {(r['venue'],int(r['t'])):r for r in old}
    found = {(r['venue'],r['t']):r for r in rows if r['side'] and r['t']<=BASE}
    assert expected.keys()==found.keys()
    for key,r in expected.items():
        v = found[key]
        assert int(r['signal'])==v['side']
        if r['at']:
            assert int(float(r['at']))==v['at']
            assert (r['pass']=='True')==v['passed'] and abs(float(r['dir'])-v['dir'])<1e-9
    for r in read(OLD/'results/day.csv'):
        if r['version'] not in ('V15','V17.1') or int(r['delay'])!=1:
            continue
        t = int(datetime.strptime(r['source'],'%Y-%m-%d %H:%M').replace(tzinfo=ZONE).timestamp()*1000)
        v = found[r['venue'],t]
        name = 'd' if r['version']=='V15' else 'fresh'
        assert name=='d' or v['passed']
        for h in ('30','45','60'):
            if r['dir'+h]:
                assert int(float(r['dir'+h])>0)==v[name+h]


def unchanged(old,new):
    indexed = {(r['venue'],r['t']):r for r in new}
    assert len(indexed)==len(new)
    for r in old:
        v = indexed[r['venue'],r['t']]
        for name,value in r.items():
            if value!='':
                assert v[name]==value, (r['venue'],r['t'],name)


def run(checkout,snapshots,dest,archive=HERE):
    assert __debug__
    periods = sorted(p.parent for p in snapshots.glob('*/sources.csv'))
    assert periods
    dest.mkdir(parents=True)
    prior = []
    for n,path in enumerate(periods):
        feed,minute,stop = data([OLD/'inputs',*periods[:n+1]])
        assert datetime.fromtimestamp(stop/1000,timezone.utc).strftime('%Y%m%dT%H%MZ')==path.name
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/'bars.json'
            src.write_text(json.dumps(feed,allow_nan=False))
            rows = json.loads(subprocess.check_output(['node',HERE/'clock.cjs',checkout,src]))
        for r in rows:
            r['beijing'] = datetime.fromtimestamp(r['t']/1000,ZONE).strftime('%Y-%m-%d %H:%M')
            r['period'] = 'history' if r['t']<OBSERVE else 'study' if r['t']<END else 'tail'
            score(r,minute[r['venue']],stop)
        check_archive(rows)
        # Reconcile every independently archived mark as the five-minute timeline advances.
        for r in (item for part in sorted((archive/'due').glob('*.csv')) for item in read(part)):
            if int(r['due_ms'])<=stop:
                v, = [a for a in rows if a['t']==int(r['original_ms']) and a['venue']==r['venue']]
                field = r['clock']+r['minutes']
                assert v['side']==int(r['side']) and v[r['clock']+'_entry']==float(r['entry'])
                assert v[field]==int(r['right']) and v[field+'_close']==float(r['close'])
        fields = ['venue','t','beijing','period','side','price','i','limit','at','passed','valid',
                  'risk','danger','dir','reference']
        for field,holds in [('d',(30,45,60)),('fresh',(30,45,60)),('later',(30,))]:
            fields.append(field+'_entry')
            for h in holds:
                fields.extend([field+str(h),field+str(h)+'_close'])
        fname = dest/(path.name+'.csv')
        with fname.open('x') as fp:
            writer = csv.DictWriter(fp,fieldnames=fields,lineterminator='\n')
            writer.writeheader()
            writer.writerows(sorted(rows,key=lambda v:(v['t'],v['venue'])))
        new = read(fname)
        unchanged(prior,new)
        reference = archive/'journal'/fname.name
        if reference.exists():
            assert reference.read_bytes()==fname.read_bytes()
        prior = new
        print(path.name,len(rows),'frames',sum(r['side']!=0 for r in rows),'directions')


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
