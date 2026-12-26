"""Freeze decisions from signed, publicly released D4 issues only. No outcome access."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
D4=ROOT.parent/'d4'
STAGE=D4/'stage/supplement'
TIP='27b78ff0cdd96c8bc84a92fe9af68a216c65b207'
START=1798201800000
CUTOFF=1798245122513
H=(30,45,60)
SYMBOL='BTC-USDT-SWAP'


def verify(*manifests):
    for f in manifests:
        subprocess.run(['sha256sum','--quiet','-c',f],cwd=ROOT,check=True)


def save(path, rows):
    with path.open('x',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def read(path):
    with path.open() as f:
        return list(csv.DictReader(f))


def git(*args):
    return subprocess.check_output(['git',*args],cwd=ROOT)


def select(seq):
    last=None
    free=0
    for bar,t,sides in seq:
        assert all(s in (-1,1) for s in sides)
        same=sides[0] if len(set(sides))==1 else 0
        fresh=bool(same and last and bar==last[0]+300000 and same!=last[1])
        spaced=bool(fresh and t>=free)
        if spaced:
            free=t+3615000
        yield int(same!=0),int(fresh),int(spaced)
        last=(bar,same)


def main(target):
    verify('INPUTS.sha256')
    subprocess.run(['sha256sum','--quiet','-c','SHA256SUMS'],cwd=STAGE,check=True)
    w=json.loads((D4/'weights.json').read_bytes())
    assert w['through']<w['cutoff']==1797379200000<START and w['threshold_n']==8640
    assert all(h['end']<w['through'] for h in w['heads'])
    q=read(STAGE/'publication.csv')
    assert len(q)==145 and q[-1]['commit']==TIP
    rows=[]
    for slot,r in enumerate(q,1):
        bar=int(r['bar'])
        assert bar==START+(slot-1)*300000
        if r['status']=='missed':
            continue
        assert r['status']=='issued' and all(r['before_'+k]=='1' for k in ('git','readback','http'))
        p='research/shared/v23/d4/window/issues/okx-'+str(bar)+'.json'
        raw=git('show',r['commit']+':'+p)
        assert sha256(raw).hexdigest()==r['sha256'] and raw==git('show',TIP+':'+p)
        x=json.loads(raw)
        t=x['issued']
        assert x['symbol']==SYMBOL and x['bar']==bar<=t<bar+90000 and t==int(r['issued'])<=CUTOFF
        assert x['quote']['t']<=t<=x['quote']['t']+5000 and max(x['source']['received'].values())<=t
        assert [b[0] for b in x['bars']]==list(range(bar-288*300000,bar+1,300000))
        assert int(x['taker'][-1][0])==bar-600000
        change=x['bars'][-1][4]-x['bars'][-13][4]
        base=dict(slot=slot,bar=bar,issued=t,sha256=r['sha256'],quote=x['price'],
                  trend=int(change>0)-int(change<0))
        for j,h in enumerate(H):
            z=x['d4']
            u=z['continuation_logits'][j]
            assert u==(z['linear'][j]+z['tree'][j])/2
            assert z['strong'][j]==(abs(u)>=w['heads'][j]['threshold'])
            assert z['directions'][j]==z['reference']*(1 if u>0 else -1)
            for v in ('d1','d2','d3','d4'):
                base[v+'_'+str(h)]=x[v]['directions'][j]
            base['strong_'+str(h)]=int(z['strong'][j])
        rows.append(base)
    assert len(rows)==142
    seq=[(r['bar'],r['issued'],[r['d4_'+str(h)] for h in H]) for r in rows]
    for r,(all3,first,spaced) in zip(rows,select(seq),strict=True):
        r.update(aligned=all3,first=first,spaced=spaced)
    save(target,rows)
    print('Issued',len(rows),'aligned, first, spaced',*[sum(r[k] for r in rows) for k in ('aligned','first','spaced')])


if __name__=='__main__':
    main(Path(sys.argv[1]))
