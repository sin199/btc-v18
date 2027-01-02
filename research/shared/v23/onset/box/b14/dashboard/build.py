"""Embed verified research in a standalone page. No live API or storage dependency."""
from pathlib import Path
import json
import sys
import hashlib
HERE = Path(__file__).resolve().parent
BASE = HERE.parent
sys.path.insert(0,str(BASE))
from score14 import history,pd,np,M

def rows(name):
    return json.loads(pd.read_csv(BASE/f'results/{name}.csv').to_json(orient='records'))


def cases(v):
    b,_,_ = history(v)
    tail = json.loads((BASE/f'tail/raw/{v}-candles.json').read_text())
    candles = tail if v=='bn' else tail['data'][::-1]
    extra = pd.DataFrame([[int(x[0])+5*M,*map(float,x[1:5])] for x in candles],
                         columns=['t','open','high','low','close']).set_index('t')
    fields = ['open','high','low','close']
    mid = b.index.intersection(extra.index)
    np.testing.assert_allclose(b.loc[mid,fields],extra.loc[mid,fields],atol=1e-6,rtol=0)
    b = pd.concat([b[fields],extra.loc[extra.index>b.index[-1]]])
    assert (b.index.to_series().diff().dropna()==5*M).all()
    locked = pd.read_csv(BASE/'locked.csv.gz')
    signals = locked[locked.venue==v].set_index('t')
    tickets = pd.read_csv(BASE/'results/examples.csv')
    tickets = tickets[tickets.venue==v]
    latest = pd.read_csv(BASE/'tail/result.csv').set_index('venue').loc[v]
    res=[]
    for date in ['2026-12-31 05:15','2026-12-31 '+('21:15' if v=='okx' else '21:00'),
                 '2027-01-01 '+('19:30' if v=='okx' else '18:30'),'2027-01-02 07:45']:
        t=int(pd.Timestamp(date,tz='Asia/Shanghai').timestamp())*1000
        r=signals.loc[t]
        length=72 if date.endswith("07:45") else 75
        chunk=b.loc[t-180*M+5*M:t+(length-36)*5*M]
        assert len(chunk)==length
        bars=chunk.groupby(np.arange(length)//3).agg(dict(open='first',high='max',low='min',close='last'))
        event=dict(date=date[5:],price=r.price,lo=r.lo,hi=r.hi,active=r.pressure15,
                   b13=int(r.B13),flow=int(r.Flow),scout=int(r.Scout),bars=bars.to_numpy().tolist())
        if r.Flow:
            rec = latest if date.endswith('07:45') else tickets[(tickets.t==t)&(tickets.method=='Flow')].iloc[0]
            assert rec.t==t
            event.update({key:rec[key] for key in ['state','entry','target','stop','net','lead','strict','closed','exit']})
            event['offset']=(rec.closed-t)/(15*M)
        res.append(event)
    return res


def package():
    table = {key:rows(key) for key in ['summary','changes','scout','monthly']}
    table['cases']={v:cases(v) for v in ('bn','okx')}
    tickets=pd.read_csv(BASE/'results/ledger.csv.gz')
    sub=tickets[tickets.method.isin(['B13','Flow'])]
    keys=['period','venue','delay','t']
    base=sub[sub.method=='B13'].set_index(keys)
    new=sub[sub.method=='Flow'].set_index(keys)
    f = new.join(base[['side','state','correct30','net']],rsuffix='_old',validate='one_to_one')
    changes = f[f.side!=f.side_old].reset_index()
    table['revised']=json.loads(changes.to_json(orient='records',double_precision=5))
    return table


def update_checkout(dest,doc):
    out = dest/'dist'
    assert (out/'index.html').is_file()
    page=(out/'index.html').read_text()
    start,end='<!-- research start -->','<!-- research end -->'
    header=start+'\n'+(HERE/'portal.html').read_text()+end
    if start in page:
        assert page.count(start)==page.count(end)==1
        page=page[:page.index(start)]+header+page[page.index(end)+len(end):]
    else:
        pos=next(s for s in ['<div class="workspace">','<div class="cols">'] if s in page)
        page=page.replace(pos,header+'\n'+pos,1)
    (out/'index.html').write_text(page)
    (out/'research.html').write_text(doc)


if __name__=='__main__':
    data=package()
    content=json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False,
                       default=lambda x:x.item())
    page=(HERE/'research.in').read_text().replace('__RESEARCH__',content)
    assert '__RESEARCH__' not in page and '<script' not in content.lower()
    (HERE/'research.html').write_text(page)
    print(hashlib.sha256(page.encode()).hexdigest(),len(data['revised']),'changed alerts')
    for checkout in sys.argv[1:]:
        update_checkout(Path(checkout),page)
