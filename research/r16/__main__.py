"""R16 CLI. Never calls a trading/account endpoint."""
import argparse,concurrent.futures,datetime as dt,hashlib,json,os,pickle,shutil,subprocess,sys,tempfile,time
from pathlib import Path
import numpy as np
import pandas as pd
from . import data,features,labels,model,stats
P=Path(__file__).resolve().parent; ROOT=P.parents[1]; F=300000; DAY=86400000
def dump(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
def out(x):print(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False))
def utc(s):
    if isinstance(s,int):return s
    if s.isdecimal():return int(s)
    d=dt.datetime.fromisoformat(s.replace('Z','+00:00'))
    if d.tzinfo is None:raise ValueError('explicit UTC timezone required')
    return int(d.timestamp()*1000)
def iso(t):return dt.datetime.fromtimestamp(t/1000,dt.timezone.utc).isoformat()
def sources():
    return {str(p.relative_to(P)):data.sha(p.read_bytes()) for p in sorted(P.rglob('*')) if p.is_file() and not any(x in p.parts for x in ('state','outputs','__pycache__')) and not p.name.endswith(('.pyc','.log')) and (p.suffix in ('.py','.json','.md','.lock','.sha') or p.name=='.gitignore')}
def state(args):
    p=Path(args.state);p.mkdir(parents=True,exist_ok=True);return p
def lockfile(args):return state(args)/'freeze.json'
def locked(args):
    f=lockfile(args)
    if not f.exists():raise ValueError('NOT_FROZEN: run freeze after successful data readiness')
    l=json.loads(f.read_text())
    if l['source_hashes']!=sources():raise ValueError('SOURCE_CHANGED: new protocol version required')
    return l
def db(args):return data.connect(state(args)/'research.sqlite')
def audit(args):
    # Copy exactly the archived checksum inventory; nothing in the original repository is overwritten.
    with tempfile.TemporaryDirectory() as tmp:
        dst=Path(tmp)
        for line in (P.parent/'CHECKSUMS').read_text().splitlines():
            _,name=line.split('  ',1); target=dst/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(P.parent/name,target)
        shutil.copyfile(P.parent/'CHECKSUMS',dst/'CHECKSUMS')
        r=subprocess.run([sys.executable,'repeat.py'],cwd=dst,text=True,capture_output=True)
        print(r.stdout,r.stderr,end='');r.check_returncode()
    for f in ('guards.mjs','test.mjs','tape.mjs'):subprocess.run(['node',str(ROOT/'tests'/f)],check=True)
def seed(args):
    with db(args) as d:out(data.seed(d))
def ingest(args):
    s,e=utc(args.start),utc(args.end)
    if lockfile(args).exists():
        l=locked(args)
        # Historical supplement allowed, but never pretend it was observed live or inspect final metrics.
        if e>data.now():raise ValueError('FUTURE_DATA')
    with db(args) as d:
        r={}
        for k in args.venues:
            try:r[k]={'rows_inserted':data.pull(d,k,s,e)}
            except Exception as ex:r[k]={'error':str(ex)}
        out(r)
        if any('error'in x for x in r.values()):raise SystemExit(2)
def ready(args):
    t=data.now()//F*F
    end=t-2*F
    with db(args) as d:
        r={}
        for k in args.venues:
            try:
                n=data.pull(d,k,end-F,end)
                b,meta=data.load(d,k,end,data.now(),start=end-F)
                row=meta.get(end-F)
                hist_ok=bool(row and np.isfinite(b[-1]).all())
                try:clock=data.verify_clock(d,k);r[k]=dict(ok=hist_ok,historical_probe=iso(end-F),inserted=n,clock_hash=clock)
                except Exception as ex:r[k]=dict(ok=False,historical_data=hist_ok,clock_error=str(ex),historical_probe=iso(end-F),inserted=n)
            except Exception as e:r[k]=dict(ok=False,error=str(e))
        out(r)
        return all(x['ok'] for x in r.values())
