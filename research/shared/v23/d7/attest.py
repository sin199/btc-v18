"""Append or verify a single blinded receipt range. Never issues or uploads predictions."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import io
import csv
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.request import urlopen,Request

from evidence_rows import SLOTS, issue_list, require


DIR=Path(__file__).resolve().parent
INITIAL='3c34d6d36dc513719b349ca30889a4a5c76c9aec'
BASE='sin199/btc-v18'
BRANCH='research/shared'
PATH='research/shared/v23/d7/'
COMMITMENTS='commitments.tsv'
HEADER=b'first_slot\tlast_slot\tvalid_receipts\tfirst_30m_target_ms\tindex_rows_sha256\n'


def digest(data):
    return sha256(data).hexdigest()


def parse(content):
    return list(csv.DictReader(io.StringIO(content.decode('utf8')),delimiter='\t'))


def issue_rows(data):
    rows=parse(data)
    require(len(rows)==len(SLOTS) and data.endswith(b'\n') and b'\r' not in data,'canonical index')
    for j,r in enumerate(rows):
        require(int(r['slot'])==j+1 and int(r['bar'])==SLOTS[j],'slot order')
    return rows


def encoded(index,begin,end):
    rows=issue_rows(index)[begin-1:end]
    require(5<=begin<=end<=len(SLOTS) and end-begin<6,'range')
    require(all(x['status']!='not due' for x in rows),'no future commitments')
    times=[int(x['issued'])+1800000 for x in rows if x['status'] in ('valid','no auxiliary')]
    block=b''.join(index.splitlines(keepends=True)[begin:end+1])
    first=min(times) if times else ''
    return f'{begin}\t{end}\t{len(times)}\t{first}\t{digest(block)}\n'.encode('ascii')


def verify_rows(index,old,seed,*,complete=False):
    rows=issue_rows(index)
    anchors=parse(seed)
    require(len(anchors)==4,'anchor count')
    for anchor,row in zip(anchors,rows):
        require(all(row[k]==v for k,v in anchor.items()),'first four commitments')
    require(old.startswith(HEADER),'unexpected header')
    lines=old.splitlines(keepends=True)[1:]
    before=4
    out=[(1,4,digest(seed))]
    for line in lines:
        first,end=(int(s) for s in line.split(b'\t')[:2])
        require(first==before+1 and line==encoded(index,first,end),'changed committed interval')
        prefix=HEADER+b''.join(lines[:len(out)])
        out.append((first,end,digest(prefix)))
        before=end
    require(not complete or before==len(SLOTS),'uncommitted slots')
    return out


def make_snapshot(root,dest,end):
    """Copy only existing primary bytes in the specified range. Settlement is out of scope."""
    for sub in ['issues','receipts','missing','attempts']:
        (dest/sub).mkdir(parents=True)
    for bar in SLOTS[:end]:
        name=f'okx-{bar}.json'
        for sub in ('issues','receipts','missing'):
            p=root/sub/name
            if p.exists():
                shutil.copyfile(p,dest/sub/name)
        for f in (root/'attempts').glob(f'{bar}-*.json'):
            shutil.copyfile(f,dest/'attempts'/f.name)


def append(root,end):
    import score
    require(5<=end<=265,'end slot')
    target=DIR/COMMITMENTS
    old=target.read_bytes() if target.exists() else HEADER
    seed=(DIR/'initial-digests.tsv').read_bytes()
    with tempfile.TemporaryDirectory() as td:
        snap=Path(td)
        make_snapshot(root,snap,end)
        verified=score.verify(snap)
        now=time.time_ns()//1000000
        index=issue_list(snap,now)
        rows=issue_rows(index)[:end]
        require(len(rows)==end and verified['verified']==sum(
            r['status'] in ('valid','no auxiliary') for r in rows),'verified count')
        require(all(r['status'] in ('valid','no auxiliary','late receipt') or int(r['bar'])+90000<=now
                    for r in rows),'unfinished registration window')
        first=verify_rows(index,old,seed)[-1][1]+1
        new=encoded(index,first,end)
        verify_rows(index,old+new,seed)
        if target.exists():
            require(target.read_bytes()==old,'concurrent append')
            with target.open('ab') as file:
                file.write(new)
        else:
            with target.open('xb') as file:
                file.write(HEADER+new)
        print(new.decode().rstrip())


def check_event(row,commit):
    require(row['head_sha']==commit and re.fullmatch('[0-9a-f]{40}',commit),'head commit')
    require(row['head_branch']==BRANCH and row['name']=='V23 research checks' and row['event']=='push',
            'unexpected workflow')
    require(row['repository']==BASE and type(row['id']) is int and row['id']>0 and
            row['html_url']==f"https://github.com/{BASE}/actions/runs/{row['id']}",'repository or run URL')
    ts=datetime.strptime(row['created_at'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc)
    return int(ts.timestamp()*1000)+1000


def read_event(commit,run):
    """GitHub run metadata only. A job's duration and a locally dated commit are not proof of arrival."""
    require(type(run) is int and run>0,'run id')
    url=f'https://api.github.com/repos/{BASE}/actions/runs/{run}'
    with urlopen(Request(url,headers={'User-Agent':'V23-Research-Audit/1.0',
                                      'Accept':'application/vnd.github+json'}),timeout=15) as resp:
        require(resp.status==200 and resp.geturl()==url,'run response')
        src=json.load(resp)
    item={key:src[key] for key in ('id','name','head_sha','head_branch','html_url','event','created_at',
                                   'status','conclusion')}
    item['repository']=src['repository']['full_name']
    require(item['id']==run,'run identity')
    check_event(item,commit)
    return item


