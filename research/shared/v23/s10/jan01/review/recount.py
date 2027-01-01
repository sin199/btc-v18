"""Blind paired recheck. Only anonymized votes and one-minute close archives."""
import argparse
import csv
from decimal import Decimal as D, getcontext
import gzip
from pathlib import Path

getcontext().prec = 36
M = 60000
T = list(range(1798792800000, 1798807800000 + 1, 5*M))


def net(p, q, sign, fee, slip):
    buy, sell = (p, q) if sign==1 else (q, p)
    paid = buy * (1 + D(slip)/10000) * (1 + D(fee)/10000)
    received = sell * (1 - D(slip)/10000) * (1 - D(fee)/10000)
    return 10000*(received-paid)/p


def score(v,h,d,k,table,px):
    old = {t for t in T if table[t]['c']}
    new = {t for t in T if table[t][k]}
    shared = sorted(old & new)
    r = dict(venue=v,h=h,delay=d,model=k,slots=len(T),base=len(old),issued=len(new),
             paired=len(shared),dropped=len(old-new),extra=len(new-old),
             flat=0,base_hits=0,hits=0,fixed=0,broken=0)
    sums = {f'{x}{cost}':D('0') for x in ('base','net') for cost in (14,30)}
    for t in shared:
        a,b = t+d*M,t+(d+h)*M
        assert a//(480*M)==b//(480*M)
        p,q = px[a],px[b]
        x,y = table[t]['c'],table[t][k]
        hit0,hit1 = x*(q-p)>0,y*(q-p)>0
        r['flat'] += p==q
        r['base_hits'] += hit0
        r['hits'] += hit1
        r['fixed'] += hit1 and not hit0
        r['broken'] += hit0 and not hit1
        for fee,slip in ((5,2),(10,5)):
            cost = 2*(fee+slip)
            sums[f'base{cost}'] += net(p,q,x,fee,slip)
            sums[f'net{cost}'] += net(p,q,y,fee,slip)
    assert r['hits']-r['base_hits']==r['fixed']-r['broken']
    r.update({name:format(z/len(shared),'.10f') if shared else '' for name,z in sums.items()})
    return r


def run(args):
    with args.blind.open(newline='') as f:
        rows = list(csv.DictReader(f))
    assert len(rows)==6*len(T)
    out = []
    for v in ('bn','okx'):
        with gzip.open(args.inputs/(v+'-1m.csv.gz'),'rt',newline='') as f:
            px = {}
            for row in csv.DictReader(f):
                t,p = int(row['t']), D(row['close'])
                assert t%M==0 and t not in px and p.is_finite() and p>0 and D(row['volume'])>0
                px[t]=p
        assert list(px)==list(range(min(px),max(px)+M,M))
        for h in (30,45,60):
            table = {int(r['t']):{k:int(r[k]) for k in 'abcd'} for r in rows
                     if r['venue']==v and int(r['h'])==h}
            assert sorted(table)==T and all(s in (-1,0,1) for votes in table.values() for s in votes.values())
            for d in (2,5):
                for k in 'abcd':
                    out.append(score(v,h,d,k,table,px))
    with args.out.open('w',newline='') as f:
        w = csv.DictWriter(f,fieldnames=list(out[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(out)


if __name__=='__main__':
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('blind',type=Path)
    a.add_argument('--inputs',type=Path,default=Path(__file__).resolve().parents[1]/'inputs')
    a.add_argument('--out',type=Path,default=Path('recount.csv'))
    run(a.parse_args())
