"""Verify the fixed D5 forecasts, public push times and matched expiry records."""
import argparse
import csv
import json
from pathlib import Path
import subprocess

import prospect as study
from prospect import (HORIZONS, DATA, SLOTS, STOP, KEYS, observe, ledger, require, np, pd, d1)
import certify
import proof
import crosscheck
from metrics import describe


def public_proof(folder, root, complete, github):
    require(certify.run(folder,'rev-parse','--is-shallow-repository').strip()==b'false',
            'complete history required')
    receipts = certify.load_receipts(folder/'acks')
    rows = certify.verify(folder,receipts,complete,study=study,root=root,keys=KEYS)
    events = proof.activity()[1] if github else {}
    prior = root
    for ack in receipts:
        pair = prior,ack['commit']
        event = events.get(pair)
        if event and 'activity_ms' in ack:
            require(event==(ack['activity_ms'],ack['activity_id']), 'GitHub event disagrees')
        if github and event is None:
            print('no current push event in GitHub activity',ack['batch'])
        ms, identity = event or (ack.get('activity_ms'),ack.get('activity_id'))
        for r in rows:
            if r['batch']!=ack['batch']:
                continue
            r.update(previous=prior,activity_ms=ms,activity_id=identity)
            if r['status']=='issued':
                r['published_early'] = int(ms is not None and r['issued']<=ms+999<r['due30'])
                r['server_lead_ms'] = r['due30']-(ms+999) if ms is not None else None
        prior = ack['commit']
    print(len(receipts),'batches,',len(rows),'slots,',sum(r.get('published_early',0) for r in rows),
          'server-timed before the first expiry')
    if github:
        print('confirmed now by GitHub',sum((r['previous'],r['commit']) in events
              for r in rows if r['status']=='issued'),'originals')
    return rows


def extra_trades(folder,cache):
    # Only read back public IDs which already exist. Never retrieve or create missing calls.
    cache.mkdir(parents=True,exist_ok=True)
    added = 0
    for req in crosscheck.requests(folder,study.originals):
        key,r,h,sha,q = req
        path = cache/(key+'.json')
        if path.is_file():
            crosscheck.validate(req,json.loads(path.read_bytes()))
            continue
        if observe.now()<r['issued']+20_000:
            continue
        page = study.network(crosscheck.page,q['trade_id'])
        if not page:
            continue
        item = dict(key=key,sha256=sha,page=page)
        if h==0:
            item['open'] = study.network(study.market.first,r['issued'])
            if not item['open']:
                continue
        crosscheck.validate(req,item)
        observe.create(path,item)
        added += 1
        if added%100==0:
            print('extra pages',added,flush=True)
    print('extra pages added',added)


def table(folder, at, events, extra):
    items = {r['bar']:r for r in study.originals(folder)}
    receipts = {r['bar']:r for r in events}
    records = []
    earliest = dict.fromkeys(HORIZONS,SLOTS[0])
    for number,bar in enumerate(SLOTS):
        r = items.get(bar)
        start = ledger.name(bar)+'-0'
        push = receipts.get(bar,{})
        for j,h in enumerate(HORIZONS):
            row = dict(slot=number+1,t=bar,h=h)
            records.append(row)
            if r is None:
                row['status'] = 'missed' if at>=bar+observe.WINDOW else 'future'
                continue
            q = r['quote']
            same = r['d1']['directions'][j]==r['d5']['directions'][j]
            consensus = r['d5']['strong'][j] and same
            close = r['bars'][-1][4]
            delta = close-r['bars'][-13][4]
            due = ledger.due(r,h)
            separate = q['t']>=earliest[h]
            if separate:
                earliest[h] = due+observe.GRACE
            row.update(issued=r['issued'],quote_t=q['t'],trade_id=q['trade_id'],start=q['price'],
                       age_ms=r['issued']-q['t'],wait_ms=r['issued']-bar,due=due,
                       d1=r['d1']['directions'][j],d5=r['d5']['directions'][j],
                       score=r['d5']['scores'][j],trend=int(np.sign(delta)),same=same,
                       strong=r['d5']['strong'][j],consensus=consensus,highlight=consensus and h!=60,
                       separate=separate,early=bool(push.get('published_early')),
                       batch=push.get('batch'),start_extra=start in extra)
            if start in extra:
                tick = extra[start]['open']
                row.update(post_start=tick['price'],post_t=tick['t'])
            answer = ledger.answer_path(folder,r,h)
            if not answer.exists():
                row['status'] = 'missing' if at>due+observe.GRACE else 'pending'
                continue
            trade = ledger.verify_answer(folder,r,h,json.loads(answer.read_bytes()))
            if trade['cross_received']>at:
                row['status'] = 'pending'
                continue
            require(trade['cross_received']<=STOP,'late expiry retrieval')
            actual = int(np.sign(trade['price']-r['price']))
            row.update(status='verified',end=trade['price'],end_t=trade['t'],end_id=trade['trade_id'],
                       actual=actual,d5_hit=actual==row['d5'],d1_hit=actual==row['d1'],
                       end_extra=ledger.name(bar)+'-'+str(h) in extra)
            if start in extra:
                row['post_actual'] = int(np.sign(trade['price']-row['post_start']))
    return records


