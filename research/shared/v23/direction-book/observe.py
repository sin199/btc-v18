"""Sign prospective book-response projections for one finite declared UTC window."""
import argparse
import asyncio
from datetime import datetime
import gzip
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import time
from uuid import uuid4

from feed import AccessDenied, NoEvidence, SYMBOL, feature_inputs, insist, now_ms, take
from flow_signal import decide

HERE = Path(__file__).resolve().parent
STEP = 300000
HORIZONS = (30, 45, 60)
OFFSETS = (0, 2, 5, 10, 15, 20, 25, 30, 32, 35, 40, 45, 47, 50, 55, 60, 62, 65)
PREPARE_MS = 135000
ISSUE_MS = 90000


def digest(data):
    return sha256(data).hexdigest()


def bytes_of(obj):
    return (json.dumps(obj, ensure_ascii=False, separators=(',', ':'), allow_nan=False) + '\n').encode()


def read(path):
    return json.loads(path.read_bytes())


def once(path, value):
    data = value if isinstance(value, bytes) else bytes_of(value)
    temp=path.with_name(path.name+'.'+uuid4().hex+'.tmp')
    try:
        with temp.open('xb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp,path)
    finally:
        temp.unlink(missing_ok=True)
    return digest(data)


def times():
    plan = read(HERE/'sample.json')
    def ms(name):
        return int(datetime.fromisoformat(plan[name]).timestamp()*1_000)
    first,last,cutoff = map(ms, ('first','last','lookupCutoff'))
    insist(plan['symbol']==SYMBOL and plan['windowSeconds']==90 and first%STEP==last%STEP==0 and
            last+67*60_000 < cutoff and first<last,'unexpected protocol')
    return tuple(range(first, last+1, STEP)), cutoff


def early_shape(source):
    try:
        books,trades=feature_inputs(source)
        calls=decide(source['bar'], books, trades)
        calls['input']={
            'books': len(books),
            'trades': len(trades),
            'firstBook': books[0]['t'],
            'lastBook': books[-1]['t'],
            'firstTradeId': trades[0]['id'],
            'lastTradeId': trades[-1]['id'],
            'enhancedLiquidityPrints': sum(row.get('source')=='1'
               for _,_,msg in source['packets']['trades-all']
               for row in msg.get('data',[])
               if source['bar']-120_000<=int(row['ts'])<source['bar']),
        }
        return calls
    except (ValueError, TypeError, KeyError, IndexError, ArithmeticError) as exc:
        return {'bar':source['bar'],'direction':None,'reason':'incomplete_source',
                'error':str(exc)[:200],'controls':{'flow':None,'trend':None,'price_only':None}}


def collect_origin(bar):
    """Retry closed-data readiness during the one issue window."""
    faults=[]
    while now_ms() < bar + 65000:
        try:
            out=subprocess.run(['node', '--use-env-proxy', str(HERE/'baseline.mjs'), str(bar)],
                               capture_output=True, text=True, timeout=9)
        except subprocess.TimeoutExpired:
            faults.append('origin request timed out')
        else:
            if out.returncode == 3:
                raise AccessDenied(out.stderr.strip())
            if out.returncode == 0:
                return json.loads(out.stdout),faults
            why=out.stderr.strip()[:180]
            faults.append(why)
            if 'HTTP 429' in why:
                break
        time.sleep(1.2)
    return None,faults


def accept_origin(bar, start, signing, min_receive):
    received=start['clock']['deviceReceivedAt']
    issueAt=start['receivedAt']+(signing-received)
    insist(received>=min_receive and received<=signing and bar<=start['t']<=start['receivedAt']<=issueAt and
            bar<=signing<bar+ISSUE_MS and issueAt<bar+ISSUE_MS and issueAt-start['t']<=5000,
            'initial quote, recording and issue times do not align')
    return issueAt


async def one(target, bar, release):
    tag=str(bar)
    issue_path=target/'issues'/f'{tag}.json'
    missing_path=target/'missing'/f'{tag}.json'
    stream_path=target/'streams'/f'{tag}.json.gz'
    if issue_path.exists() or missing_path.exists():
        return
    if now_ms() > bar - 125_000:
        once(missing_path,{'bar':bar,'time':now_ms(),'reason':'did not start the agreed recording before cutoff'})
        print('missing',bar,'late or interrupted start',flush=True)
        return
    try:
        source=await take(bar)
    except AccessDenied:
        raise
    except NoEvidence as error:
        source={'bar':bar,'begin':now_ms(),'end':now_ms(),'packets':{},
                'failures':{'capture':str(error)}}
    candidate=early_shape(source)
    assert bar<=source['end']<bar+ISSUE_MS, 'unexpected capture completion time'
    source_sha=once(stream_path,gzip.compress(bytes_of(source),compresslevel=3,mtime=0))
    origin,faults=collect_origin(bar)
    if origin is None:
        once(missing_path,{'bar':bar,'time':now_ms(),'reason':'no eligible first quote and closed candles',
                           'streamSha256':source_sha,'requests':faults})
        print('missing',bar,'market origin failed',flush=True)
        return
    signing=now_ms()
    try:
        at=accept_origin(bar,origin['start'],signing,source['end'])
    except NoEvidence as error:
        once(missing_path,{'bar':bar,'time':now_ms(),'reason':str(error),
                           'streamSha256':source_sha,'requests':faults})
        print('missing',bar,str(error),flush=True)
        return
    obj={'scope':'research machine observation', 'release':release, 'symbol':SYMBOL, 'bar':bar,
         'deviceIssueMs': signing, 'issueAt':at, 'sourceEnd':source['end'],
         'streamSha256':source_sha, 'requests':faults, 'candidate':candidate, **origin}
    issue_sha=once(issue_path,obj)
    saved=now_ms()
    saved_exchange=at+(saved-signing)
    receipt={'bar':bar,'issueSha256':issue_sha,'deviceSavedMs':saved,
             'savedExchangeMs':saved_exchange,'valid': saved<bar+ISSUE_MS and saved_exchange<bar+ISSUE_MS}
    once(target/'receipts'/f'{tag}.json',receipt)
    print(json.dumps(dict(bar=bar,issueAt=at,eligible=receipt['valid'],candidateStatus=candidate['reason'],
                          sha256=issue_sha)),flush=True)


async def run(target, release):
    slots,_=times()
    os.umask(0o077)
    insist(len(slots)==24 and slots[0]-15*60_000 < now_ms() < slots[-1],
            'process outside the declared observation window')
    target.mkdir(parents=True,exist_ok=True)
    for name in ('issues','receipts','streams','missing','pairs','pair-errors'):
        (target/name).mkdir(exist_ok=True)
    runfile=target/'release.json'
    manifest={'release':release,'sampleSha256':digest((HERE/'sample.json').read_bytes())}
    if runfile.exists():
        insist(read(runfile)==manifest,'wrong frozen release')
    else:
        once(runfile,manifest)
    if (target/'stop.json').exists():
        raise AccessDenied('previous access restriction')
    run_lock=target/'capture.lock'
    with run_lock.open('x',encoding='ascii') as stream:
        stream.write(str(os.getpid())+'\n')
    try:
        for bar in slots:
            while now_ms()<bar-PREPARE_MS:
                await asyncio.sleep(min(8,(bar-PREPARE_MS-now_ms())/1000))
            await one(target,bar,release)
    except AccessDenied as error:
        once(target/'stop.json',{'time':now_ms(),'reason':str(error)})
        raise
    finally:
        run_lock.unlink()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target',type=Path)
    parser.add_argument('--release',required=True,help='exact Git commit supplying the runtime bundle')
    args=parser.parse_args()
    insist(len(args.release)==40 and all(c in '0123456789abcdef' for c in args.release),'release SHA')
    asyncio.run(run(args.target.resolve(),args.release))