def freeze(args):
    p=lockfile(args)
    if p.exists():raise ValueError('ALREADY_FROZEN')
    # Must be committed, exact new files clean. No override of failed tests/data access.
    if subprocess.check_output(['git','status','--porcelain','--','research/r16'],cwd=ROOT,text=True).strip():raise ValueError('COMMIT_PROTOCOL_FIRST')
    if not ready(args):raise ValueError('DATA_ACCESS_NOT_READY')
    with db(args) as d:
        t=data.now();s=(max(t,utc(args.max_inspected) if args.max_inspected else 0)//DAY+1)*DAY
        for k in ('bn','okx'):
            b,_=data.load(d,k,t//F*F,t)
            f=features.matrix(b); recent=(f['t']>=t-90*DAY)&(f['t']<=t-2*F)
            if recent.sum()<90*288-20 or f['valid'][recent].mean()<.98:raise ValueError(k+': TRAINING_DATA_COVERAGE_NOT_READY')
        l=dict(status='FROZEN',frozen_utc=iso(t),frozen_ms=t,start=s,end=s+180*DAY,
               source_hashes=sources(),git_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
               max_inspected=args.max_inspected or 'no known future market dates',baseline='918648b73d72482d4a24ca05648bdcdc484f9bc2')
        with p.open('x') as f:f.write(dump(l)+'\n')
        out(l)
def fold(t,l):
    if not l['start']<=t-F<l['end']-12*F:raise ValueError('OUTSIDE_FIXED_HOLDOUT')
    return l['start']+((t-F-l['start'])//(30*DAY))*30*DAY
def get_model(d,k,begin):
    row=d.execute('SELECT * FROM models WHERE venue=? AND begin=?',(k,begin)).fetchone()
    if row:
        if data.sha(row['body'])!=row['sha']:raise ValueError('MODEL_HASH_MISMATCH')
        return pickle.loads(row['body']),row['sha']
    b,_=data.load(d,k,begin,begin);f=features.matrix(b); lab=labels.labels(b)
    m=model.fit(f,lab,begin,b); raw=pickle.dumps(m,protocol=5);h=data.sha(raw)
    d.execute('INSERT INTO models VALUES(?,?,?,?,?)',(k,begin,h,raw,data.sha(b.tobytes())))
    d.commit();return m,h
def prepare(args):
    l=locked(args); t=data.now()//F*F
    begin=fold(t,l)
    with db(args) as d:
        r={}
        for k in args.venues:
            try:
                m,h=get_model(d,k,begin);r[k]=dict(sha256=h,begin=iso(begin),train=m['train_count'],cal=m['cal_count'],train_end=iso(m['train_end']),cal_end=iso(m['cal_end']))
            except Exception as e:r[k]=dict(error=str(e))
        out(r)
def forecast_one(d,k,t,l):
    if not 0<=data.now()-t<=60000:raise ValueError('DEADLINE_MISSED')
    begin=fold(t,l)
    if d.execute('SELECT 1 FROM forecasts WHERE venue=? AND t=?',(k,t)).fetchone():return {'status':'ALREADY_RECORDED'}
    m,h=get_model(d,k,begin); observed=data.now();b,meta=data.load(d,k,t,observed)
    row=meta.get(t-F)
    if not row or row['source']!='public_live' or row['observed']>t+60000:raise ValueError('LIVE_INPUT_NOT_OBSERVED_ON_TIME')
    f=features.matrix(b);i=len(b)-1
    if not f['valid'][i]:raise ValueError('MISSING_CAUSAL_FEATURES')
    if f['zn']!=m['zn'] or f['un']!=m['un']:raise ValueError('FEATURE_ORDER_MISMATCH')
    p=model.predict(f,np.array([i]),m)
    prev=d.execute('SELECT hash,t,body FROM forecasts WHERE venue=? ORDER BY t DESC LIMIT 1',(k,)).fetchone()
    if prev and prev['t']>=t:raise ValueError('NONMONOTONIC_FORECAST')
    # Preserve cooldown across folds by prior committed predictions, independently of future labels.
    hist=d.execute('SELECT t,body FROM forecasts WHERE venue=? AND t>=? AND t<? ORDER BY t DESC',(k,t-6*F,t)).fetchall()
    g=int(f['sigma'][i]>=m['cut'] and not any(json.loads(a['body'])['G'] for a in hist))
    def cooldown(key):
        return not any(json.loads(a['body']).get(key,0) for a in hist)
    from .paths import scores
    neutral,price=scores(b,f,m['path_bank'],np.array([i]),p['ref_all'][:,3])
    def path_alert(a,key,cut):
        up,dn=a[0]
        return int(np.sign(up-dn)) if max(up,dn)>=cut and cooldown(key) else 0
    diag=dict(neutral_side=path_alert(neutral,'neutral_side',m['neutral_cut']),
              price_side=path_alert(price,'price_side',m['price_cut']),
              neutral_up=float(neutral[0,0]),neutral_dn=float(neutral[0,1]),price_up=float(price[0,0]),price_dn=float(price[0,1]),
              v0_alert=int(p['pv0'][0]>=m['v0cut'] and cooldown('v0_alert')),v1_alert=int(p['pv1'][0]>=m['v1cut'] and cooldown('v1_alert')),
              ref_probs=p['ref_all'][0].tolist())
    act=model.action(float(p['pd1'][0]),float(p['m'][0])) if g else 0
    created=data.now()
    if created>t+60000:raise ValueError('FORECAST_COMPUTATION_LATE')
    v=dict(venue=k,t=t,fold=begin,created=created,input_hash=data.sha(b.tobytes()),evidence=row['evidence'],input_available=row['observed'],model_hash=h,previous_hash=prev['hash'] if prev else None,
           G=g,action=act,reason='action' if act else 'low_confidence_or_expected_return' if g else 'no_opportunity_or_cooldown',
           **diag,ref_ix=m['ref_ix'],sigma=float(f['sigma'][i]),sigma_cut=m['cut'],v0cut=m['v0cut'],v1cut=m['v1cut'],
           **{key:float(p[key][0]) for key in ('pv0','pv1','pd1','pdref','m')})
    body=dump(v); digest=data.sha(body.encode())
    d.execute('INSERT INTO forecasts VALUES(?,?,?,?,?)',(k,t,created,body,digest));d.commit()
    return dict(status='RECORDED',t=iso(t),record_hash=digest)
def forecast(args):
    l=locked(args);t=utc(args.asof) if args.asof else data.now()//F*F
    with db(args) as d:
        res={}
        for k in args.venues:
            try:res[k]=forecast_one(d,k,t,l)
            except Exception as e:
                d.execute('INSERT INTO failures VALUES(?,?,?,?)',(k,t,data.now(),str(e)));d.commit();res[k]={'error':str(e)}
        out(res)
def poll_one(args,k,t,l):
    with db(args) as d:
        error=''
        while data.now()<t+60000:
            try:
                # Also recover recent gaps for later labels; only the current bar is on-time.
                data.pull(d,k,t-12*F,t,live=True)
                return forecast_one(d,k,t,l)
            except Exception as e:
                error=str(e)
                if 'OUTSIDE_FIXED' in error:break
                time.sleep(3)
        d.execute('INSERT INTO failures VALUES(?,?,?,?)',(k,t,data.now(),error or 'DEADLINE_MISSED'));d.commit()
        return {'error':error or 'DEADLINE_MISSED'}
def warmup(args):
    # Idempotent archive catch-up only; never generates a missed forecast.
    end=data.now()//F*F-F
    start=1797379200000
    with db(args) as d:
        for k in args.venues:
            seen={r[0] for r in d.execute('SELECT open_ms FROM bars WHERE venue=? AND open_ms>=? AND open_ms<?',(k,start,end))}
            missing=[t for t in range(start,end,F) if t not in seen]
            chunks=[]
            for t in missing:
                if not chunks or t!=chunks[-1][1]:chunks.append([t,t+F])
                else:chunks[-1][1]+=F
            n=sum(data.pull(d,k,a,b) for a,b in chunks)
            print(k,'archive catch-up rows',n,flush=True)
def capture_only(args,k,t):
    with db(args) as d:
        try:return dict(captured=data.pull(d,k,t-12*F,t,live=True))
        except Exception as e:
            d.execute('INSERT INTO failures VALUES(?,?,?,?)',(k,t,data.now(),str(e)));d.commit();return dict(error=str(e))
def observe(args):
    l=locked(args)
    # Restore raw data gaps before observation; retrospective prices never restore forecasts.
    warmup(args)
    while True:
        t=data.now()//F*F
        if args.loop:
            if t>=l['end']+F:break
            if data.now()-t>50000:t+=F
            time.sleep(max(0,(t+8000-data.now())/1000))
        # Keep acquiring through warm-up and the final label-maturity hour.
        before_or_after=not(l['start']<=t-F<l['end']-12*F)
        with concurrent.futures.ThreadPoolExecutor(len(args.venues)) as p:
            r=list(p.map(lambda k:capture_only(args,k,t) if before_or_after else poll_one(args,k,t,l),args.venues))
        out(dict(zip(args.venues,r)))
        if not args.loop:break
        time.sleep(max(0,(t+F+8000-data.now())/1000))
def start(args):
    if set(args.venues)!={'bn','okx'}:raise ValueError('BOTH_VENUES_REQUIRED')
    if not lockfile(args).exists():
        seed(args);warmup(args);freeze(args)
    args.loop=True
    observe(args)
def quality(args):
    l=locked(args)
    with db(args) as d:
        a={}
        for k in args.venues:
            a[k]=dict(predictions=d.execute('SELECT count(*) FROM forecasts WHERE venue=?',(k,)).fetchone()[0],failures=d.execute('SELECT count(*) FROM failures WHERE venue=?',(k,)).fetchone()[0],conflicts=d.execute('SELECT count(*) FROM conflicts WHERE venue=?',(k,)).fetchone()[0])
        out(dict(status='COLLECTING' if data.now()<l['end'] else 'MATURED',start=iso(l['start']),end=iso(l['end']),data_quality=a))
def label_join(d,k,l,asof):
    b,_=data.load(d,k,l['end'],asof,start=l['start']-24*F); lab=labels.labels(b); ans=[]; allpred=[]; prev=None
    for row in d.execute('SELECT * FROM forecasts WHERE venue=? ORDER BY t',(k,)):
        bdy=row['body'];r=json.loads(bdy)
        if data.sha(bdy.encode())!=row['hash'] or r['previous_hash']!=prev:raise ValueError('PREDICTION_CHAIN_MISMATCH')
        prev=row['hash'];t=row['t'];i=(t-F-int(b[0,0]))//F
        if r['created']>t+60000 or r['input_available']>t+60000:raise ValueError('LATE_FORECAST')
        allpred.append(r)
        if not l['start']<=t-F<l['end']-12*F or not 0<=i<len(b)-12 or not np.isfinite(lab['r'][i]):continue
        r=r.copy();r.update({key:float(lab[key][i]) for key in lab});r['entry0']=float(b[i+1,1]);r['entry5']=float(b[i+2,1]);r['entry10']=float(b[i+3,1])
        r['legacyRight']=bool(r['action']*r['old']>0);r['gross']=r['action']*r['r'];r['net']=float(labels.net(r['r'],r['entry'],r['end'],r['action'])) if r['action'] else 0.
        ans.append(r)
    return ans,allpred,b
def legacy(b,rows,start,end,method="G"):
    # R15-style event definition and chronological greedy same-direction match.
    c=b[:,4];t=b[:,0].astype('int64')+F
    ret=np.r_[np.full(12,np.nan),10000*(c[12:]/c[:-12]-1)]
    shock=np.where(abs(ret)>=100-1e-8,np.sign(ret),0)
    ev=[]
    for i in range(24,len(c)):
        s=shock[i]
        if not s or not(start<=t[i]-F<end) or not np.isfinite(ret[i-12:i+1]).all() or (shock[i-12:i]==s).any():continue
        early=np.flatnonzero(s*10000*(c[i-11:i+1]/c[i-12]-1)>=25-1e-8)
        if early.size:ev.append((i,int(s),i-11+int(early[0])))
    gs=sorted([r for r in rows if r.get(method,0)],key=lambda r:r['t']);used=set();timed=set();hit=0;up=dn=0
    for i,s,early in ev:
        for j,r in enumerate(gs):
            a=(r['t']-t[0])//F
            if not (2<=i-a<=12 and a<early and s*10000*(c[i]/c[a]-1)>=75-1e-8 and s*10000*(c[i]/b[a+2,1]-1)>=50-1e-8):continue
            if j not in timed:timed.add(j);break
        for j,r in enumerate(gs):
            a=(r['t']-t[0])//F;direction=(1 if r['pd1']>=.5 else -1) if method=='G' else r[method]
            if j in used or direction!=s or not(2<=i-a<=12 and a<early and s*10000*(c[i]/c[a]-1)>=75-1e-8 and s*10000*(c[i]/b[a+2,1]-1)>=50-1e-8):continue
            used.add(j);hit+=1;up+=s==1;dn+=s==-1;break
    return dict(events=len(ev),up_events=sum(e[1]==1 for e in ev),down_events=sum(e[1]==-1 for e in ev),up_hits=up,down_hits=dn,timing_only=len(timed),hits=hit,alerts=len(gs),f1=2*hit/(len(gs)+len(ev)) if len(gs)+len(ev) else None)
def final(args):
    l=locked(args)
    if data.now()<l['end']:raise ValueError('SEALED_UNTIL '+iso(l['end']))
    folder=state(args)/'final';folder.mkdir(exist_ok=True)
    seal=folder/'evaluation_asof.json'
    if not seal.exists():
        with seal.open('x') as fp:fp.write(dump({'asof':data.now(),'freeze':data.sha(lockfile(args).read_bytes())})+'\n')
    sealdata=json.loads(seal.read_text())
    if sealdata['freeze']!=data.sha(lockfile(args).read_bytes()):raise ValueError('FREEZE_HASH_MISMATCH')
    w=stats.weights();r={}
    with db(args) as d:
        for k in ('bn','okx'):
            rows,preds,b=label_join(d,k,l,sealdata['asof'])
            pd.DataFrame(preds).to_csv(folder/(k+'-predictions.csv'),index=False)
            pd.DataFrame(rows).to_csv(folder/(k+'-ledger.csv'),index=False)
            r[k]=stats.evaluate(rows,l['start'],w);r[k]['legacy']={name:legacy(b,rows,l['start'],l['end'],name) for name in ('G','neutral_side','price_side')};r[k]['full_r15_new_data']='NOT_EVALUABLE_NO_VERIFIED_MICRO_DATA'
        passes=sum(p.get('status')=='PASS' for k in r.values() for p in k.get('tests',{}).values())
        result=dict(status='R16_MAIN_PASS' if passes==10 else 'R16_NOT_PASSED',main_passes=passes,main_total=10,venues=r,legacy_replacement='NOT_EVALUABLE_WITHOUT_ALL_OLD_RULES',live_trading=False,funding='NOT_INCLUDED_IN_R15_COMPARABLE_PRIMARY')
        (folder/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False));
        manifest={p.name:data.sha(p.read_bytes()) for p in sorted(folder.iterdir()) if p.is_file() and p.name!='manifest.json'}
        (folder/'manifest.json').write_text(dump(manifest)+'\n');out(result)
def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--state',default=str(P/'state'));ap.add_argument('--venues',nargs='+',choices=['bn','okx'],default=['bn','okx'])
    sub=ap.add_subparsers(dest='cmd',required=True)
    for name,func in [('audit-r15',audit),('seed',seed),('ready',lambda a:None if ready(a) else sys.exit(2)),('prepare',prepare),('quality',quality),('settle',quality),('evaluate',final),('reproduce',final)]:
        x=sub.add_parser(name);x.set_defaults(func=func)
        if name=='evaluate':x.add_argument('--final',action='store_true')
    x=sub.add_parser('ingest');x.add_argument('--start',required=True);x.add_argument('--end',required=True);x.set_defaults(func=ingest)
    x=sub.add_parser('freeze');x.add_argument('--max-inspected');x.set_defaults(func=freeze)
    x=sub.add_parser('forecast');x.add_argument('--asof');x.set_defaults(func=forecast)
    x=sub.add_parser('observe');x.add_argument('--loop',action='store_true');x.set_defaults(func=observe)
    x=sub.add_parser('start');x.add_argument('--max-inspected');x.set_defaults(func=start)
    a=ap.parse_args()
    if a.cmd=='freeze' and set(a.venues)!={'bn','okx'}:raise ValueError('BOTH_VENUES_REQUIRED')
    a.func(a)
if __name__=='__main__':
    try:main()
    except Exception as e:print('ERROR:',str(e),file=sys.stderr);sys.exit(2)
