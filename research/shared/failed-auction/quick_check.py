"""No external dependencies or downloads. Check public digests and re-count core results."""
from collections import Counter
import csv
from decimal import Decimal
from gzip import open as gzip_open
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LAGS = (15, 45, 75, 89)
RECENT = 1764547200000  # 2025-12-01 00:00:00 UTC


def rows(name):
    path = ROOT / name
    loader = gzip_open if name.endswith('.gz') else open
    with loader(path, 'rt', encoding='utf-8', newline='') as f:
        yield from csv.DictReader(f)


def check_digests():
    seen = {}
    for manifest in sorted(ROOT.glob('*.sha256')):
        for row in manifest.read_text().splitlines():
            digest, name = row.split(maxsplit=1)
            path = (ROOT / name).resolve()
            assert path.is_relative_to(ROOT) and path.is_file(), name
            if name not in seen:
                seen[name] = sha256(path.read_bytes()).hexdigest()
            assert seen[name] == digest, name
    assert 'locked/decisions.csv.gz' in seen
    return len(seen)


def minute_check():
    minute = {r['t']:r for r in rows('valuation/prices.csv.gz') if r['delay']=='1'}
    verify = Counter()
    side = {}
    for row in rows('locked/decisions.csv.gz'):
        for label in ['FA01','P','F','S']:
            if row[label]!='1':
                continue
            key = row['t']
            s = int(row[label+'_side'])
            p = minute[key]
            x,y = p['entry'],p['exit30']
            good = bool(x and y and s*(Decimal(y)-Decimal(x))>0)
            for z in [s,0]:
                verify[label,z,'n'] += 1
                verify[label,z,'right'] += good
            if label=='S':
                assert s==int(row['F_side'])
                side[key] = s
    for r in rows('stats/summary.csv'):
        if r['span']=='all' and r['h']=='30' and r['delay']=='1' and r['rule'] in ('FA01','P','F','S'):
            for field in ['n','right']:
                assert verify[r['rule'],int(r['side']),field]==int(r[field])
    assert len(side)==1155
    return side


def check_quotes():
    book = {}
    for r in rows('clock_prices/neighbors.csv.gz'):
        due = int(r['due'])
        assert due not in book
        if r['reason']=='ok':
            stamp = int(r['ms'])
            assert int(r['prev_ms']) < due <= stamp <= due+5000
            assert int(r['prev_id'])+1 == int(r['trade_id'])
            assert stamp//60000 == due//60000 == int(r['prev_ms'])//60000
            book[due] = int(r['cents'])
        else:
            book[due] = None
    assert len(book)==9240
    return book


def study(choices):
    book = check_quotes()
    counts = Counter()
    robust = Counter()
    decisions = list(rows('received.csv'))
    assert len(decisions)==len(choices)
    previous = 0
    for r in decisions:
        t = int(r['t'])
        assert t-previous >= 3600000
        previous = t
        s = choices[r['t']]
        assert s == int(r['side'])
        base = int(r['reference'])
        first = int(r['observed'])
        keep = first>0 and s*(first-base)*10000 < base*5
        assert keep==bool(int(r['keep'])) and int(r['decided'])==t+60000
        periods = ['full','prior' if t<RECENT else 'published_year']
        correct = 0
        ample = 0
        for clock in LAGS:
            x = book[t+clock*1000]
            y = book[t+clock*1000+1800000]
            valid = x is not None and y is not None
            hit = valid and s*(y-x)>0
            correct += hit
            ample += valid and 10000*s*(y-x)>=5*x
            groups = ['all']
            if clock==89:
                groups.append('kept' if keep else 'skipped')
            for period in periods:
                for group in groups:
                    for direction in (0,s):
                        k=(period,direction,group,clock)
                        counts[k,'n']+=1
                        counts[k,'right']+=hit
                        counts[k,'unknown']+=not valid
        for period in periods:
            for direction in (0,s):
                robust[period,direction,'all_right']+=correct==4
                robust[period,direction,'all_five']+=ample==4
    checked=set()
    for r in rows('clock_result/summary.csv'):
        k=(r['span'],int(r['side']),r['group'],int(r['clock']))
        assert k not in checked
        checked.add(k)
        for value in ('n','right','unknown'):
            assert counts[k,value]==int(r[value]),(k,value)
        assert abs(float(r['accuracy'])-counts[k,'right']/counts[k,'n'])<1e-12
    assert len(checked)==54
    for r in rows('clock_result/robust.csv'):
        for f in ('all_right','all_five'):
            assert robust[r['span'],int(r['side']),f]==int(r[f])
    for group in ('all','kept'):
        for direction in (0,1,-1):
            k=('full',direction,group,89)
            n=counts[k,'n']
            right=counts[k,'right']
            name={'all':'原始','kept':'保留'}[group]+{0:'合计',1:'看多',-1:'看空'}[direction]
            print(f"{name}   {right}/{n}   {right/n:.2%}   月均 {n/36:.2f}   缺测 {counts[k,'unknown']}")
    print(f"四时点均准确   {robust['full',0,'all_right']}/1155")


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Run Python without -O')
    print(f'已核对 {check_digests()} 个文件的本地摘要')
    study(minute_check())
    print('账内判向与汇总一致。快速核对不访问市场归档。')
