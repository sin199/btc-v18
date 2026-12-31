"""Independent arithmetic and raw-trade audit. No imports from the sampler, models or score.py."""
from collections import Counter, defaultdict
from decimal import Decimal as D, getcontext
from pathlib import Path
import argparse
import csv
import hashlib
import json
import math

getcontext().prec = 36
FIRST = 1798707600000
LAST = 1798786800000
STEP = 300000
HORIZONS = [30,45,60]
SLOT = 28800000
SYMBOL = 'BTC-USDT-SWAP'
VENUE = 'okx'
RELEASE = '7219611ba48dd5cf91d00081ed160eb95a519d47'
ROOT = 'https://www.okx.com/api/v5/'
HISTORY = ROOT+'market/history-trades?instId=BTC-USDT-SWAP&type='
LOCK = '07bc45670463e838fb4261a1abb51a82830ded23d84f1455dba0f79e6a0ea760'
OFFSETS = sorted(set(range(0,66,5))|{2,32,47,62})


def ensure(b,key):
    if not b:
        raise ValueError(key)


def raw(path):
    return json.loads(path.read_bytes())


def digest(b):
    return hashlib.sha256(b).hexdigest()


def response(page,url):
    ensure(page['url']==url and page['status']==200,'unexpected response')
    ensure(digest(page['body'].encode())==page['sha256'],'changed bytes')
    data=json.loads(page['body'])
    ensure(data['code']=='0' and isinstance(data['data'],list),'exchange status')
    return data['data']


def tick(obj):
    ensure(obj['instId']==SYMBOL and D(obj['sz'])>0 and D(obj['px'])>0,'wrong trade')
    return int(obj['tradeId']),int(obj['ts']),D(obj['px'])


def side(x):
    return int(x>0)-int(x<0)


def match(a,b,key):
    if a is None or b is None:
        ensure(a is b,key)
    else:
        ensure(math.isclose(float(a),float(b),rel_tol=1e-11,abs_tol=1e-8),key)


def check_pair(p,origin,offset,h):
    due=origin['issued']+offset*60000
    ensure(p['offset']==offset and p['due']==due and p['issued']==origin['issued'] and
           p['bar']==origin['bar'] and p['issueSha256']==h,'pair detached')
    pages=p['pages']
    ensure(len(pages)==3,'evidence count')
    clock=due+19000
    for page in pages:
        ensure(clock<=page['requested']<=page['received']<=1798791600000,'pair time')
        clock=page['received']
    prior,=response(pages[0],HISTORY+f'2&after={due}&limit=1')
    a=tick(prior)
    i=a[0]
    one=sorted(tick(t) for t in response(pages[1],HISTORY+f'1&after={i+2}&limit=2'))
    two=sorted(tick(t) for t in response(pages[2],HISTORY+f'1&before={i-1}&after={i+2}&limit=2'))
    ensure(one==two and len(one)==2 and one[0]==a,'different pages')
    b=one[-1]
    ensure(i+1==b[0] and a[1]<due<=b[1]<=due+15000 and b[0]>=origin['quote']['trade_id'],'trade boundary')
    for k,item in [('previous',a),('next',b)]:
        row=p[k]
        ensure((row['id'],row['t'],D(str(row['price'])))==item,'changed tick')
    return b


