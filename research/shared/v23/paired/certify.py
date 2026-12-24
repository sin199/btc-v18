"""Verify the first Git version of every issue and the separately recorded remote readbacks."""
import argparse
import csv
import json
from pathlib import Path
import re
import subprocess
import ledger
from ledger import require
from d2 import d1

ROOT = 'd5d37ca065a479ed4a8c3f003d03b3b27faff12c'
BATCH_SIZE = 5


def read_json(path):
    return json.loads(path.read_text())


def run(folder,*args):
    return subprocess.check_output(['git','-C',str(folder),*args])


def load_receipts(path):
    if path.is_dir():
        return [read_json(p) for p in sorted(path.glob('*.json'))]
    return read_json(path)


def check_time(r,ack):
    t = r['issued']
    due = t+1800000
    git_time = ack['git_ms']
    remote = ack['confirmed_ms']
    http = ack.get('http_date_ms')
    require(git_time <= remote and t <= remote and git_time+999 >= t,
            'time before issue or inconsistent ordering')
    return dict(issued=t, due30=due, committed=git_time, confirmed=remote,
                http_date=http, lag_ms=remote-t, lead_ms=due-remote,
                before_git=int(git_time+999<due), before_readback=int(remote<due),
                before_http=None if http is None else int(t<=http+999<due))


def compare_batch(folder,ack,prior,prefix,study,keys):
    num = ack['batch']
    head = ack['commit']
    require(re.fullmatch('[a-f0-9]{40}',head),'invalid commit ID')
    def git(*args):
        return run(folder,*args).decode().strip()
    info = git('show','-s','--format=%ct %P',head)
    require(info==f"{ack['git_ms']//1000} {prior['commit']}" and ack['git_ms']%1000==0,
            'wrong commit time or predecessor')
    manifest = f'batches/{num:03}.json'
    claims = read_json(folder/manifest)
    require(claims['batch']==num and claims['previous']==prior
            and claims['lock']==study.frozen(),'manifest link')
    slots = study.SLOTS[(num-1)*BATCH_SIZE:num*BATCH_SIZE]
    require([r['bar'] for r in claims['forecasts']]==list(slots),'wrong batch membership')
    added = [manifest]
    table = []
    for r in claims['forecasts']:
        bar = r['bar']
        p = f'issues/{ledger.name(bar)}.json'
        info = dict(batch=num,bar=bar,commit=head)
        if r.get('missing'):
            require(not (folder/p).exists(),'issue added after locked gap')
            table.append(dict(**info,status='missed'))
            continue
        added.append(p)
        row = study.validate(read_json(folder/p),claims['lock'],ack['confirmed_ms'])
        require(row['bar']==bar and row['issued']==r['issued'] and row['price']==r['price']
                and r['sha256']==d1.digest(folder/p)
                and all(row[k]['directions']==r[k] for k in keys),'batch contents')
        table.append(dict(**info,status='issued',sha256=r['sha256'],**check_time(row,ack)))
    require(len(added)-1==ack['count'],'receipt count')
    diff = git('diff','--no-renames','--name-status',prior['commit'],head)
    require(sorted(diff.splitlines())==sorted('A\t'+prefix+p for p in added),
            'extra modification or overwritten issue')
    for p in added:
        require(run(folder,'show',head+':'+prefix+p)==(folder/p).read_bytes(),
                'first committed bytes differ')
    return table


def verify(folder,receipts,complete,*,study=ledger,root=ROOT,keys=('d1','d2')):
    count = (len(study.SLOTS)+BATCH_SIZE-1)//BATCH_SIZE
    require(0<len(receipts)<=count,'empty or oversized receipt list')
    if complete:
        require(len(receipts)==count,'missing batch')
    prefix=run(folder,'rev-parse','--show-prefix').decode().strip()
    prior = dict(commit=root)
    rows = []
    for i,ack in enumerate(receipts,1):
        require(ack['batch']==i,'batch order')
        rows.extend(compare_batch(folder,ack,prior,prefix,study,keys))
        prior = ack
    if complete:
        expected = {ledger.name(r['bar'])+'.json' for r in rows if r['status']=='issued'}
        actual = {p.name for p in (folder/'issues').glob('*.json')}
        require(actual==expected and len(rows)==len(study.SLOTS),'extra or lost issue')
        require(len(list((folder/'batches').glob('*.json')))==count,'extra batch')
    return rows


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('--receipts',type=Path)
    ap.add_argument('--partial',action='store_true')
    ap.add_argument('--csv',type=Path)
    opts=ap.parse_args()
    records=load_receipts(opts.receipts or opts.folder/'receipts.json')
    rows=verify(opts.folder,records,not opts.partial)
    published = [r for r in rows if r['status']=='issued']
    print('batches',len(records),'slots',len(rows),'signed',len(published))
    if published:
        print('before 30 min by first commit, git readback and HTTP date:',
              *(sum(r[k]==1 for r in published)
                for k in ['before_git','before_readback','before_http']))
        print('minimum milliseconds left at readback',min(r['lead_ms'] for r in published))
    if opts.csv:
        keys=list(dict.fromkeys(k for r in rows for k in r))
        with opts.csv.open('x',newline='') as f:
            w=csv.DictWriter(f,fieldnames=keys,lineterminator='\n')
            w.writeheader()
            w.writerows(rows)


if __name__=='__main__':
    main()
