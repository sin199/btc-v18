"""Check public trades again and export a read-only point-in-time V23 D4 evidence set."""
from pathlib import Path
import argparse
import csv
import gzip
import json
import shutil
import zipfile

import study as s
import d4score
from study import observe,ledger,require,H,d1
import crosscheck
import event_times
import verify_d4


def put(path,value):
    with path.open('x') as f:
        json.dump(value,f,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)
        f.write('\n')


def copy(src,dest):
    require(src.is_file() and not dest.exists(),'missing or repeated evidence')
    shutil.copyfile(src,dest)
    require(d1.digest(src)==d1.digest(dest),'copy changed')


def pages(folder,cache):
    """Keep the signed quote in the primary outcome. Compare a post-issuance quote separately."""
    output={}
    for req in crosscheck.requests(folder,s.originals):
        path=cache/(req[0]+'.json')
        if path.is_file():
            output[req[0]]=crosscheck.validate(req,json.loads(path.read_text()))
    path=folder/'trade-pages.jsonl.gz'
    crosscheck.pack(output,path)
    data,missing=crosscheck.verify(folder,path,s.originals)
    require(data==output,'page export')
    extra=[]
    for r in s.originals(folder):
        name=ledger.name(r['bar'])
        item=data.get(name+'-0',{})
        tick=item.get('open')
        if not tick:
            continue
        for j,h in enumerate(H):
            if not ledger.answer_path(folder,r,h).is_file():
                continue
            answer=ledger.settle(folder,r,h)
            end=answer['price']
            base=r['price']
            side=r['d4']['directions'][j]
            alt=tick['price']
            extra.append(dict(bar=r['bar'],horizon=h,issued=r['issued'],quote=base,first=alt,
                              first_id=tick['trade_id'],first_t=tick['t'],delay_ms=tick['t']-r['issued'],
                              end=end,call=side,primary=int((end-base)*side>0),
                              post_issue=int((end-alt)*side>0)))
    d4score.save_csv(folder/'post-issue.csv',extra)
    check={}
    for h in H:
        a=[r for r in extra if r['horizon']==h]
        check[str(h)]=dict(n=len(a),correct=sum(r['primary'] for r in a),
                           post_issue_correct=sum(r['post_issue'] for r in a),
                           changed=sum(r['primary']!=r['post_issue'] for r in a))
    return dict(verified_pages=len(data),missing_pages=missing,post_issue=check)


def public_events(log,at):
    """Expose the reason for rejected flow rows without publishing arbitrary error text."""
    labels={'taker total does not match fixed BTC volume':'taker_volume_mismatch',
            'incomplete taker history':'taker_gap','duplicate flow':'taker_duplicate',
            'taker timestamp offset':'taker_offset','contract precision':'taker_precision'}
    found={}
    for line in log.read_text().splitlines():
        parts=line.split(' ',4)
        if len(parts)==5 and parts[1:3]==['issue','error'] and parts[4] in labels:
            found[int(parts[0]),int(parts[3])]=labels[parts[4]]
    for row in event_times.scrub(log):
        if row[0]>at:
            continue
        if row[1]=='issue' and row[4]=='other_rejected':
            row[4]=found.get((row[0],row[2]),row[4])
        yield row


