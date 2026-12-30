"""Offline verification of C1 originals, adjacent trades, times and conditional paths."""
from argparse import ArgumentParser
from pathlib import Path
import csv
import json
import math
import time
from capture import (HERE,STEP,SLOTS,HORIZONS,WINDOW,LATEST,now,require,validate,read,
                     decisions,market,stamp,save_once)
from publication import (PREFIX,STORE,LOCK,git,gitbytes,load_issues,manifest,groups,ack,
                         entry,activity,check_commit,frozen,guard,remote)
from c1_watch import needed,outcome_path,pair
from c1_model import (d1,d6,l1,pd,np,DAY,D,COLS,g2,features,entry_masks,levels,structure)
from outcome import simulate
import opportunity as q1


def independent(r):
    """Use a second implementation, without UI or a network request."""
    d=r['decision']
    frame=pd.DataFrame(r['bars'],columns=COLS)
    b=frame.iloc[-289:].reset_index(drop=True)
    base=d1.predict(d1.load('okx'),b)['directions']
    near=l1.predict(b,l1.load('okx'))[-1]
    new=d6.predict(b,d6.load('okx'))[-1]
    require(d['d1']==base and np.allclose(new,d['guard']['d6']['scores'],atol=1e-8,rtol=0)
            and np.allclose(near,d['guard']['local']['scores'],atol=1e-8,rtol=0),
            'D1, D6 or L1 replay differs')
    tiled=lambda x:np.tile(x,(len(b),1))
    shown=g2(b,tiled(base),tiled(new),tiled(near),r['q']['price'])[-1].tolist()
    require(shown==d['guard']['shown'],'G2 replay differs')
    m=read(HERE/'weights/okx.json')
    warm=11+(r['t']-STEP)%DAY//STEP
    tape=frame.iloc[-(289+warm):].reset_index(drop=True)
    z=features(tape).to_numpy()[D:]@np.asarray(m['coef']).T
    rank=levels(z,m['cuts'])
    c=d['c1']
    require(np.allclose(c['scores'],z[-1],atol=1e-7,rtol=0) and
            c['levels']==rank[-1].tolist(),'C1 replay differs')
    groups=['quiet' if not s else 'split' if s*f<=0 else 'select' if l>=3 else
            'aligned' if l==2 else 'weak' for s,f,l in zip(shown,z[-1],rank[-1])]
    ranges=np.round(((tape.high-tape.low)/tape.close).rolling(12).mean().values[D:]*1e4,6)
    raw,spacing,keep=entry_masks(z,rank,ranges,tape.t.values[D:])[m['gate']]
    side=int(shown[0] if keep[-1] and groups[0]=='select' else 0)
    require(c['groups']==groups and c['side']==side and bool(side)==bool(c['plan']),
            'selection or simulation admission differs')
    if side:
        p=c['plan']
        require(p['side']==side and p['reference']==b.close.iat[-1] and
                abs(p['stop']-structure(b)[side][-1])<1e-7 and
                p['entry_open_ms']==r['t']+STEP and p['deadline_ms']==r['t']+12*STEP,
                'different entry timing or levels')

    alt=read(HERE/'q1weights/okx.json')
    scores=q1.predict(alt,q1.features(tape).values[D:])
    shown30=np.zeros(len(scores))
    shown30[-1]=shown[0]
    status,used,sides=q1.admission(alt,scores,tape.t.values[D:],shown30)
    item=d['q1']
    require(np.allclose(item['scores'],scores[-1],atol=1e-10,rtol=0) and
            item['side']==sides[-1] and item['used']==used[-1] and
            item['reason']==['below','spacing','quota','guard','admitted'][status[-1]],
            'Q1 replay differs')
    if item['side']:
        s=item['side']
        require(abs(item['plan']['stop']-structure(b)[s][-1])<1e-7,'Q1 stop differs')


