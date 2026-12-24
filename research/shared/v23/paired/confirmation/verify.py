"""Verify first public versions, source trade pages and collector clocks for confirmation."""
import argparse
import json
from pathlib import Path

import capture
from capture import require
import certify
import crosscheck
import event_times
from scoring import csv_save

ROOT = '43049d69f7f697f8e31373f216e7335ef14283b5'


def provenance(folder,receipts,complete=True):
    return certify.verify(folder,receipts,complete,study=capture,root=ROOT,keys=capture.MODELS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode',choices=['git','verify','fetch','events'])
    ap.add_argument('folder',type=Path)
    ap.add_argument('--receipts',type=Path)
    ap.add_argument('--partial',action='store_true')
    ap.add_argument('--csv',type=Path)
    ap.add_argument('--cache',type=Path)
    ap.add_argument('--export',type=Path)
    ap.add_argument('--from-log',type=Path)
    a = ap.parse_args()
    folder = a.folder
    if a.mode=='git':
        receipts = certify.load_receipts(a.receipts or folder/'receipts.json')
        rows = provenance(folder,receipts,not a.partial)
        signed = [r for r in rows if r['status']=='issued']
        print('common',len(receipts),'batches',len(rows),'slots',len(signed),'signed')
        if signed:
            print('before 30m by Git, readback, HTTP date',
                  *(sum(r[k]==1 for r in signed)
                    for k in ('before_git','before_readback','before_http')),
                  'min margin ms',min(r['lead_ms'] for r in signed))
        if a.csv:
            csv_save(a.csv,rows)
        return
    if a.mode=='events':
        path = a.csv or folder/'events.csv'
        if a.from_log:
            event_times.export_log(a.from_log,path)
        print(json.dumps(event_times.verify(folder,path,capture.originals,capture.SLOTS),indent=2))
        return
    require((folder/'issues').is_dir(),'no signed originals')
    cache = a.cache or folder/'crosscheck.jsonl.gz'
    if a.mode=='fetch':
        require(a.cache is not None, 'need a new lookup directory')
        cache.mkdir(parents=True,exist_ok=True)
        crosscheck.collect(folder,cache,capture.originals)
    data,gaps = crosscheck.verify(folder,cache,capture.originals)
    print('common expanded trade pages',len(data),'unverified',len(gaps),gaps[:3])
    if a.export:
        crosscheck.pack(data,a.export)
        require(crosscheck.verify(folder,a.export,capture.originals)==(data,gaps),'export changed')


if __name__=='__main__':
    main()
