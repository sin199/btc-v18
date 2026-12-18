"""Trusted plug-in JSONL protocol; no label fields or future bars passed to predict.
This is NOT an OS security sandbox; execute only reviewed local packages.
"""
import subprocess,selectors,sys,os,bisect,contextlib
from collections import defaultdict
from core import *
from data import load
from registry import open_registration,failure
GRACE=60000
class Model:
    def __init__(self,root,r):
        cmd=list(r['spec']['command']);cmd[0]=sys.executable if cmd[0]=='python' else 'node'
        # Avoid leaking inherited credential environment; no user secrets passed.
        env={k:os.environ[k] for k in ('PATH','LANG','LC_ALL','TZ','SYSTEMROOT') if k in os.environ}
        env.update(PYTHONUNBUFFERED='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',TZ='UTC',PYTHONDONTWRITEBYTECODE='1')
        self.proc=subprocess.Popen(cmd,cwd=Path(root)/'model',env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None)
        self.sel=selectors.DefaultSelector();self.sel.register(self.proc.stdout,selectors.EVENT_READ)
    def predict(self,q):
        self.proc.stdin.write(canonical(q));self.proc.stdin.flush()
        need(bool(self.sel.select(15)),'model response timeout')
        line=self.proc.stdout.readline(1000000)
        need(line.endswith(b'\n'),'model stopped or response too large')
        r=json.loads(line);need(isinstance(r,dict),'model response must be object')
        need(type(r.get('side')) is int and r['side'] in (-1,0,1),'invalid side')
        need(r.get('status') in ('ready','missing'),'invalid model status')
        need(r['status']=='ready' or r['side']==0,'missing cannot signal')
        for key in ('score','event_probability','direction_probability','risk_probability'):
            if key in r and r[key] is not None:
                need(finite(r[key]),'invalid score')
                if key.endswith('probability'):need(0<=r[key]<=1,'invalid probability')
        if 'risk_candidate' in r:
            from risk import validate
            need(r['status']=='ready','missing risk candidate')
            validate(r['risk_candidate'],q['venue'],q['t'])
        return {k:v for k,v in r.items() if k in ('side','status','score','event_probability','direction_probability','risk_probability','risk_candidate','reason')}
    def close(self):
        self.sel.close();self.proc.terminate()
        try:self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait()
        self.proc.stdin.close();self.proc.stdout.close()
class Feed:
    def __init__(self,rows):
        self.rows={k:sorted((r for r in rows if r['venue']==k),key=lambda r:r['t']) for k in VENUES}
        self.times={k:[r['t'] for r in v] for k,v in self.rows.items()}
    def context(self,k,t,n,asof):
        a=self.rows[k];i=bisect.bisect_right(self.times[k],t)
        selected=a[max(0,i-n):i];out=[]
        for r in selected:
            if r['available_ms']>asof:continue
            x={key:r[key] for key in ('t','o','h','l','c','v','q','index','mark')}
            x['buy']=r.get('buy')
            x['features']={name:obj['value'] for name,obj in r.get('features',{}).items() if obj['available_ms']<=asof}
            out.append(x)
        return out
def row(model,feed,r,k,t,last,asof):
    s=r['spec'];h={v:feed.context(v,t,s['lookback'],asof) for v in VENUES}
    current=h[k][-1] if h[k] else None
    if current is None or current['t']!=t:
        z={'side':0,'status':'missing','reason':'missing or not available'}
    else:
        z=model.predict(dict(schema=SCHEMA,venue=k,t=t,close_ms=t+F,asof_ms=asof,history=h,last_signal_t=last))
    raw=z['side'];cool=raw!=0 and last is not None and t-last<=s['cooldown']*F
    return dict(z,side=0 if cool else raw,raw_side=raw,cooldown=bool(cool),venue=k,t=t,asof_ms=asof,context_sha=digest(canonical(h)),registration_id=r['registration_id'])
def replay(root,dataset,output):
    r=open_registration(root);s=r['spec'];need(s['mode']=='historical','historical replay cannot produce prospective results')
    m,rows,_=load(dataset);need(m['dataset_id']==s['dataset_id'],'registered dataset mismatch')
    feed=Feed(rows);decisions=[];model=Model(root,r)
    try:
        last={k:None for k in s['venues']}
        for t in range(s['start'],s['end'],F):
            for k in s['venues']:
                z=row(model,feed,r,k,t,last[k],t+F+GRACE)
                if z['side']:last[k]=t
                decisions.append(z)
        write_rows(output,decisions)
    except Exception as e:failure(root,'replay',e);raise
    finally:model.close()
    return len(decisions)
def record(root,dataset,clock=now):
    root=Path(root);r=open_registration(root);s=r['spec'];need(s['mode']=='prospective','only prospective registration')
    at=clock();t=at//F*F-F
    need(s['start']<=t<s['end'] and t+F<=at<=t+F+GRACE,'outside current seal window')
    m,rows,_=load(dataset);need('fixture' not in m['kinds'],'fixture forbidden')
    need(all(x['available_ms']<=at for x in rows if x['kind']=='observed'),'future receipt')
    # Archived data allowed only as warm-up before original archive cutoff; cohort must be observed.
    need(all(x['kind']=='observed' or x['t']<ARCHIVE_END for x in rows),'archive cannot masquerade as OOS')
    feed=Feed(rows);model=Model(root,r)
    try:
        for k in s['venues']:
            dest=root/'sealed'/f'{k}-{t}.json';need(not dest.exists(),'prediction already sealed')
            prev=[read(p) for p in (root/'sealed').glob(k+'-*.json')] if (root/'sealed').exists() else []
            last=max((x['t'] for x in prev if x['side'] and x['t']<t),default=None)
            z=row(model,feed,r,k,t,last,at);sealed=clock()
            need(t+F<=sealed<=t+F+GRACE,'prediction completed too late')
            z.update(recorded_ms=sealed,dataset_id=m['dataset_id'],dataset_manifest=m)
            put(dest,z)
    except Exception as e:failure(root,'record',e);raise
    finally:model.close()
def seal(root,output,clock=now):
    root=Path(root);r=open_registration(root);s=r['spec'];need(s['mode']=='prospective' and clock()>=s['end'],'cohort not finished')
    rows=[read(p) for p in (root/'sealed').glob('*.json')]
    for x in rows:
        need(x['registration_id']==r['registration_id'] and x['venue'] in s['venues'] and s['start']<=x['t']<s['end'] and x['t']+F<=x['recorded_ms']<=x['t']+F+GRACE,'bad receipt')
    keys=[(x['t'],x['venue']) for x in rows];need(len(keys)==len(set(keys)),'duplicate sealed row')
    write_rows(output,sorted(rows,key=lambda x:(x['t'],x['venue'])))