def receipt_time(acknowledgement,prior,events):
    a=acknowledgement
    stamp=a.get('activity_ms')
    if events is not None:
        event=events.get((prior['commit'],a['commit']))
        if stamp is not None:
            require(event==(stamp,a['activity_id']),'GitHub push time or event differs')
        if event:
            stamp=event[0]
    if stamp is not None:
        require(type(stamp) is int and stamp%1000==0 and a['git_ms']<=stamp+1000 and
                stamp<=a.get('http_date_ms',now())+1000,'bad proof clock')
    return stamp


def check_publication(root,rows,github,complete):
    lock=frozen()
    require(gitbytes('show',root+':'+PREFIX+LOCK.name)==LOCK.read_bytes(),'wrong lock file')
    events=activity()[1] if github else None
    prior={'commit':root}
    assigned={}
    published=list(groups(rows,now()))
    docs=sorted((STORE/'acks').glob('*.json'))
    require(len(docs)<=len(published) and (not complete or len(docs)==len(published)),
            'commitment count')
    for i,p in enumerate(docs,1):
        require(p==ack(i),'receipt sequence')
        bunch=published[i-1]
        doc,files=manifest(i,bunch,rows,prior,lock)
        a=read(p)
        require(read(files[0])==doc and a['batch']==i and
                a['git_ms']==check_commit(a['commit'],prior['commit'],files),'chain mismatch')
        ts=receipt_time(a,prior,events)
        for t in bunch:
            if t not in rows:
                continue
            r=rows[t]
            require(a['git_ms']+999>=r['issued'] and a['confirmed_ms']>=r['issued'],
                    'issue after local commitment')
            if ts is not None:
                require(ts+999>=r['issued'],'issue after server push')
            assigned[t]=dict(batch=i,commit=a['commit'],push=ts,
                             in_time=ts is not None and ts+999<r['issued']+1800000,
                             before_open=ts is not None and ts+999<t+STEP)
        prior=a
    if complete:
        closure=read(STORE/'closed.json')
        require(closure['root']==root and closure['lock']==lock and closure['issued']==len(rows)
                and closure['batches']==len(docs) and closure['slots']==len(SLOTS)
                and (closure['first'],closure['last'])==(SLOTS[0],SLOTS[-1])
                and closure['missing_issues']==[t for t in SLOTS if t not in rows],
                'incomplete closure')
        last=git('rev-parse','HEAD')
        files=[ack(len(docs)),STORE/'closed.json']
        absent=[]
        for t,r in sorted(rows.items()):
            for kind,due in needed(r):
                path=outcome_path(t,kind)
                if path.is_file():
                    files.append(path)
                else:
                    absent.append([t,kind])
        require(absent==closure['missing_results'] and
                (not absent or closure['closed']>=LATEST),'incorrect missing outcomes')
        check_commit(last,prior['commit'],files)
        require(len(assigned)==len(rows) and
                set(p for p in STORE.rglob('*') if p.is_file())==
                {HERE/p for p in git('ls-files','--','stream').splitlines()},
                'uncommitted or unknown observations')
        if github:
            require(last==remote() and (prior['commit'],last) in events,
                    'unverified final push')
    return assigned


