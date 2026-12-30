"""Append immutable five-slot batches to the dedicated public D5 research branch only."""
from datetime import datetime
from email.utils import parsedate_to_datetime
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import urlencode
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import prospect as study
from prospect import HERE, KEYS, DATA, SLOTS, BATCH_SIZE, d1, ledger, require, observe
import certify

BRANCH = 'research/v23-d5-evidence-897ed0f'
REF = 'refs/heads/'+BRANCH
REPO = 'https://github.com/sin199/btc-v18.git'
ACTIVITY = 'https://api.github.com/repos/sin199/btc-v18/activity'
PREFIX = 'research/shared/v23/d5/stream/'


def git(*args):
    return subprocess.check_output(['git','-C',str(HERE),*args],timeout=25,text=True).strip()


def guard(folder):
    require(folder==DATA and not folder.is_symlink()
            and git('rev-parse','--show-prefix')+'stream/'==PREFIX
            and git('branch','--show-current')==BRANCH
            and git('rev-parse','--is-shallow-repository')=='false'
            and git('remote','get-url','--all','origin')==REPO
            and git('remote','get-url','--push','--all','origin')==REPO, 'not D5 evidence tree')
    require(not git('status','--porcelain','--untracked-files=no'),'unexpected tracked edits')


def lock_path(folder):
    guard(folder)
    return Path(git('rev-parse','--absolute-git-dir'))/'d5-observation.lock'


def remote():
    tokens = git('ls-remote','--exit-code','origin',REF).split()
    require(len(tokens)==2 and tokens[1]==REF,'unexpected branch response')
    return tokens[0]


def activity():
    query = urlencode(dict(ref=REF,activity_type='push',per_page=100))
    req = Request(ACTIVITY+'?'+query,headers={'Accept':'application/vnd.github+json',
                  'User-Agent':'BTC-V23-Research/1.0','Cache-Control':'no-cache'})
    with urlopen(req,timeout=12) as res:
        require(res.geturl()==req.full_url and res.status==200, 'unexpected GitHub response')
        http = int(parsedate_to_datetime(res.headers['Date']).timestamp())*1000
        events = json.load(res)
    result = {}
    for event in events:
        if event['ref']==REF and event['activity_type']=='push':
            stamp = int(datetime.fromisoformat(event['timestamp'].replace('Z','+00:00')).timestamp())*1000
            key = (event['before'],event['after'])
            require(key not in result, 'duplicate GitHub push')
            result[key] = (stamp,event['id'])
    return http,result


def resume(folder,root):
    guard(folder)
    require(re.fullmatch('[a-f0-9]{40}',root) and
            git('show',root+':research/shared/v23/d5/PROSPECT.sha256')==
            study.LOCK.read_text().strip(), 'wrong frozen base')
    folder.mkdir(exist_ok=True)
    acks = certify.load_receipts(folder/'acks') if (folder/'acks').is_dir() else []
    if acks:
        certify.verify(folder,acks,False,study=study,root=root,keys=KEYS)
    prior = acks[-1]['commit'] if acks else root
    local = git('rev-parse','HEAD')
    require(local==prior or (git('show','-s','--format=%P',local)==prior and
            (folder/'batches'/f'{len(acks)+1:03}.json').is_file()),'unrecognized local commit')
    require(remote() in (local,prior),'remote diverged')
    return len(acks)


def manifest(folder,rows,num,prior):
    group = SLOTS[(num-1)*BATCH_SIZE:num*BATCH_SIZE]
    require(len(group)==BATCH_SIZE,'unexpected group')
    claims, paths = [], []
    lock = study.frozen()
    for bar in group:
        path = study.source_path(folder,bar)
        if bar not in rows:
            require(not path.exists() and observe.now()>=bar+observe.WINDOW,'premature gap')
            claims.append(dict(bar=bar,missing=True))
            continue
        r = study.validate(json.loads(path.read_bytes()),lock,observe.now())
        require(r==rows[bar] and r['bar']==bar,'changed original')
        paths.append(path)
        claims.append(dict(bar=bar,issued=r['issued'],price=r['price'],sha256=d1.digest(path),
                           **{k:r[k]['directions'] for k in KEYS}))
    p = folder/'batches'/f'{num:03}.json'
    doc = dict(batch=num,previous=prior,lock=lock,forecasts=claims)
    if not p.exists():
        observe.create(p,doc)
    require(json.loads(p.read_bytes())==doc,'changed manifest')
    return [p,*paths]


def publish(folder,root,num,rows):
    guard(folder)
    prior = dict(commit=root) if num==1 else certify.read_json(folder/'acks'/f'{num-1:03}.json')
    previous = prior['commit']
    paths = manifest(folder,rows,num,prior)
    names = [str(p.relative_to(HERE)) for p in paths]
    local = git('rev-parse','HEAD')
    upstream = remote()
    require(upstream in (previous,local),'diverged evidence branch')
    if local==previous:
        git('add','--',*names)
        git('commit','--quiet','--only','-m',f'D5 OKX research batch {num:02}/48','--',*names)
        local = git('rev-parse','HEAD')
    receipt = dict(batch=num,commit=local,count=len(paths)-1,
                   git_ms=int(git('show','-s','--format=%ct',local))*1000,
                   confirmed_ms=observe.now())
    # Check the exact file set, bytes, parent and first commitment before each push.
    certify.compare_batch(folder,receipt,prior,PREFIX,study,KEYS)
    if upstream!=local:
        git('push','--quiet','origin',local+':'+REF)
    require(remote()==local,'could not confirm evidence tip')
    receipt['confirmed_ms'] = observe.now()
    for pause in (0,4,12):
        if pause:
            time.sleep(pause)
        try:
            http, events = activity()
        except HTTPError as exc:
            if exc.code not in (500,502,503,504):
                raise
            continue
        except (TimeoutError,URLError):
            continue
        event = events.get((previous,local))
        if event:
            receipt.update(http_date_ms=http,activity_ms=event[0],activity_id=event[1])
            break
    observe.create(folder/'acks'/f'{num:03}.json',receipt)
    return receipt