def check_issue(base,bar):
    rp=base/'receipts'/f'okx-{bar}.json'
    if not rp.exists():
        return None
    receipt=raw(rp)
    if not receipt['valid']:
        return None
    h=receipt['hash']
    contents=(base/'issues'/f'okx-{bar}.json').read_bytes()
    ensure(digest(contents)==h and receipt['file']==f'issues/okx-{bar}.json','receipt hash')
    issue=json.loads(contents)
    ts=issue['issued']
    ensure(issue['symbol']==SYMBOL and issue['venue']==VENUE and issue['baseCommit']==RELEASE and
           issue['bar']==bar==receipt['bar'] and receipt['lock']==issue['lock']==LOCK,'identity')
    ensure(ts==receipt['issued'] and bar<=ts<=receipt['savedExchange']<bar+90000 and
           bar<=issue['started']<=issue['ready']<=issue['deviceIssued']<=receipt['saved']<bar+90000,
           'deadline')
    q=issue['quote']
    ensure(bar<=q['t']<=q['receivedAt']<=ts<=q['t']+5000 and q['venue']==VENUE,'stale quote')
    pages=issue['source']
    first,=response(pages[0],ROOT+'public/time')
    second,=response(pages[2],ROOT+'public/time')
    ensure(bar<=int(first['ts'])<=int(second['ts'])==issue['asOf']<=ts,'clock boundaries')
    raw_bars=response(pages[1],ROOT+'market/candles?instId='+SYMBOL+f'&bar=5m&after={bar}&limit=289')
    rows=sorted(raw_bars,key=lambda r:int(r[0]))
    ensure(len(rows)==289 and all(r[8]=='1' and int(r[0])==bar-(289-i)*STEP for i,r in enumerate(rows)),
           'noncausal or broken series')
    close=[D(r[4]) for r in rows]
    move=lambda n: (close[-1]/close[-1-n]-1)*10000
    for name,n in [('last',1),('quarter',3),('hour',12)]:
        match(move(n),issue['context'][name],name)
    match(close[-1],issue['context']['close'],'last close')
    amplitude=sum((D(row[2])-D(row[3]))/D(row[4]) for row in rows[-12:])*10000/12
    threshold=min(D(45),max(D(15),amplitude.quantize(D('0.1'))))
    match(threshold,issue['context']['limitBp'],'inverse threshold')
    ensure(len(issue['calls'])==3,'wrong number of horizons')
    quotes={}
    marks={}
    seen=set()
    for page in pages:
        url=page['url']
        if '/trades?' in url:
            n=int(url.split('limit=')[-1])
            ensure(n in (1,5) and issue['ready']<=page['requested']<=page['received']<=issue['deviceIssued'],
                   'wrong quote chronology')
            expected=ROOT+f'market/trades?instId={SYMBOL}&limit={n}'
            data=response(page,expected)
            ensure(0<len(data)<=n,'wrong quote count')
            for r in data:
                ident,t,px=tick(r)
                ensure(quotes.setdefault(ident,(t,px))==(t,px),'quote changed')
        if issue['g3'] and ('/index-candles?' in url or '/mark-price-candles?' in url):
            index='/index-candles?' in url
            k='index' if index else 'mark'
            inst='BTC-USDT' if index else SYMBOL
            suffix='index-candles' if index else 'mark-price-candles'
            expected=ROOT+f'market/{suffix}?instId={inst}&bar=5m&after={bar}&limit=97'
            aux=response(page,expected)
            ensure(k not in seen and len(aux)==97 and all(r[-1]=='1' for r in aux) and
                   {int(r[0]) for r in aux}==set(range(bar-97*STEP,bar,STEP)) and
                   page['received']<=issue['ready'],'invalid auxiliary market')
            seen.add(k)
            if not index:
                for r in aux:
                    end=int(r[0])+STEP
                    if end%SLOT==0 and FIRST<=end<=LAST:
                        marks[end]=D(r[4])
    ensure((not issue['g3'] or len(seen)==2) and max(quotes)==q['trade_id'] and
           quotes[q['trade_id']]==(q['t'],D(str(q['price']))),'missing input or detached quote')
    votes={}
    for i,c in enumerate(issue['calls']):
        m=HORIZONS[i]
        ensure(c['minutes']==m and c['due']==ts+m*60000 and c['trend']==side(move(12)),'wrong forecast clock')
        d1=1 if sum(issue['d1']['scores'][i])>1 else -1
        short=side(issue['g2']['local']['scores'][i])
        d6=side(issue['g2']['d6']['scores'][i])
        def safe(d):
            hit=lambda x:d*x<=-threshold+D('1e-8')
            return not (hit(move(1)) or hit(move(3)) and hit(move(12)) or
                        hit((D(str(q['price']))/close[-1]-1)*10000))
        g2=short if short and short in (d1,d6) and safe(short) else 0
        d7=g3=None
        if issue['g3']:
            result=issue['g3']['d7']
            a,b=result['scores'][i]
            d7=side(a+b)
            g3=d7 if (a*b>0 and abs(a+b)>=2*result['cuts'][i] and safe(d7)) else 0
        ensure([d1,g2,d7,g3]==[c[k] for k in ['d1','g2','d7','g3']],'direction differs')
        votes[m]=(d1,g2,d7,g3,side(move(12)))
    points={}
    for off in OFFSETS:
        file=base/'pairs'/f'{bar}-{off:02d}.json'
        if file.exists():
            points[off]=check_pair(raw(file),issue,off,h)
    return dict(t=ts,bar=bar,hash=h,votes=votes,marks=marks,points=points,
                q=(q['trade_id'],q['t'],D(str(q['price']))))