def check_settlement(r,k,due,record,online=False):
    require((record['t'],record['kind'],record['due'])==(r['t'],k,due)
            and due<=record['verified']<=now(),'wrong outcome clock')
    if k!='path':
        p=record['trade']
        require(type(p['trade_id']) is int and p['trade_id']==p['previous_trade_id']+1 and
                p['trade_id']>r['q']['trade_id'] and 0<p['price']<math.inf and
                r['q']['t']<=p['previous_t']<due<=p['t']<=min(due+15000,p['received']) and
                p['received']<=record['verified'],'bad trade proof')
        if online:
            for wait in (0,2,7):
                if wait:
                    time.sleep(wait)
                feeds_pair=pair(due,r['q']['trade_id'])
                if feeds_pair:
                    break
            require(feeds_pair and all(v==feeds_pair[j] for j,v in p.items() if j!='received'),
                    'OKX adjacent trade check failed at '+stamp(due))
            time.sleep(.15)
    if k in ('open','path'):
        b=record['bars']
        require(len(b)==(1 if k=='open' else 12) and
                len(record['pages'])==1 and due<=record['pages'][0]<=record['verified'] and
                all(x[0]==r['t']+(j+1)*STEP and all(0<z<math.inf for z in x)
                    and x[3]<=min(x[1],x[4])<=max(x[1],x[4])<=x[2] for j,x in enumerate(b)),
                'incorrect OHLC path')
        if online:
            require(market(due,len(b))[0]==b,'changed OHLC path')


def costed_plan(r,key,proof,results):
    d=r['decision']
    s=d[key]['side']
    p=d[key]['plan']
    line={'t':r['t'],'model':key,'side':s,'reference':p['reference'],'stop':p['stop'],
          'lower':p['lower'],'upper':p['upper'],'open_at':p['entry_open_ms'],
          'deadline':p['deadline_ms'],'price':r['q']['price']}
    if not proof.get('before_open'):
        return dict(**line,status='unproven')
    if 'open' not in results or 'path' not in results:
        return dict(**line,status='missing')
    first,trail=results['open'],results['path']['bars']
    require(first['bars']==trail[:1],'different waiting candle')
    price=first['trade']['price']
    if abs(price-trail[1][1])>1e-8:
        return dict(**line,status='opening_mismatch',opening=price)
    raw=simulate(s,p['reference'],p['stop'],[b[1:5] for b in trail],price)
    # C1 must remain consistent with G2. A waiting bar can include pre-issue
    # trades. Use its whole range to veto conservatively and retain the raw path.
    if key in ('c1','q1'):
        adverse=trail[0][3 if s>0 else 2]
        guard=s*(adverse/r['q']['price']-1)*10000<=-d['guard']['limitBp']+1e-8
        if guard and raw['status'] not in ('wait_stop','open_stop'):
            return dict(**line,status='guard_touch',opening=price,raw_status=raw['status'],
                        raw_net=raw.get('net'))
    return dict(**line,**raw)


def ledger(rows,assigned,online=False):
    directions,plans=[],[]
    seen={}
    for n,(t,r) in enumerate(sorted(rows.items())):
        if online and n%10==0:
            print('market audit',n,'of',len(rows),flush=True)
        d=r['decision']
        for bar in r['bars']:
            require(seen.setdefault(bar[0],bar)==bar,'OHLC history changed at '+stamp(bar[0]))
        a=assigned.get(t,{})
        results={}
        for k,due in needed(r):
            p=outcome_path(t,k)
            if not p.is_file():
                continue
            record=read(p)
            check_settlement(r,k,due,record,online)
            for b in record.get('bars',[]):
                require(seen.setdefault(b[0],b)==b,'path changed in later sample')
            results[k]=record
        if entry(r):
            for key in ('c1','q1','original'):
                if d[key]['side']:
                    plans.append(costed_plan(r,key,a,results))
        for i,h in enumerate(HORIZONS):
            trade=results.get(str(h),{}).get('trade',{})
            price=r['q']['price']
            px=trade.get('price')
            settled=a.get('in_time') and bool(trade)
            truth=int(px>price)-int(px<price) if settled else None
            rev=-int(np.sign(d['context']['hour']))
            side=d['guard']['shown'][i]
            directions.append(dict(t=t,h=h,issued=r['issued'],trade_id=r['q']['trade_id'],
                price=price,**a,g2=side,d1=d['d1'][i],c1=int(np.sign(d['c1']['scores'][i])),
                reason=d['guard']['reasons'][i],level=d['c1']['levels'][i],
                group=d['c1']['groups'][i],reverse=rev,due=r['issued']+h*60000,
                end=trade.get('t'),end_id=trade.get('trade_id'),end_price=px,truth=truth))
    return directions,plans


