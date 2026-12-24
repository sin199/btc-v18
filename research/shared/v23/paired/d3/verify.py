"""Certify paired Git evidence, or recheck trades using wider OKX history pages."""
import argparse
import json
from pathlib import Path
import re

import follow
from follow import d1, require, ledger
import certify
import event_times
from certify import load_receipts, read_json, run, check_time
import crosscheck
from scoring import csv_save

ROOT = 'b829d5e4b69f31dc3ba22ed50fc70331e8dc13c3'
COUNT = 43


def provenance(source, folder, parents, receipts, complete):
    require(0<len(receipts)<=COUNT and len(parents)>=len(receipts)+10, 'invalid receipt count')
    if complete:
        require(len(receipts)==COUNT, 'missing D3 batches')
    # Check every first version of the D2 inputs in the other branch.
    linked = certify.verify(source,parents,complete)
    pinned = {r['bar']:r for r in linked if r['status']=='issued'}
    prefix = run(folder,'rev-parse','--show-prefix').decode().strip()
    lock = follow.frozen()
    prior, rows = dict(commit=ROOT), []
    for num,ack in enumerate(receipts,1):
        head = ack['commit']
        require(ack['batch']==num and re.fullmatch('[a-f0-9]{40}',head), 'batch number or commit')
        info = run(folder,'show','-s','--format=%ct %P',head).decode().strip()
        require(info==f"{ack['git_ms']//1000} {prior['commit']}" and ack['git_ms']%1000==0,
                'D3 commit time or parent')
        name = f'batches/{num:03}.json'
        manifest = read_json(folder/name)
        parent = parents[num+9]['commit']
        require(manifest['batch']==num and manifest['previous']==prior and manifest['lock']==lock
                and manifest['parent_commit']==parent, 'bad D3 manifest')
        slots = list(follow.SLOTS[(num-1)*5:num*5])
        require([r['bar'] for r in manifest['forecasts']]==slots, 'wrong D3 slots')
        added = [name]
        for claim in manifest['forecasts']:
            bar = claim['bar']
            p = f'issues/{ledger.name(bar)}.json'
            out = dict(batch=num,bar=bar,commit=head,parent_commit=parent)
            if claim.get('missing'):
                require(not (folder/p).exists(), 'late D3 original')
                rows.append(dict(**out,status='missed'))
                continue
            added.append(p)
            r = follow.validate(read_json(folder/p),lock,ack['confirmed_ms'],source)
            require(r['bar']==bar and r['issued']==claim['issued'] and r['price']==claim['price']
                    and claim['sha256']==d1.digest(folder/p)
                    and all(r[k]['directions']==claim[k] for k in ('d1','d2','d3'))
                    and pinned[bar]['commit']==parent
                    and claim['source_sha256']==r['source_sha256']==pinned[bar]['sha256'],
                    'D3 first decision or source mismatch')
            rows.append(dict(**out,status='issued',sha256=claim['sha256'],
                             parent_sha256=claim['source_sha256'],**check_time(r,ack)))
        require(len(added)-1==ack['count'], 'receipt size')
        changes = run(folder,'diff','--no-renames','--name-status',prior['commit'],head)
        require(sorted(changes.decode().splitlines())==sorted('A\t'+prefix+f for f in added),
                'D3 unexpected change')
        for p in added:
            require(run(folder,'show',head+':'+prefix+p)==(folder/p).read_bytes(),
                    'D3 differs from first committed version')
        prior = ack
    if complete:
        want = {ledger.name(r['bar'])+'.json' for r in rows if r['status']=='issued'}
        have = {p.name for p in (folder/'issues').glob('*.json')}
        require(want==have and len(rows)==len(follow.SLOTS),'D3 extra or lost original')
        require(len(list((folder/'batches').glob('*.json')))==COUNT,'D3 extra batch')
    return rows


def check_trades(source,folder,cache,fetch=False,export=None):
    def originals(f):
        return follow.originals(source,f)
    if fetch:
        cache.mkdir(parents=True,exist_ok=True)
        crosscheck.collect(folder,cache,originals)
    data, gaps = crosscheck.verify(folder,cache,originals)
    print('D3 expanded trade pages',len(data),'unverified',len(gaps),gaps[:3])
    if export:
        crosscheck.pack(data,export)
        require(crosscheck.verify(folder,export,originals)==(data,gaps),'trade export changed')
    return data, gaps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=['git','verify','fetch','events'])
    ap.add_argument('source',type=Path)
    ap.add_argument('folder',type=Path)
    ap.add_argument('--parents',type=Path)
    ap.add_argument('--receipts',type=Path)
    ap.add_argument('--partial',action='store_true')
    ap.add_argument('--csv',type=Path)
    ap.add_argument('--cache',type=Path)
    ap.add_argument('--export',type=Path)
    ap.add_argument('--from-log',type=Path)
    a = ap.parse_args()
    if a.mode=='events':
        path = a.csv or a.folder/'events.csv'
        if a.from_log:
            event_times.export_log(a.from_log,path)
        def reader(folder):
            return follow.originals(a.source,folder)
        print(json.dumps(event_times.verify(a.folder,path,reader,follow.SLOTS),indent=2))
        return
    if a.mode=='git':
        records = load_receipts(a.receipts or a.folder/'receipts.json')
        parents = load_receipts(a.parents or a.source/'receipts.json')
        rows = provenance(a.source,a.folder,parents,records,not a.partial)
        signed = [r for r in rows if r['status']=='issued']
        print('D3 batches',len(records),'slots',len(rows),'linked originals',len(signed))
        if signed:
            print('before 30m by Git, readback, HTTP date',
                  *(sum(r[k]==1 for r in signed)
                    for k in ('before_git','before_readback','before_http')),
                  'min margin ms',min(r['lead_ms'] for r in signed))
        if a.csv:
            csv_save(a.csv,rows)
    else:
        require((a.folder/'issues').is_dir(), 'missing D3 ledger')
        if a.mode=='fetch':
            require(a.cache is not None, 'fetch needs a separate cache directory')
        check_trades(a.source,a.folder,a.cache or a.folder/'crosscheck.jsonl.gz',
                     a.mode=='fetch',a.export)


if __name__=='__main__':
    main()
