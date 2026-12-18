"""Shared candle snapshots: normalized BTC/USDT, UTC open index and actual availability.
Archive timestamps are reconstructed and always labelled historical.
"""
import csv,struct,json,math
from collections import defaultdict
from pathlib import Path
from core import *
FIELDS=('o','h','l','c','v','q','index','mark')
def validate_bar(r):
    need(r.get('venue') in VENUES and type(r.get('t')) is int and r['t']%F==0,'bar key')
    need(all(finite(r.get(k)) and r[k]>0 for k in FIELDS),'bad OHLCV/index/mark')
    need(r['l']<=min(r['o'],r['c'])<=max(r['o'],r['c'])<=r['h'],'OHLC')
    need(r['l']-.01<=r['q']/r['v']<=r['h']+.01,'quote/BTC mismatch')
    need(max(abs(r['c']/r[k]-1) for k in ('index','mark'))<.05,'basis')
    need(type(r.get('available_ms')) is int and r['available_ms']>=r['t']+F,'availability')
    need(r.get('kind') in ('archive','observed','fixture'),'provenance kind')
    need(re.fullmatch('[0-9a-f]{64}',r.get('source_sha','')),'source hash')
    if 'buy' in r and r['buy'] is not None:need(finite(r['buy']) and 0<=r['buy']<=r['v'],'buy volume')
    for name,x in r.get('features',{}).items():
        need(isinstance(name,str) and type(x.get('available_ms')) is int and x['available_ms']>=r['t']+F and re.fullmatch('[0-9a-f]{64}',x.get('source_sha','')),'feature availability/source')
        canonical(x['value'])
    return r
def validate_funding(rows):
    seen=set()
    for r in rows:
        key=(r['venue'],r['t'])
        need(r['venue'] in VENUES and type(r['t']) is int and r['t']%(8*3600000)==0 and key not in seen,'funding key')
        need(finite(r['rate']) and finite(r['mark']) and r['mark']>0,'funding fields')
        seen.add(key)
def snapshot(output,rows,funding=(),sources=None):
    output=Path(output);by={}
    for r in rows:
        validate_bar(r);key=(r['venue'],r['t'])
        if key in by:
            old=by[key]
            need({k:old.get(k) for k in (*FIELDS,'buy','kind','features')}=={k:r.get(k) for k in (*FIELDS,'buy','kind','features')},'conflicting finalized candle')
            if old['available_ms']<=r['available_ms']:continue
        by[key]=r
    need(bool(by),'empty snapshot')
    funding=list(funding);validate_funding(funding)
    # A single explicit immutable output directory; no overwrites.
    output.mkdir(parents=True,exist_ok=False)
    write_rows(output/'bars.jsonl',[by[k] for k in sorted(by)])
    write_rows(output/'funding.jsonl',sorted(funding,key=lambda r:(r['venue'],r['t'])))
    quality={}
    for k in VENUES:
        ts=sorted(t for v,t in by if v==k)
        if ts:quality[k]=dict(rows=len(ts),first=ts[0],last=ts[-1],gaps=(ts[-1]-ts[0])//F+1-len(ts))
    m=dict(schema=SCHEMA,quality=quality,kinds=sorted({r['kind'] for r in by.values()}),sources=sources or {},files=file_map(output))
    m['dataset_id']=digest(canonical(m));put(output/'manifest.json',m)
    return m
def load(root):
    root=Path(root);m=read(root/'manifest.json');body={k:v for k,v in m.items() if k!='dataset_id'}
    need(m['schema']==SCHEMA and digest(canonical(body))==m['dataset_id'],'manifest identity')
    need(file_map(root)=={**m['files'],'manifest.json':sha(root/'manifest.json')},'dataset changed')
    rows=jsonl(root/'bars.jsonl');fund=jsonl(root/'funding.jsonl')
    for r in rows:validate_bar(r)
    need(len({(r['venue'],r['t']) for r in rows})==len(rows),'duplicate')
    validate_funding(fund)
    return m,rows,fund
def archive(root,output):
    root=Path(root);rows=[];sources={}
    expected={n:h for h,n in (l.split('  ') for l in (root/'CHECKSUMS').read_text().splitlines())}
    for k,name,n in [('bn','binance.bin',10),('okx','okx.bin',9)]:
        p=root/name;h=sha(p);need(expected.get(name)==h,'archive checksum mismatch');sources[name]=h
        raw=p.read_bytes();need(len(raw)==105120*n*8,'archive length')
        for i,r in enumerate(struct.iter_unpack('<'+'d'*n,raw)):
            t=int(r[0]);need(t==1765843200000+i*F,'archive clock')
            rows.append(dict(venue=k,t=t,**dict(zip(FIELDS,r[1:7]+r[-2:])),buy=r[7] if k=='bn' else None,available_ms=t+F,kind='archive',source_sha=h))
    # Archived funding is separate; OKX mark is previous completed mark close.
    bars={(r['venue'],r['t']):r for r in rows};fund=[]
    for k in VENUES:
        p=root/'codex-b/data'/f'{k}-funding.csv'
        sources[str(p.relative_to(root))]=sha(p)
        for r in csv.DictReader(p.open()):
            t=int(r['ts_ms']);slot=round(t/(8*3600000))*8*3600000
            if abs(t-slot)>1000:continue
            mark=float(r['mark']) if r['mark'] else bars.get((k,slot-F),{}).get('mark')
            if mark and slot<=ARCHIVE_END:fund.append(dict(venue=k,t=slot,rate=float(r['rate']),mark=mark))
    return snapshot(output,rows,fund,sources)
def from_packets(raw,output):
    """Read raw public packets produced by collect.py. No replay availability forgery."""
    from collect import normalize
    rows=[];fund={};sources={}
    for p in sorted(Path(raw).glob('*.json')):
        h=sha(p);sources[p.name]=h
        packet=read(p)
        rr,ff=normalize(packet,h);rows.extend(rr)
        for r in ff:
            key=r['venue'],r['t']
            if key in fund:need(fund[key]==r,'conflicting funding')
            fund[key]=r
    return snapshot(output,rows,fund.values(),sources)
def merge(output,inputs):
    rows=[];fund={};sources={}
    for p in inputs:
        m,r,f=load(p);sources[m['dataset_id']]=m['files'];rows+=r
        for x in f:
            key=x['venue'],x['t'];need(key not in fund or fund[key]==x,'funding conflict');fund[key]=x
    return snapshot(output,rows,fund.values(),sources)