def summary(directions):
    output={}
    for h in HORIZONS:
        z=[r for r in directions if r['h']==h]
        nonoverlap=[]
        for r in z:
            if not nonoverlap or r['issued']>=nonoverlap[-1]['due']:
                nonoverlap.append(r)
        all_sets={'all':z,'grid':[r for r in z if (r['t']-SLOTS[0])%(h*60000)==0],
                  'nonoverlap':nonoverlap}
        output[str(h)]={}
        for typ,subset in all_sets.items():
            stats={'observations':len(subset),'settled':sum(r['truth'] is not None for r in subset)}
            for name in ('g2','select','other','split','weak','aligned','quiet','d1','c1'):
                focus=[r for r in subset if name in ('d1','c1') or
                       (name=='g2' and r['g2']) or
                       (name=='other' and r['g2'] and r['group']!='select') or
                       name==r['group']]
                sample=[r for r in focus if r['truth'] is not None]
                k=name if name in ('d1','c1') else 'g2'
                scores=dict(calls=len(focus),n=len(sample),
                    hits=sum(r[k]*r['truth']>0 for r in sample) if name!='quiet' else None,
                    up=sum(r[k]>0 for r in sample),up_hits=sum(r[k]>0 and r['truth']>0 for r in sample),
                    down=sum(r[k]<0 for r in sample),down_hits=sum(r[k]<0 and r['truth']<0 for r in sample),
                    rising=sum(r['truth']>0 for r in sample),falling=sum(r['truth']<0 for r in sample),
                    same_d1=sum(r['d1']*r['truth']>0 for r in sample),
                    reverse_hits=sum(r['reverse']*r['truth']>0 for r in sample))
                stats[name]=scores
            output[str(h)][typ]=stats
    return output


def write_table(path,rows):
    keys=list(dict.fromkeys(k for row in rows for k in row))
    with path.open('x') as fp:
        f=csv.DictWriter(fp,fieldnames=keys or ['t','model','status'])
        f.writeheader()
        f.writerows(rows)


def verify(root,github=False,online=False,complete=False,replay=False,dest=None):
    guard(root)
    rows=load_issues()
    require(not complete or (STORE/'closed.json').is_file(),'not closed yet')
    assigned=check_publication(root,rows,github,complete)
    if replay and rows:
        chunk=list(rows.values())
        for lo in range(0,len(chunk),20):
            part=chunk[lo:lo+20]
            for r,out in zip(part,decisions(part)):
                require(r['decision']==out,'JavaScript replay differs')
                independent(r)
            print('replayed',min(lo+20,len(chunk)),flush=True)
    directions,plans=ledger(rows,assigned,online)
    result=dict(root=root,lock=frozen(),tip=git('rev-parse','HEAD'),slots=len(SLOTS),
                first=SLOTS[0],last=SLOTS[-1],observed=len(rows),published=len(assigned),
                timely=sum(a['in_time'] for a in assigned.values()),
                before_open=sum(a['before_open'] for a in assigned.values()),
                directions=summary(directions),plans=plans)
    if dest:
        dest.mkdir(exist_ok=False,parents=True)
        save_once(dest/'summary.json',result)
        write_table(dest/'directions.csv',directions)
        write_table(dest/'plans.csv',plans)
    print('observed',len(rows),'published',len(assigned),'timely',result['timely'],
          'plans',len(plans),'settlements',
          [result['directions'][str(h)]['all']['settled'] for h in HORIZONS],flush=True)
    return result


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root')
    for k in ('github','online','complete','replay'):
        p.add_argument('--'+k,action='store_true')
    p.add_argument('--out',type=Path)
    a=p.parse_args()
    verify(a.root,a.github,a.online,a.complete,a.replay,a.out)
