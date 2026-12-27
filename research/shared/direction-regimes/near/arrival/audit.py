"""Recreate the state from raw seconds, independent of minute feeds and the annotation tool."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from near.audit_paths import recovery
from near.audit_scores import HERE,calls,confirm,demand,economics,combined,market,verify,SIDES

ROOT=HERE/'arrival'
KEY={'P30':('P',),'P6':('offset','own_P_all','P'),'N6':('offset','primary','N'),
     'G0':('hour','all','G'),'G15':('quarter','all','G')}


def retrieve(folder,early):
    base=HERE/'price' if early else HERE
    stock=pd.read_csv(base/'locked/selected.csv')
    if not early:
        stock=pd.concat([stock,pd.read_csv(base/'locked/core.csv.gz')],ignore_index=True)
    prior=dict(zip(stock.t,stock.prior_close,strict=True))
    # Only the first six minutes are relevant to the current determination.
    return prior,{t:x[:360].copy() for t,x in recovery(folder,sorted(stock.t),base/'rollup.csv')}


def classify_raw(ms,price,x,d,pad):
    touched=(x[:d,7]>0)&((x[:d,2]*500>=price*501)|(x[:d,3]*500<=price*499))
    stop=d-pad
    when=int(touched.argmax()) if touched.any() else -1
    known=0<=when<stop
    bars=x[:stop].reshape(-1,60,14)
    if not np.all(bars[:,:,7].sum(1)>0):
        return ('unknown',ms,-1,0,0,when)
    last=int(x[:stop,4][np.flatnonzero(x[:stop,7])[-1]])
    near=not known and not (9985*price<last*10000<10015*price)
    return ('moved' if known else ('near' if near else 'inside'),ms+stop*1000,
            when//60 if known else -1,last,int(np.sign(last-price)) if near else 0,when)


def check_set(folder,early,table,summary,record,counts,monthly):
    base=HERE/'price' if early else HERE
    prior,tape=retrieve(folder,early)
    q=pd.read_csv(base/'market'/('quotes.csv.gz' if early else 'anchors.csv.gz')).set_index(['lag','t'])
    wave=pd.read_csv(base/'market/waves.csv')
    result=np.zeros(5,dtype=int)
    for name,key in KEY.items():
        if (name=='P30')!=early:
            continue
        t,s=calls(base,key)
        if early:
            saved=pd.read_csv(base/'locked/selected.csv')
        elif name in ('G0','G15'):
            saved=pd.read_csv(HERE/'locked/core.csv.gz')
        else:
            saved=pd.read_csv(HERE/'locked/selected.csv')
        fade=-saved.set_index('t').loc[t,'move15'].to_numpy()
        month=pd.to_datetime(t,unit='ms',utc=True).strftime('%Y-%m').to_numpy()
        months=pd.period_range('2023-12','2026-05',freq='M') if early else pd.period_range('2026-06','2026-11',freq='M')
        for d in (180,360):
            quotes=q.loc[d].loc[t].reset_index()
            signs={'up':np.ones(len(t),int),'down':-np.ones(len(t),int),'fade15':fade}
            terms=economics(quotes,s,'any')
            controls={k:economics(quotes,v,'any') for k,v in signs.items()}
            for r in (60,120):
                prefix=(name,d,r)
                block=table.loc[prefix].sort_values('t')
                demand(t.tolist()==block.t.tolist() and s.tolist()==block.pred.tolist(),prefix)
                verify(block.fade,fade,prefix)
                wanted=[]
                for ms in t:
                    wanted.append(classify_raw(ms,prior[ms],tape[ms],d,r))
                keys=['state','asof','first','last','warning_side','pre_sec']
                demand(block[keys].values.tolist()==list(map(list,wanted)),('status',prefix))
                labels=block.state.to_numpy()
                verify(block.correct,terms['right'],prefix)
                verify(block.strict,terms['early'],prefix)
                verify(block.net_bp,terms['net_bp'],prefix)
                verify(block.stress_bp,terms['stress_bp'],prefix)
                already=labels=='moved'
                touched=terms['previous']
                late=touched&~already
                verify(block.previous,touched,prefix)
                verify(block.late_touch,late,prefix)
                near=labels=='near'
                inside=labels=='inside'
                waiting=near|inside
                tp=(late&near).sum()
                fn=(late&inside).sum()
                expected=dict(tp=tp,fp=near.sum()-tp,fn=fn,tn=inside.sum()-fn,known=already.sum(),
                       actual=touched.sum(),total=len(t),pending=waiting.sum(),flagged=near.sum(),
                       near_rate=tp/near.sum() if near.any() else np.nan,
                       inside_rate=fn/inside.sum() if inside.any() else np.nan,
                       base_rate=(tp+fn)/waiting.sum(),flag_rate=near.sum()/waiting.sum(),
                       recall=tp/(tp+fn) if tp+fn else np.nan)
                confirm(counts.loc[prefix],expected,prefix)
                result[:2]+=len(t),1
                regions=dict(moved=already,inside=inside,near=near,unknown=labels=='unknown',
                          all=np.ones(len(t),bool),not_moved=waiting)
                for k,keep in regions.items():
                    tag=prefix+(k,)
                    for lab,z in SIDES.items():
                        sub=keep&(s==z) if z else keep
                        metrics=combined(terms,sub)
                        metrics.update(per_month=sub.sum()/len(months),already_known=(sub&already).sum(),
                                       in_transit=(sub&late).sum())
                        for c,alt in controls.items():
                            item=combined(alt,sub)
                            metrics[c+'_right']=item['right']
                            metrics[c+'_net_bp']=item['net_bp']
                        confirm(summary.loc[tag+(lab,)],metrics,tag)
                        result[2]+=1
                    for m in months.astype(str):
                        use=keep&(month==m)
                        calc=dict(n=use.sum(),right=terms['right'][use].sum(),long=(s[use]>0).sum(),
                                  early=terms['early'][use].sum(),previous=touched[use].sum())
                        confirm(monthly.loc[tag+(m,)],calc,tag)
                        result[3]+=1
                    for shift in (0,59):
                        score=market(wave,t[keep]+d*1000,s[keep],shift)
                        for lab,z in SIDES.items():
                            a=score[wave.side==z] if z else score
                            item=dict(waves=len(a),aligned=(a>0).sum(),opposite=(a<0).sum(),miss=(a==0).sum())
                            confirm(record.loc[tag+(shift,lab)],item,tag)
                            result[4]+=1
    return result


def run(early,late,out):
    dest=ROOT/'results'
    index=['group','lag','reserve']
    group=index+['status']
    def read(file,idx):
        return pd.read_csv(dest/file).set_index(idx).sort_index()
    tables=(read('ledger.csv.gz',index),read('summary.csv',group+['prediction']),
            read('recall.csv.gz',group+['shift','market']),read('confusion.csv',index),
            read('monthly.csv.gz',group+['month']))
    total=check_set(early,True,*tables)+check_set(late,False,*tables)
    demand(total.tolist()==[len(tables[i]) for i in (0,3,1,4,2)],'not all records checked')
    report=dict(zip(['calls_across_scenarios','confusion_rows','summary_rows','month_rows','wave_rows'],
                    total.tolist(),strict=True))
    out.write_text(json.dumps(report,sort_keys=True,indent=2)+'\n')
    print(report)


if __name__=='__main__':
    run(*map(Path,sys.argv[1:]))