def load(folder):
    accepted=[]
    last_id=0
    for t in range(FIRST,LAST+1,STEP):
        record=check_issue(folder,t)
        if record:
            ensure(record['q'][0]>last_id,'origin ID did not advance')
            last_id=record['q'][0]
            accepted.append(record)
    return accepted


def funding(folder,records):
    marks={}
    for item in records:
        for key,value in item['marks'].items():
            ensure(marks.setdefault(key,value)==value,'inconsistent mark')
    final=folder/'final-funding-mark.json'
    if final.exists():
        expected=1798790400000
        obj=raw(final)
        ensure(obj['event']==expected and obj['purpose']=='fees only' and
               expected+90000<=obj['requested']<=obj['received']<=1798791600000,'incorrect final mark clock')
        r,=response(obj,ROOT+'market/mark-price-candles?instId=BTC-USDT-SWAP&bar=5m&after=1798790400000&limit=1')
        ensure(r[-1]=='1' and int(r[0])==expected-STEP and D(r[3])<=D(r[4])<=D(r[2]),'incorrect final mark')
        marks[expected]=D(r[4])
    fp=folder/'funding.json'
    if not fp.exists():
        return {}
    p,=raw(fp)['pages']
    rates=response(p,ROOT+'public/funding-rate-history?instId=BTC-USDT-SWAP&limit=10')
    return {int(r['fundingTime']):marks[int(r['fundingTime'])]*D(r['realizedRate'])
            for r in rates if int(r['fundingTime']) in marks and r['instId']==SYMBOL}


