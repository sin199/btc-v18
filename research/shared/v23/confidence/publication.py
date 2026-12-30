"""Small append-only groups of C1 predictions on a dedicated research branch."""
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
import hashlib
import json
import os
import re
import subprocess
import time
from urllib.error import HTTPError,URLError
from urllib.parse import urlencode
from urllib.request import Request,urlopen
from capture import HERE,SLOTS,WINDOW,now,stamp,require,digest,read,save_once,validate

BRANCH='research/v23-c1-evidence-d2a22c0'
REF='refs/heads/'+BRANCH
PREFIX='research/shared/v23/confidence/'
ORIGIN='https://github.com/sin199/btc-v18.git'
FEED='https://api.github.com/repos/sin199/btc-v18/activity'
STORE=HERE/'stream'
LOCK=HERE/'OBSERVE.sha256'
BATCH=5


def frozen():
    """Check the recorded implementation including browser dependencies and both baselines."""
    for line in LOCK.read_text().splitlines():
        expected,path=line.split('  ',1)
        file=HERE/path
        require(file.resolve().is_relative_to(HERE.parent) and not file.is_symlink()
                and digest(file)==expected,'changed frozen input '+path)
    return digest(LOCK)


def gitbytes(*args):
    proc=subprocess.run(['git','-C',str(HERE),*args],timeout=25,
                        stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    if proc.returncode:
        msg=proc.stderr.decode(errors='replace')
        if any(k in msg.lower() for k in ('denied','forbidden','403','unauthorized',
                                         'authentication failed','not found','401')):
            raise PermissionError('GitHub access rejected')
        if any(k in msg.lower() for k in ('timed out','could not resolve','connection reset',
                                          'unable to access','bad gateway','http 5')):
            raise ConnectionError('temporary git transport failure')
        raise RuntimeError(msg[:500])
    return proc.stdout


def git(*args):
    return gitbytes(*args).decode().strip()


def guard(root,editable=False):
    require(git('rev-parse','--show-prefix')==PREFIX and
            git('rev-parse','--is-shallow-repository')=='false' and
            git('branch','--show-current')==BRANCH and
            not STORE.is_symlink() and
            git('remote','get-url','--all','origin')==ORIGIN and
            git('remote','get-url','--push','--all','origin')==ORIGIN and
            re.fullmatch('[0-9a-f]{40}',root) and
            gitbytes('show',root+':'+PREFIX+LOCK.name)==LOCK.read_bytes(),
            'unexpected V23 C1 checkout, origin or starting point')
    require(not git('diff','--name-only'),'tracked edits in evidence tree')
    staged=git('diff','--cached','--name-only').splitlines()
    require(not staged or (editable and all(p.startswith(PREFIX+'stream/') for p in staged)),
            'unrelated staged edits')
    return Path(git('rev-parse','--absolute-git-dir'))/'v23-c1.lock'


def remote():
    pieces=git('ls-remote','--exit-code','origin',REF).split()
    require(len(pieces)==2 and pieces[1]==REF and re.fullmatch('[0-9a-f]{40}',pieces[0]),
            'wrong remote response')
    return pieces[0]


def activity():
    url=FEED+'?'+urlencode(dict(ref=REF,activity_type='push',per_page=100))
    req=Request(url,headers={'User-Agent':'BTC-V23-Research/1.0','Accept':'application/vnd.github+json',
                             'Cache-Control':'no-cache'})
    with urlopen(req,timeout=12) as resp:
        require(resp.status==200 and resp.geturl()==url,'unexpected GitHub source')
        date=int(parsedate_to_datetime(resp.headers['Date']).timestamp())*1000
        rows=json.load(resp)
    result={}
    for r in rows:
        if r['ref']==REF and r['activity_type']=='push':
            pair=(r['before'],r['after'])
            require(pair not in result,'ambiguous GitHub proof')
            ts=int(datetime.fromisoformat(r['timestamp'].replace('Z','+00:00')).timestamp())*1000
            result[pair]=(ts,r['id'])
    return date,result


def issue_path(t):
    return STORE/'issues'/f'{t}.json.gz'


def load_issues():
    out={}
    if STORE.is_dir():
        lock=frozen()
        for path in sorted((STORE/'issues').glob('*.json.gz')):
            t=int(path.name.split('.')[0])
            require(t in SLOTS and path==issue_path(t) and t not in out,'unexpected issue name')
            out[t]=validate(read(path),t,lock)
            require(out[t]['issued']<=now(),'future issue file')
    return out


def entry(r):
    return any(r['decision'][k]['side'] for k in ('c1','q1','original'))


def groups(rows,clock):
    """Publish five at a time, or immediately on either plan, or at the last slot."""
    bunch=[]
    for t in SLOTS:
        if t not in rows and clock<t+WINDOW:
            return
        bunch.append(t)
        if (t in rows and entry(rows[t])) or len(bunch)==BATCH or t==SLOTS[-1]:
            yield bunch
            bunch=[]


def ack(i):
    return STORE/'acks'/f'{i:03}.json'


def manifest(i,slots,rows,prior,lock):
    files=[]
    fields=[]
    for t in slots:
        p=issue_path(t)
        if t not in rows:
            require(not p.exists() and t+WINDOW<=now(),'premature missing observation')
            fields.append(dict(t=t,missing=True))
            continue
        r=validate(read(p),t,lock)
        require(rows[t]==r,'issue does not match the saved bytes')
        d=r['decision']
        fields.append(dict(t=t,issued=r['issued'],trade_id=r['q']['trade_id'],price=r['q']['price'],
                           g2=d['guard']['shown'],d1=d['d1'],groups=d['c1']['groups'],
                           c1=d['c1']['side'],q1=d['q1']['side'],original=d['original']['side'],sha256=digest(p)))
        files.append(p)
    if i>1:
        files.append(ack(i-1))
    doc=dict(batch=i,prior=prior,slots=fields,lock=lock)
    return doc,[STORE/'batches'/f'{i:03}.json',*files]


def check_commit(commit,previous,files):
    require(git('show','-s','--format=%P',commit)==previous,'unrecognized parent or merge')
    paths={PREFIX+str(p.relative_to(HERE)):p for p in files}
    require(set(git('diff','--name-only','--diff-filter=A',previous,commit).splitlines())==
            set(git('diff','--name-only',previous,commit).splitlines())==set(paths),
            'expected append-only batch')
    for path,p in paths.items():
        require(gitbytes('show',commit+':'+path)==p.read_bytes(),'published bytes differ')
    return int(git('show','-s','--format=%ct',commit))*1000


def append(previous,files,subject):
    local=git('rev-parse','HEAD')
    server=remote()
    require(server in (previous,local),'divergent evidence branch')
    names=[str(p.relative_to(HERE)) for p in files]
    require(set(git('diff','--cached','--name-only').splitlines())<=
            {PREFIX+n for n in names},'unrelated paths in index')
    if local==previous:
        git('add','--',*names)
        git('commit','--quiet','--only','-m',subject,'--',*names)
        local=git('rev-parse','HEAD')
    git_ms=check_commit(local,previous,files)
    if server!=local:
        git('push','--quiet','origin',local+':'+REF)
    require(remote()==local,'remote readback failed')
    return local,git_ms


def publish(root,rows,i,slots):
    guard(root,True)
    lock=frozen()
    prior=dict(commit=root) if i==1 else read(ack(i-1))
    previous=prior['commit']
    doc,files=manifest(i,slots,rows,prior,lock)
    if not files[0].exists():
        save_once(files[0],doc)
    require(read(files[0])==doc,'changed publication manifest')
    local,git_ms=append(previous,files,f'C1 BTC public observations {i:02} through {stamp(slots[-1])}')
    proof=dict(batch=i,commit=local,git_ms=git_ms,confirmed_ms=now())
    for sec in (0,4,12):
        if sec:
            time.sleep(sec)
        try:
            http,events=activity()
        except HTTPError as e:
            if e.code<500:
                raise
            continue
        except (TimeoutError,URLError):
            continue
        if (previous,local) in events:
            ts,event=events[previous,local]
            proof.update(activity_ms=ts,activity_id=event,http_date_ms=http)
            break
    save_once(ack(i),proof)
    return proof