def snapshot(folder,receipts,log,cache,dest,asof=None,replay=False):
    """Read the writer's ledger into a new immutable view, without changing its files."""
    at=observe.now() if asof is None else asof
    acks=[r for r in d4score.certify.load_receipts(receipts) if r['confirmed_ms']<=at]
    require(acks,'no published batch')
    # Exclude later batches. A public snapshot ends only after a complete batch.
    dest.mkdir(parents=True,exist_ok=False)
    for key in ('batches','issues','answers'):
        (dest/key).mkdir()
    put(dest/'receipts.json',acks)
    for a in acks:
        rel=Path('batches')/f"{a['batch']:03}.json"
        copy(folder/rel,dest/rel)
    summary=d4score.run(folder,dest/'receipts.json',dest/'scoring',replay,at)
    for key in ('summary.json','comparison.csv','publication.csv'):
        (dest/'scoring'/key).rename(dest/key)
    (dest/'scoring').rmdir()
    require(all(q['published']==q['issued'] for q in summary.values()),'unpublished calls at cutoff')
    require(len(acks)*5>=summary['30']['missed']+summary['30']['issued'],'gap not yet published')
    for r in s.originals(folder):
        if r['issued']>at:
            continue
        path=s.source_path(folder,r['bar'])
        copy(path,dest/path.relative_to(folder))
        for h in H:
            p=ledger.answer_path(folder,r,h)
            if p.exists() and json.loads(p.read_text())['trade']['cross_received']<=at:
                copy(p,dest/p.relative_to(folder))
    audit=verify_d4.verify(dest)
    with (dest/'events.csv').open('x',newline='') as f:
        w=csv.writer(f,lineterminator='\n')
        w.writerow(event_times.KEYS)
        w.writerows(public_events(log,at))
    audit['events']=event_times.verify(dest,dest/'events.csv',s.originals,s.SLOTS)
    audit['extra']=pages(dest,cache)
    audit['asof']=at
    audit['batches']=len(acks)
    audit['head']=acks[-1]['commit']
    audit['replayed']=replay
    put(dest/'audit.json',audit)
    for key in ('verify_d4.py','PLAN.md','METHOD.md','LOCK.sha256','SCORING.sha256','flow.csv'):
        copy(s.HERE/key,dest/key)
    (dest/'说明.txt').write_text(
        'V23 D4 · OKX BTC 永续研究原件及核验\n\n'
        '可直接在解压目录执行 python verify_d4.py，只使用 Python 3.10 以上标准库。\n'
        '脚本从 issues 的四套原始方向和 answers 的相邻成交重新计数，检查首版清单链接和汇总。\n'
        'Git 首次提交字节与原件的核对另在完整工作树中完成。文件哈希不能独立证明发布时间。\n'
        '所有时间戳为 UTC 毫秒。comparison.csv 覆盖计划的全部位置，方向 1 为涨，-1 为跌。\n'
        'upcoming 未开始，missed 漏发，pending 待核验，missing 到期暂缺，verified 已核验。\n'
        'post-issue.csv 另用签发后第一笔成交重算，仅作起价敏感性检查，不改主口径。\n'
        'trade-pages.jsonl.gz 保存额外按编号查回的成交页面，未取得的编号列在 audit.json。\n'
        '原始输入与数字按首次保存的文件保留。预期之外的零结果或缺项不能当作命中。\n'
        '研究方法和完整代码见 https://github.com/sin199/btc-v18/tree/research/shared/research/shared/v23/d4\n',
        encoding='utf-8')
    manifest(dest)
    return audit


def manifest(folder):
    hashes=[d1.digest(p)+'  '+p.relative_to(folder).as_posix() for p in sorted(folder.rglob('*')) if p.is_file()]
    with (folder/'SHA256SUMS').open('x') as f:
        f.write('\n'.join(hashes)+'\n')


