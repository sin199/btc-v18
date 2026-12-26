"""No network, no third-party dependencies. Reprice the three central claims from frozen files."""
from collections import Counter
import csv
from gzip import open as gzopen
from hashlib import sha256
from pathlib import Path

ROOT=Path(__file__).resolve().parent
TEST=1701388800000


def records(name):
    p=ROOT/name
    op=gzopen if name.endswith('.gz') else open
    with op(p,'rt',encoding='utf-8',newline='') as f:
        yield from csv.DictReader(f)


def checks():
    verified=set()
    for f in ROOT.glob('*.sha256'):
        for line in f.read_text().splitlines():
            expect,name=line.split(maxsplit=1)
            item=(ROOT/name).resolve()
            assert item.is_relative_to(ROOT)
            assert sha256(item.read_bytes()).hexdigest()==expect,name
            verified.add(name)
    assert {'calls.csv.gz','cross-calls.csv.gz','confirms.csv.gz',
            'observed/outcomes.csv.gz','confirm-results/ledger.csv.gz'}<=verified
    print('本地摘要通过',len(verified),'个文件')


def replay():
    q={int(x['t']):x for x in records('observed/outcomes.csv.gz') if x['delay']=='2'}
    data={}
    for title,file,key,sname in [('触线前选方向','calls.csv.gz','M','M_side'),
                                 ('预报顺势穿线','cross-calls.csv.gz','C','a')]:
        pred={int(r['t']):int(r[sname]) for r in records(file) if r[key]=='1'}
        assert min(pred)>=TEST
        data[title]={}
        for t,side in pred.items():
            z=q[t]
            u,v=int(z['entry']),int(z['end'])
            data[title][t]=(side,bool(u and v and (v-u)*side>0))
    earlier=data['预报顺势穿线']
    ready={int(r['t']):r for r in records('confirms.csv.gz') if r['C']=='1'}
    assert set(ready)=={t for t in earlier if int(q[t]['level_minute'])>=5 and q[t]['touched_before']=='0'}
    checked={}
    flips=Counter()
    remain=correct=0
    for r in records('confirm-results/ledger.csv.gz'):
        if r['delay']!='2' or r['C']!='1':
            continue
        t=int(r['t'])
        u=int(r['u'])
        assert t not in checked and u==int(ready[t]['u'])==t+60000*(3+int(q[t]['level_minute']))
        side,old=earlier[t]
        x,y=int(r['entry']),int(r['end'])
        hit=bool(x and y and side*(y-x)>0)
        assert side==int(r['side']) and old==(r['old_hit']=='True') and hit==(r['right']=='True')
        checked[t]=(side,hit)
        flips[old,hit]+=1
        if u+120000<t+32*60000 and x and int(q[t]['end']):
            remain+=1
            correct+=side*(int(q[t]['end'])-x)>0
    assert set(checked)==set(ready)
    data['确认后再判断']=checked
    for name,obs in data.items():
        n=len(obs)
        good=sum(hit for _,hit in obs.values())
        sides=[]
        for s in [1,-1]:
            y=[hit for side,hit in obs.values() if side==s]
            sides.append(f'{sum(y)}/{len(y)}')
        print(name,f'{good}/{n} = {good/n:.2%}   月均 {n/36:.2f}   多 {sides[0]}   空 {sides[1]}')
    old=sum(earlier[t][1] for t in ready)
    print(f'事后沿用原价格 {old}/{len(ready)}   对转错 {flips[True,False]}   错转对 {flips[False,True]}')
    print(f'保持原终点且有剩余时间 {correct}/{remain}')
    assert (old,len(ready),flips[True,False],flips[False,True],correct,remain)==(229,279,103,12,121,244)


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('需要开启 Python 断言')
    checks()
    replay()