def intervals(rows):
    # 10,000 circular resamples of ten 2-hour blocks, retaining all 240 calendar positions.
    x = np.array([[1,int(r['d5_hit'])-int(r['d1_hit'])] if r['status']=='verified'
                  else [0,0] for r in rows])
    require(len(x)==240,'incorrect calendar grid')
    ix = np.random.default_rng(2305).integers(0,240,size=(10000,10,1))
    n,total = x[((ix+np.arange(24))%240).reshape(-1,240)].sum(axis=1).T
    ok = n>0
    return np.quantile(total[ok]/n[ok],[.025,.975]).tolist() if ok.any() else None


def clean(mapping):
    def python(x):
        if isinstance(x,np.generic):
            x=x.item()
        return None if isinstance(x,float) and not np.isfinite(x) else x
    return {k:python(v) for k,v in mapping.items()}


def summary(records):
    results = {}
    for h in HORIZONS:
        rows = [r for r in records if r['h']==h]
        result = {status:sum(r['status']==status for r in rows)
                  for status in ('verified','missed','missing','pending','future')}
        issued = [r for r in rows if 'issued' in r]
        result.update(issued=len(issued),early=sum(r['early'] for r in issued),
                      start_extra=sum(r['start_extra'] for r in issued),
                      end_extra=sum(r.get('end_extra',False) for r in issued))
        g = pd.DataFrame([r for r in rows if r['status']=='verified'])
        if not g.empty:
            groups = {'all':np.ones(len(g),bool),'strong':g.strong,
                      'agreement_strong':g.consensus,'other':~g.consensus,'changed':~g.same,
                      'separate':g.separate,'early':g.early}
            for name,mask in groups.items():
                result[name] = clean(describe(g,mask))
            if 'post_actual' in g:
                post = g.copy()
                post['actual'] = post.post_actual
                result['post'] = clean(describe(post,post.actual.notna()))
        if result['future']==result['pending']==0:
            result['interval'] = intervals(rows)
        results[str(h)] = result
    return results


def csv_out(path, rows):
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=fields,lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def run(args):
    folder = args.folder
    if args.fetch_extra:
        require(args.cache is not None, 'use --cache to retain additional ID pages')
        extra_trades(folder,args.cache)
    at = observe.now()
    study.check(folder,args.replay)
    events = public_proof(folder,args.base,args.complete,args.github)
    extra = {}
    if args.cache:
        extra,missing = crosscheck.verify(folder,args.cache,study.originals)
        print('extra pages available',len(extra),'missing',len(missing))
    records = table(folder,at,events,extra)
    results = summary(records)
    if args.complete:
        require(at>=SLOTS[-1]+60*60_000 and
                all(v['pending']==v['future']==0 for v in results.values()),'not yet final')
        require(at>=STOP or all(v['missing']==0 for v in results.values()),'still seeking expiries')
    for h,v in results.items():
        print(h, {k:v[k] for k in ('verified','missing','missed','pending','future','early')},
              {k:v.get('all',{}).get(k) for k in ('d1','d5','fixed','broken','fade')})
    if args.output:
        out = args.output
        out.mkdir(parents=True,exist_ok=False)
        csv_out(out/'comparison.csv',records)
        csv_out(out/'publication.csv',events)
        d1.save(out/'summary.json',results)
        if args.cache:
            crosscheck.pack(extra,out/'trade-pages.jsonl.gz')
            require(crosscheck.verify(folder,out/'trade-pages.jsonl.gz',study.originals)==(extra,missing),
                    'page archive round-trip')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    p.add_argument('--base',required=True,help='parent before batch 1')
    p.add_argument('--complete',action='store_true',help='verify every batch and require finality')
    p.add_argument('--github',action='store_true',help='re-read push events from GitHub')
    p.add_argument('--replay',action='store_true',help='recalculate both frozen models')
    p.add_argument('--cache',type=Path,help='directory of ID checks or compressed archive')
    p.add_argument('--fetch-extra',action='store_true',help='only look up already recorded OKX trades')
    p.add_argument('--output',type=Path,help='new directory for the outputs')
    run(p.parse_args())
