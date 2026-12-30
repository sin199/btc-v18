"""One finite C1 OKX observation window. Run only on the dedicated evidence branch."""
from argparse import ArgumentParser
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.error import HTTPError,URLError
from capture import (HERE,STEP,SLOTS,HORIZONS,WINDOW,LATEST,now,stamp,feeds,validate,
                     save_once,read,snapshot,market,require,compact)
from publication import (STORE,issue_path,load_issues,frozen,entry,guard,remote,
                         git,publish,ack,groups,append,manifest,check_commit)


def log(*args):
    print(stamp(),*args,flush=True)


def retryable(error):
    if isinstance(error,HTTPError):
        return 500<=error.code<600
    if isinstance(error,feeds.FeedError):
        return not any(k in str(error).lower() for k in
                       ('http 4','forbidden','restricted','denied','unauthorized'))
    return isinstance(error,(TimeoutError,ConnectionError,URLError,subprocess.TimeoutExpired))


def outcome_path(t,kind):
    return STORE/'results'/f'{t}-{kind}.json'


def pair(when,first_id):
    item=feeds.settlement('okx',when)
    if not item:
        return None
    require(item['trade_id']>first_id and item['trade_id']==item['previous_trade_id']+1
            and item['previous_t']<when<=item['t']<=min(item['received'],when+15000),
            'non-adjacent or misplaced settlement')
    return item


def needed(r):
    t=r['t']
    if entry(r):
        yield 'open',t+STEP
        yield 'path',t+12*STEP
    for h in HORIZONS:
        yield str(h),r['issued']+h*60000


def pending(rows):
    jobs=[]
    for t,r in rows.items():
        for kind,due in needed(r):
            if not outcome_path(t,kind).exists():
                jobs.append((due,t,kind))
    return sorted(jobs)


def obtain(row,key,due):
    t=row['t']
    record=dict(t=t,kind=key,due=due)
    if key!='path':
        p=pair(due,row['q']['trade_id'])
        if not p:
            return None
        record['trade']=p
    if key=='open' or key=='path':
        bars,pages=market(due,1 if key=='open' else 12)
        record.update(bars=bars,pages=pages)
    record['verified']=now()
    return record


def ready(slot):
    return slot+5000


def validate_published(root,rows):
    prior=dict(commit=root)
    count=0
    docs=list(sorted((STORE/'acks').glob('*.json')))
    bunches=list(groups(rows,now()))
    require(len(docs)<=len(bunches),'more commitments than issuable observations')
    lock=frozen()
    for i,p in enumerate(docs,1):
        require(p==ack(i),'nonsequential receipt')
        doc,files=manifest(i,bunches[i-1],rows,prior,lock)
        require(doc==read(files[0]),'altered manifest')
        item=read(p)
        require(item['batch']==i and
                check_commit(item['commit'],prior['commit'],files)==item['git_ms'],
                'altered publication chain')
        prior=item
        count=i
    tip=git('rev-parse','HEAD')
    if tip!=prior['commit']:
        require(git('show','-s','--format=%P',tip)==prior['commit'] and
                (STORE/'batches'/f'{count+1:03}.json').is_file(),
                'unrecognized evidence tip')
    require(remote() in (prior['commit'],tip),'wrong upstream tip')
    return count


def finish(root,rows,count):
    guard(root,True)
    previous=read(ack(count))['commit']
    files=[ack(count)]
    missing=[]
    for t,r in sorted(rows.items()):
        for kind,due in needed(r):
            path=outcome_path(t,kind)
            if path.is_file():
                files.append(path)
            else:
                missing.append([t,kind])
    require(not missing or now()>=LATEST,'premature closure')
    doc=dict(lock=frozen(),root=root,slots=len(SLOTS),issued=len(rows),batches=count,
             missing_issues=[t for t in SLOTS if t not in rows],missing_results=missing,
             first=SLOTS[0],last=SLOTS[-1],closed=now())
    final=STORE/'closed.json'
    if final.exists():
        doc['closed']=read(final)['closed']
        require(read(final)==doc,'changed closure')
    else:
        save_once(final,doc)
    files.append(final)
    # Only known, immutable proof and outcome files may be staged.
    local,_=append(previous,files,'Close C1 observation window and retain all settlements')
    log('closed',local,doc)


def watch(root):
    lock=frozen()
    with guard(root,True).open('a+') as f:
        try:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            log('already running')
            return
        if (STORE/'closed.json').is_file() and not git('status','--porcelain','--','stream'):
            require(git('rev-parse','HEAD')==remote(),'remote mismatch after closure')
            log('already closed')
            return
        STORE.mkdir(exist_ok=True)
        rows=load_issues()
        count=validate_published(root,rows)
        log('begin',root,lock,len(rows),'existing slots',count,'committed groups')
        retry={}
        missed=set()
        while True:
            tick=now()
            next_slot=next((t for t in SLOTS if t not in rows and tick<t+WINDOW),None)
            for t in SLOTS:
                if t not in rows and t not in missed and tick>=t+WINDOW:
                    log('missing slot',stamp(t))
                    missed.add(t)
            if next_slot and ready(next_slot)<=tick:
                require(frozen()==lock,'changed scoring code')
                try:
                    r=snapshot(next_slot,lock)
                except Exception as e:
                    if not retryable(e):
                        raise
                    log('input not ready',stamp(next_slot),str(e)[:180])
                    time.sleep(3)
                    continue
                save_once(issue_path(next_slot),r)
                rows[next_slot]=r
                log('issued',compact(r))
                continue
            # Finish slower operations well away from a new close.
            spare=ready(next_slot)-tick if next_slot is not None else 10**12
            groups_now=list(groups(rows,tick))
            if count<len(groups_now) and spare>135000 and retry.get('push',0)<=tick:
                try:
                    proof=publish(root,rows,count+1,groups_now[count])
                except Exception as e:
                    if not retryable(e):
                        raise
                    log('transport retry',str(e)[:140])
                    retry['push']=now()+20000
                    continue
                count+=1
                log('published',proof)
                continue
            todo=pending(rows)
            if next_slot is None and count==len(groups_now) and (not todo or tick>=LATEST):
                require(sum(map(len,groups_now))==len(SLOTS),'uncommitted final group')
                finish(root,rows,count)
                return
            if tick>=LATEST+60000:
                raise ValueError('fixed observation deadline passed without completing publication')
            todo_ready=[(due,t,k) for due,t,k in todo if tick>=due+12000 and
                        retry.get((t,k),0)<=tick and spare>26000]
            if todo_ready:
                due,t,kind=todo_ready[0]
                try:
                    result=obtain(rows[t],kind,due)
                except Exception as e:
                    if not retryable(e):
                        raise
                    log('settlement retry',stamp(t),kind,str(e)[:140])
                    result=None
                if result is not None:
                    save_once(outcome_path(t,kind),result)
                    log('settled',stamp(t),kind,result.get('trade',{}).get('trade_id'))
                else:
                    retry[t,kind]=now()+27000
                continue
            wakes=[tick+60000,LATEST]
            if next_slot is not None:
                wakes.append(ready(next_slot))
            if spare>26000:
                wakes.extend(max(due+12000,retry.get((t,k),0)) for due,t,k in todo)
            if retry.get('push',0)>tick:
                wakes.append(retry['push'])
            wait=min([s for s in wakes if s>tick])
            time.sleep(max(.15,(wait-now())/1000))


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('root')
    watch(parser.parse_args().root)
