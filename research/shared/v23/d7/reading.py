"""One verified research dataset for the static, read-only Chinese materials."""
import csv
from datetime import datetime, timezone, timedelta
from io import StringIO

import score
from evidence_rows import require

BJ=timezone(timedelta(hours=8))
METHODS=('g2','g3','d1','d7')
TERMS=('30','45','60')
CLOCKS={'display':'签发报价','first':'签发后首笔','delay2':'晚 2 分钟','delay5':'晚 5 分钟'}
VERDICTS={'verified':'已核','pending':'待核','missing':'缺测'}
SIDE={1:'涨',-1:'跌',0:'观望',None:'缺输入'}
ACTUAL={1:'涨',-1:'跌',0:'持平',None:'—'}
REASON={'agree':'给出方向','quote':'报价逆向','trend':'走势冲突','split':'模型分歧',
        'clocks':'两起点分歧','weak':'强度不足','unavailable':'输入缺失'}
ISSUE_STATUS={'missed':'漏发','not due':'尚未到时','no receipt':'无收据','late receipt':'收据逾期',
              'valid':'合格','no auxiliary':'缺附加行情'}
GATES=[
    ('atLeast70','准确率 ≥ 70%'),
    ('atLeast50','已核 ≥ 50 次'),
    ('twoSided','多空各核验 ≥ 10 次'),
    ('common30','与 G2 共同表态 ≥ 30 次'),
    ('beatsG2','共同表态判对次数多于 G2'),
    ('beatsBaselines','优于所有同批基准'),
    ('collected','漏发及候选缺源 ≤ 5%'),
    ('verified95','给方向后核验率 ≥ 95%'),
]
BUCKETS={'rising':'上小时 ≥ 20 bp','falling':'上小时 ≤ −20 bp','middle':'上小时在两者之间'}
VIEW={'all':'全部','separate':'按期限错开'}


def beijing(ms):
    if ms is None:
        return None
    t=int(ms)
    return datetime.fromtimestamp(t//1000,BJ).replace(microsecond=(t%1000)*1000,tzinfo=None)


def percentage(v):
    return '—' if v is None else f'{v:.2%}'


def fraction(n,den):
    return f'{n}/{den}' if den else '—'


def gate_values(report,clock):
    item=report['comparisons']['30'][clock]['all']['g3']
    meta=report['summary']
    pair=item['paired']['g2']
    return [percentage(item['accuracy']),str(item['checked']),
            f"{item['sides']['long']['n']} 涨 / {item['sides']['short']['n']} 跌",
            str(pair['n']),f"{pair['correct']} 对 {pair['comparator']}",
            f"{item['correct']} 对最高 {max(item['same'].values())}",
            fraction(meta['missingIssues']+meta['missingInputs'],meta['planned']),
            percentage(item['verification'])]


def label(side,actual,status):
    if side is None:
        return '缺输入'
    if not side:
        return '观望'
    if status!='verified':
        return VERDICTS[status]
    return '正确' if side==actual else '持平计错' if actual==0 else '错误'


def index_of(exports):
    return list(csv.DictReader(StringIO(exports['issues.tsv'].decode('utf8')),delimiter='\t'))


def signals(verified):
    """Compact, canonical record for each scheduled slot, with no invented fallback values."""
    subset={str(h):score.eligible(verified['obs'],h) for h in score.HORIZONS}
    slots=[]
    lookup={}
    for index in index_of(verified['exports']):
        bar=int(index['bar'])
        r=dict(bar=bar, slot=int(index['slot']),status=index['status'])
        slots.append(r)
        if bar not in verified['obs']:
            require(r['status'] not in ('valid','no auxiliary'),'absent valid issue')
            continue
        o=verified['obs'][bar]
        x=o.issue
        q=x['quote']
        r.update(issued=x['issued'],saved=int(index['saved_exchange']),hash=o.digest,
                 quote=[q['trade_id'],q['t'],q['price'],q['receivedAt']],
                 hour=x['context']['hour'],asOf=x['asOf'],attempt=x['attempt'],
                 spaced=[bar in subset[h] for h in TERMS],points={},
                 calls=[{k:c[k] for k in (*METHODS,'g2Reason','g3Reason','trend')} for c in x['calls']])
        lookup[bar]=r
    for t in csv.DictReader(StringIO(verified['exports']['trades.csv'].decode('utf8'))):
        r=lookup[int(t['bar'])]
        k=t['offset']
        require(k not in r['points'],'duplicate pair')
        if t['status']=='verified':
            r['points'][k]=[int(t['trade_id']),int(t['trade_ms']),float(t['price']),int(t['checked_ms']),
                            int(t['previous_id']),int(t['previous_ms']),float(t['previous_price'])]
        else:
            r['points'][k]=t['status']
    require(len(slots)==265 and all(len(r['points'])==18 for r in lookup.values()),'incomplete scope')
    return slots


def point(slot,offset):
    return slot['points'][str(offset)]


def clocks(slot,h,clock):
    k=score.CLOCKS[clock]
    p=slot['quote'] if clock=='display' else point(slot,k)
    q=point(slot,k+int(h))
    if isinstance(p,list) and isinstance(q,list):
        truth=int(q[2]>p[2])-int(q[2]<p[2])
        return p,q,truth,'verified'
    status=q if isinstance(q,str) else p
    return p if isinstance(p,list) else None,q if isinstance(q,list) else None,None,status


def gate_summary(report):
    value=report['outcome']['passed']
    return ('内部核对中，尚未判定' if value is None else
            '达到本轮复验条件，仍需新窗口确认' if value else '未通过预设条件，保留 G2 观察版')