def net(prices,t0,t1,px,settlements):
    start,finish=prices
    missing=0
    total=D(0)
    for t in range((t0//SLOT+1)*SLOT,t1+1,SLOT):
        if t not in settlements:
            missing+=1
        else:
            total+=settlements[t]
    v=(finish-start)/px*10000
    return v,None if missing else (finish-start-total)/px*10000


def tally(records,h,wait,settlements,asof):
    d={'display':0,'first':0,'delay2':2,'delay5':5}[wait]
    result=[]
    for item in records:
        start=item['q'] if wait=='display' else item['points'].get(d)
        end=item['points'].get(d+h)
        votes=item['votes'][h]
        raw_return=after=early=after_early=peak=trough=observed=None
        start_at=item['t']+d*60000
        nominal=start_at+h*60000
        state='pending' if nominal+19000>asof else 'missing'
        if start and end:
            observed=side(end[2]-start[2])
            raw_return,after=net([start[2],end[2]],max(start_at,start[1]),end[1],start[2],settlements)
            state='verified'
        if wait=='display':
            old=start[2]
            if 15 in item['points']:
                stop=item['points'][15]
                early,after_early=net([old,stop[2]],start_at,stop[1],old,settlements)
            if all(t in item['points'] for t in range(5,h+1,5)):
                marks=[old]+[item['points'][t][2] for t in range(5,h+1,5)]
                peak=(max(marks)-old)/old*10000
                trough=(min(marks)-old)/old*10000
        result.append(dict(vote=votes,actual=observed,raw=raw_return,after=after,
                           early=early,after_early=after_early,peak=peak,trough=trough,
                           state=state,bar=item['bar'],entry=start,exit=end,due=nominal))
    return result


def ratio(a,n):
    return a/n if n else None


def average(seq):
    return sum(seq)/len(seq) if seq else None


def verify_summary(rows,model,expected):
    k=['d1','g2','d7','g3'].index(model)
    c=Counter()
    measures=defaultdict(list)
    both=defaultdict(Counter)
    for r in rows:
        vote=r['vote'][k]
        truth=r['actual']
        if vote is None:
            c['absent']+=1
            continue
        c['available']+=1
        if not vote:
            c['watch']+=1
            if truth is not None:
                c['skippedD1Right' if truth==r['vote'][0] else 'skippedD1Wrong']+=1
            continue
        c['calls']+=1
        label='long' if vote==1 else 'short'
        c[label+'_calls']+=1
        if r['peak'] is not None:
            measures['peak'].append(r['peak'] if vote==1 else -r['trough'])
            measures['loss'].append(-r['trough'] if vote==1 else r['peak'])
        for key in ('raw','after','early','after_early'):
            if r[key] is not None:
                measures[key].append(vote*r[key])
        if truth is None:
            c[r['state']]+=1
            continue
        ok=truth==vote
        c['checked']+=1
        c['correct']+=ok
        c[label+'_checked']+=1
        c[label+'_correct']+=ok
        for p,ctl in [('up',1),('down',-1),('trend',r['vote'][4]),('fade',-r['vote'][4]),('d1',r['vote'][0])]:
            c[p]+=int(ctl!=0 and ctl==truth)
        for other,name in enumerate(['d1','g2','d7','g3']):
            if k==other:
                continue
            d=r['vote'][other]
            if d:
                right=d==truth
                both[name]['n']+=1
                both[name]['correct']+=ok
                both[name]['comparator']+=right
                both[name]['corrected']+=ok and not right
                both[name]['broken']+=right and not ok
                both[name]['delta']+=ok-right
                both[name]['disagree']+=vote!=d
            elif d==0:
                c['solo_'+name]+=1
                c['solo_right_'+name]+=ok
    for key in ['available','absent','calls','watch','checked','correct','pending','missing',
                'skippedD1Right','skippedD1Wrong']:
        ensure(expected[key]==c[key],model+': '+key)
    for key,a,b in [('accuracy',c['correct'],c['checked']),('verification',c['checked'],c['calls']),
                    ('coverage',c['calls'],c['available']),('low',c['correct'],c['checked']+c['missing']),
                    ('high',c['correct']+c['missing'],c['checked']+c['missing'])]:
        match(expected[key],ratio(a,b),key)
    for label in ['long','short']:
        actual=expected['sides'][label]
        ensure(actual['n']==c[label+'_checked'] and actual['correct']==c[label+'_correct'] and
               actual['calls']==c[label+'_calls'],'side')
        match(actual['accuracy'],ratio(actual['correct'],actual['n']),'side accuracy')
    for key in ['up','down','trend','fade','d1']:
        ensure(expected['same'][key]==c[key],'same denominator')
    for name in ['d1','g2','d7','g3']:
        if name==model:
            continue
        row=expected['paired'][name]
        for key in ['n','correct','comparator','corrected','broken','delta','disagree']:
            ensure(row[key]==both[name][key],'bad comparison')
        match(row['gain'],ratio(both[name]['delta'],both[name]['n']),'paired gain')
        if name in ['g2','g3']:
            ensure(expected['exclusive'][name]=={'n':c['solo_'+name],'correct':c['solo_right_'+name]},'exclusive')
    e=expected['economics']
    for key,r0,r1 in [('expiry','raw','after'),('fixed15','early','after_early')]:
        value=e[key]
        gross,charged=measures[r0],measures[r1]
        ensure(value['n']==len(gross) and value['priced']==len(charged),'net denominators')
        match(value['gross'],average(gross),'gross return')
        for friction in [14,30]:
            match(value['net'+str(friction)],average([x-friction for x in charged]),'net')
            ensure(value['profitable'+str(friction)]==sum(x>friction+D('1e-8') for x in charged),'profitable')
    peaks=measures['peak']
    ensure(e['path']['n']==len(peaks),'path count')
    match(e['path']['favourable'],average(peaks),'path best')
    match(e['path']['adverse'],average(measures['loss']),'path worst')
    for level in [14,30]:
        ensure(e['path']['reach'+str(level)]==sum(x>=level-D('1e-8') for x in peaks),'path touches')


def audit(folder,output):
    # Resolve inputs and raw endpoints before reading any aggregate.
    records=load(folder)
    fees=funding(folder,records)
    asof=raw(output/'report.json')['summary']['asOf']
    recomputed={}
    rawrows={}
    for minutes in HORIZONS:
        selected=set()
        for r in records:
            if not selected or r['t']-max(selected)>=minutes*60000+15000:
                selected.add(r['t'])
        chosen={r['bar'] for r in records if r['t'] in selected}
        for clock in ['display','first','delay2','delay5']:
            frame=tally(records,minutes,clock,fees,asof)
            recomputed[minutes,clock,'all']=frame
            recomputed[minutes,clock,'separate']=[r for r in frame if r['bar'] in chosen]
            for r in frame:
                rawrows[r['bar'],minutes,clock]=(r,r['bar'] in chosen)
    report=raw(output/'report.json')
    meta=report['summary']
    ensure(len(records)==meta['issues'] and meta['planned']==265 and
           meta['missingInputs']==sum(r['votes'][30][3] is None for r in records),'input count')
    ensure(meta['missingIssues']==meta['elapsed']-len(records),'lost slots')
    for (minutes,clock,subset),group in recomputed.items():
        summary=report['comparisons'][str(minutes)][clock][subset]
        for model in ['g3','g2','d7','d1']:
            try:
                verify_summary(group,model,summary[model])
            except ValueError as err:
                raise ValueError(f'{minutes}/{clock}/{subset}/{model}: {err}') from err
    with (output/'observations.csv').open(encoding='utf-8',newline='') as file:
        for row in csv.DictReader(file):
            bar=int(row['bar'])
            key=(bar,int(row['horizon']),row['clock'])
            v,separate=rawrows.pop(key)
            ensure(row['status']==v['state'] and int(row['due'])==v['due'] and
                   int(row['separate'])==int(separate),'CSV mismatched key or time')
            ensure([int(row[x]) if row[x] else None for x in ['d1','g2','d7','g3','trend','actual']]
                   ==list(v['vote'])+[v['actual']],'CSV vote mismatch')
            for name in ['entry','exit']:
                p=v[name]
                if p:
                    ensure((int(row[name+'_id']),int(row[name+'_ms']),D(row[name]))==p,'CSV pricing')
                else:
                    ensure(not any(row[name+k] for k in ['','_id','_ms']),'invented price')
    ensure(not rawrows,'CSV rows missing')
    if meta['final']:
        ok=[]
        for clock in ['delay2','delay5']:
            g=report['comparisons']['30'][clock]['all']['g3']
            common=g['paired']['g2']
            passed=(100*g['correct']>=70*g['checked'] and g['checked']>=50 and
                    g['sides']['long']['n']>=10 and g['sides']['short']['n']>=10 and
                    common['n']>=30 and common['correct']>common['comparator'] and
                    all(x<g['correct'] for x in g['same'].values()) and
                    meta['missingIssues']+meta['missingInputs']<=13 and
                    g['checked']*100>=g['calls']*95)
            ok.append(passed)
            ensure(passed==report['outcome'][clock]['passed'],'outcome threshold')
        ensure(report['outcome']['passed']==all(ok),'combined outcome')
    return dict(verified=len(records),distinct_pairs=sum(len(r['points']) for r in records),
                forecast_rows=12*len(records),summary_rows=4*len(recomputed),
                first=records[0]['hash'] if records else None, last=records[-1]['hash'] if records else None)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    print(json.dumps(audit(args.folder,args.output)))
