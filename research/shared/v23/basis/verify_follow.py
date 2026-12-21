"""Audit both clocks through the extended period and reconstruct forecasts from prefixes."""
import argparse
import json
from pathlib import Path
from model_basis import BASE, HERE, D, SIDES, RULES, required, verify, pd, np
from follow import FOLDER, sequence
from verify_basis import event, check_path, verify_prediction
from core import features, scores, probability, CAL, END, H
from model import clocks, inputs
from cadence import admit


def audit_schedule(b, a1, g):
    # Independent trigger and quota implementation over an unbroken 180-day tape.
    x=inputs(b)
    a=clocks(b,x).iloc[CAL:len(b)-H].dropna()
    assert list(a)==a1['features']
    ratios=[probability(a1['heads'][str(s)],a.values)[:,1]/cut
            for s,cut in zip(SIDES,a1['cuts'])]
    up,down=ratios
    ix=a.index[(np.maximum(up,down)>=1)&(up!=down)].to_numpy()
    wanted=[i for i,ok in zip(ix,admit(ix,6,3)) if ok and i>=END]
    np.testing.assert_array_equal(wanted,g.i)



def run(folder,out):
    required()
    for file in ['WEIGHTS','FOLLOW_CALLS','FOLLOW_PRICES']:
        verify(file+'.sha256')
    read=lambda p:pd.read_csv(p,float_precision='round_trip')
    minutes=dict(tuple(read(FOLDER/'prices/bars.csv').groupby(['venue','parent'])))
    schedule=read(FOLDER/'calls.csv')
    ledger=read(folder/'ledger.csv.gz')
    sums=read(folder/'summary.csv')
    result=[]
    for (year,k),g in schedule.groupby(['year','venue']):
        b,spot=sequence(year,k)
        x=b.values
        base=BASE/'prior' if year==2024 else BASE
        record=json.loads((base/f'locked/{k}{year}.json').read_text())
        audit_schedule(b,record['A1'],g)
        old=record['V23']
        model=json.loads((HERE/f'weights/{k}{year}.json').read_text())
        paths=ledger[(ledger.year==year)&(ledger.venue==k)]
        assert len(paths)==len(g)*len(RULES)
        assert np.diff(g.i).min()>=6 and (g.i//D).value_counts().max()<=3
        assert g.i.min()>=365*D and g.i.max()<455*D-12
        truth={}
        for r in g.itertuples():
            assert r.t==b.t.iat[r.i] and r.t>model['first_test']
            verify_prediction(r,b,spot,model)
            raw=features(b.iloc[r.i-D:r.i+1].reset_index(drop=True)).values[-1:]
            joint,early,_=scores(old,raw)
            p=joint[0]/old['cuts']
            assert r.v23==np.sign(p[0]-p[1]) and r.early==(int(np.sign(early[0,2]-early[0,0])) or r.v23)
            truth[r.i]={d:event(x,r.i,k,minutes,d) for d in (15,89,90)}
        by_index=g.set_index('i')
        for r in paths.itertuples(index=False):
            assert by_index.at[r.i,r.rule]==r.side
            for d in (15,89,90):
                assert getattr(r,f'hit{d}')==(truth[r.i][d]==r.side)
            assert r.right60==bool(r.side*(x[r.i+12,4]-x[r.i+2,1])>0)
            check_path(x,r,None,None)
        for r in sums[(sums.year==year)&(sums.venue==k)].itertuples():
            q=paths[paths.rule==r.rule]
            if r.side:
                q=q[q.side==r.side]
            assert r.alerts==len(q) and r.hit==q.hit15.sum() and r.hit89==q.hit89.sum()
            assert r.hit_waves==q[q.hit15].cluster.nunique()
            if r.fills:
                assert abs(r.net-q.net.mean())<1e-9
        result.append(dict(year=year,venue=k,checks=len(g),paths=len(paths)))
    pd.DataFrame(result).to_csv(out,index=False,mode='x')
    print(sum(r['checks'] for r in result),'additional alerts verified')


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    run(args.folder,args.out)