def git(*args):
    return subprocess.check_output(['git',*args],cwd=DIR)


def commits():
    chain=git('log','--reverse','--first-parent','--format=%H','--',COMMITMENTS).decode().splitlines()
    keys=[INITIAL,*chain]
    for key in keys:
        subprocess.run(['git','merge-base','--is-ancestor',key,'origin/'+BRANCH],cwd=DIR,check=True)
    return keys


def tally(index,old,seed,events,*,full=True):
    """Each collection of digest bytes must be tied to its own original GitHub push."""
    ranges=verify_rows(index,old,seed,complete=full)
    require(len(ranges)==len(events),'proof batches')
    require(events[0]['commit']==INITIAL,'wrong first commit')
    require(len({e['commit'] for e in events})==len(events),'repeated commit')
    accepted=confirmed=0
    groups=[]
    rows=issue_rows(index)
    for (begin,end,expected),ev in zip(ranges,events):
        require(ev['first']==begin and ev['last']==end and ev['attachment_sha256']==expected,'wrong range')
        when=check_event(ev['run'],ev['commit']) if ev['run'] else None
        group=[int(row['issued']) for row in rows[begin-1:end] if row['status'] in ('valid','no auxiliary')]
        accepted+=len(group)
        if when is not None and group:
            require(when>=max(group),'premature stamp')
        margins=[] if when is None else [t+1800000-when for t in group]
        n=sum(ms>=0 for ms in margins)
        confirmed+=n
        groups.append(dict(first=begin,last=end,accepted=len(group),early=n,
                           min_margin_ms=min(margins,default=None),created_upper_ms=when))
    return dict(accepted=accepted,confirmed=confirmed,remaining=accepted-confirmed,
                batches=len(groups),groups=groups)


def bind(index_path,local,output,*,full=True,refresh=False):
    index=index_path.read_bytes()
    seed=(DIR/'initial-digests.tsv').read_bytes()
    old=(DIR/COMMITMENTS).read_bytes() if (DIR/COMMITMENTS).exists() else HEADER
    ranges=verify_rows(index,old,seed,complete=full)
    versions=commits()
    require(len(versions)==len(ranges),'one verified Git commit per range')
    records=[]
    for i,((a,b,h),key) in enumerate(zip(ranges,versions)):
        name='initial-digests.tsv' if not i else COMMITMENTS
        remote=git('show',key+':'+PATH+name)
        require(digest(remote)==h,'original Git bytes')
        item=local/(key+'.json')
        run=json.loads(item.read_bytes()) if item.exists() else None
        if run:
            check_event(run,key)
            if refresh and run.get('status')!='completed':
                fresh=read_event(key,run['id'])
                require(fresh['created_at']==run['created_at'],'timestamp mismatch')
                run=fresh
        records.append(dict(first=a,last=b,commit=key,attachment_sha256=h,run=run))
    result=tally(index,old,seed,records,full=full)
    with output.open('x',encoding='utf8') as f:
        json.dump(dict(verification=result,events=records),f,indent=2,sort_keys=True)
        f.write('\n')
    print(json.dumps({k:v for k,v in result.items() if k!='groups'}))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    commands=p.add_subparsers(dest='task',required=True)
    x=commands.add_parser('append')
    x.add_argument('ledger',type=Path)
    x.add_argument('end',type=int)
    x=commands.add_parser('check-run')
    x.add_argument('commit')
    x.add_argument('run',type=int)
    x.add_argument('output',type=Path)
    x=commands.add_parser('bind')
    for name in ['index','cache','output']:
        x.add_argument(name,type=Path)
    x.add_argument('--partial',action='store_true')
    x.add_argument('--refresh',action='store_true')
    args=p.parse_args()
    if args.task=='append':
        append(args.ledger,args.end)
    elif args.task=='check-run':
        event=read_event(args.commit,args.run)
        with args.output.open('x',encoding='utf8') as f:
            json.dump(event,f,indent=2,sort_keys=True)
            f.write('\n')
        print(json.dumps(event))
    else:
        bind(args.index,args.cache,args.output,full=not args.partial,refresh=args.refresh)