def archive(folder,path):
    with zipfile.ZipFile(path,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as out:
        for p in sorted(folder.rglob('*')):
            if p.is_file():
                out.write(p,p.relative_to(folder).as_posix())
    with zipfile.ZipFile(path) as f:
        require(f.testzip() is None,'corrupt zip')


def gzip_data(path,data):
    with path.open('xb') as f, gzip.GzipFile(filename='',mode='wb',fileobj=f,mtime=0) as out:
        out.write(data)


def compact(snapshot,dest):
    """Small research-branch supplement. Originals already live on the proof branch."""
    dest.mkdir(parents=True,exist_ok=False)
    for key in ('receipts.json','events.csv','publication.csv','summary.json','audit.json',
                'trade-pages.jsonl.gz','post-issue.csv'):
        copy(snapshot/key,dest/key)
    gzip_data(dest/'comparison.csv.gz',(snapshot/'comparison.csv').read_bytes())
    lines=b''.join(p.read_bytes() for p in sorted((snapshot/'answers').glob('*.json')))
    gzip_data(dest/'answers.jsonl.gz',lines)
    manifest(dest)


def restore(proof,supplement,dest):
    """Reconstruct on a new path from a proof worktree and a compact supplement. No network."""
    require(not dest.exists(),'must use a new path')
    for line in (supplement/'SHA256SUMS').read_text().splitlines():
        sha,name=line.split(None,1)
        require(Path(name).name==name and d1.digest(supplement/name)==sha,'changed supplement')
    dest.mkdir(parents=True)
    for key in ('issues','batches','answers'):
        (dest/key).mkdir()
    for key in ('summary.json','audit.json','events.csv','receipts.json','publication.csv',
                'post-issue.csv','trade-pages.jsonl.gz'):
        copy(supplement/key,dest/key)
    for item in json.loads((dest/'receipts.json').read_text()):
        rel=Path('batches')/f"{item['batch']:03}.json"
        copy(proof/rel,dest/rel)
        for c in json.loads((dest/rel).read_text())['forecasts']:
            if not c.get('missing'):
                path=s.source_path(proof,c['bar'])
                copy(path,dest/path.relative_to(proof))
    with gzip.open(supplement/'comparison.csv.gz','rb') as f:
        (dest/'comparison.csv').write_bytes(f.read())
    sources={d1.digest(p):int(p.stem.split('-')[-1]) for p in (dest/'issues').glob('*.json')}
    with gzip.open(supplement/'answers.jsonl.gz','rb') as f:
        for line in f:
            data=json.loads(line)
            name=sources[data['sha256']]
            h=data['horizon']
            require(h in H,'unknown horizon')
            with ledger.answer_path(dest,dict(bar=name),h).open('xb') as p:
                p.write(line)
    audit=verify_d4.verify(dest)
    event_times.verify(dest,dest/'events.csv',s.originals,s.SLOTS)
    checked,gaps=crosscheck.verify(dest,dest/'trade-pages.jsonl.gz',s.originals)
    recorded=json.loads((dest/'audit.json').read_text())
    require(all(recorded[k]==v for k,v in audit.items()) and gaps==recorded['extra']['missing_pages']
            and len(checked)==recorded['extra']['verified_pages'],'restoration failed')
    return audit


if __name__=='__main__':
    p=argparse.ArgumentParser()
    sub=p.add_subparsers(dest='mode',required=True)
    child=sub.add_parser('fetch',help='request only independently identified trade IDs and opening pairs')
    child.add_argument('folder',type=Path)
    child.add_argument('cache',type=Path)
    child=sub.add_parser('snapshot',help='read the original Git worktree and export new evidence')
    for arg in ('folder','receipts','log','cache','dest'):
        child.add_argument(arg,type=Path)
    child.add_argument('--asof',type=int)
    child.add_argument('--replay',action='store_true')
    child.add_argument('--zip',type=Path)
    child.add_argument('--compact',type=Path)
    child=sub.add_parser('restore',help='reassemble without touching the study worktree')
    for arg in ('folder','supplement','dest'):
        child.add_argument(arg,type=Path)
    a=p.parse_args()
    if a.mode=='fetch':
        a.cache.mkdir(parents=True,exist_ok=True)
        crosscheck.collect(a.folder,a.cache,s.originals)
    elif a.mode=='snapshot':
        result=snapshot(a.folder,a.receipts,a.log,a.cache,a.dest,a.asof,a.replay)
        if a.zip:
            archive(a.dest,a.zip)
        if a.compact:
            compact(a.dest,a.compact)
        print(json.dumps(result,ensure_ascii=False))
    else:
        print(restore(a.folder,a.supplement,a.dest))
