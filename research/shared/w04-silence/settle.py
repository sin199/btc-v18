"""One-shot audit of the sealed W04 abstentions. No scheduler or account endpoints."""
import argparse
import json
import subprocess
import time
from pathlib import Path

from shadow import get,BN,OK,PAIR
from signals import np,pd,HERE,F,bars,inputs_check,METHODS,old

VENUES = ['bn','okx']
COLUMNS = ['t','o','h','l','c','v']


def validate(frame,start):
    assert list(frame)==COLUMNS+['venue'] and len(frame)==24
    for k in VENUES:
        part = frame[frame.venue==k]
        np.testing.assert_array_equal(part.t,start+np.arange(12)*F)
        assert np.isfinite(part[COLUMNS]).all().all() and (part[COLUMNS]>0).all().all()
        assert (part.h>=part[['o','c']].max(axis=1)).all() and (part.l<=part[['o','c']].min(axis=1)).all()


def fetch(start):
    end = start+12*F
    if int(time.time()*1000)<end:
        raise RuntimeError('Not due. No request sent.')
    t1 = int(get(BN+'time')['serverTime'])
    t2 = int(get(OK+'public/time')[0]['ts'])
    if min(t1,t2)<end or abs(t1-t2)>60000:
        raise RuntimeError('Check settlement time at both venues')
    x = get(BN+f'klines?symbol=BTCUSDT&interval=5m&startTime={start}&endTime={end-1}&limit=12')
    z = get(OK+f'market/history-candles?instId={PAIR}&bar=5m&after={end}&limit=12')[::-1]
    assert all(int(row[6])==int(row[0])+F-1 for row in x) and all(r[-1]=='1' for r in z)
    parts = []
    for k,rows,v in [('bn',x,5),('okx',z,6)]:
        a = np.asarray(rows,float)[:,[0,1,2,3,4,v]]
        parts.append(pd.DataFrame(a,columns=COLUMNS).assign(venue=k))
    data = pd.concat(parts,ignore_index=True)
    validate(data,start)
    return data,dict(binance_ms=t1,okx_ms=t2,retrieved_ms=int(time.time()*1000))


def outcomes(b,i):
    assert len(b)==i+13
    pending = [row for row in old.targets(b[:,4],b[:,1],len(b)) if row[0]>=i+2]
    side = [d for e,d,first,window in pending if i in window and i+2<=first]
    return dict(event=bool(pending),earlyL=1 in side,earlyS=-1 in side,
                endpoints='|'.join(f'{5*(e-i)}m/{s:+d}' for e,s,_,_ in pending),
                move_bp=1e4*(b[i+12,4]/b[i,4]-1))


def read(f):
    return pd.read_csv(f,float_precision='round_trip')


def main(out,replay):
    inputs_check()
    subprocess.run(['sha256sum','--quiet','-c','SHADOW.sha256'],cwd=HERE,check=True)
    frozen = HERE/'shadow'
    clock = json.loads((frozen/'clock.json').read_text())
    start,end = clock['cutoff_ms'],clock['expires_ms']
    assert start<clock['captured_ms']<=clock['finished_ms']<end==start+12*F
    if int(time.time()*1000)<end:
        print('PENDING',pd.Timestamp(end,unit='ms',tz='UTC'),'No requests or scores.')
        return
    if out.exists():
        raise FileExistsError(out)
    forecast = read(frozen/'forecast.csv')
    prefix = read(frozen/'bars.csv')
    assert forecast.venue.tolist()==VENUES and (forecast.cutoff_ms==start).all() and (forecast.expires_ms==end).all()
    assert (forecast[['Neutral',*METHODS]]==0).all().all()
    if replay is None:
        tail,meta = fetch(start)
    else:
        tail = read(replay/'future.csv')
        meta = json.loads((replay/'retrieval.json').read_text())
    assert min(meta.values())>=end
    validate(tail,start)
    rows = []
    for r in forecast.itertuples():
        def take(frame):
            return frame.loc[frame.venue==r.venue,COLUMNS].to_numpy(float)
        path = np.vstack([bars(r.venue),take(prefix),take(tail)])
        assert path[r.i,0]+F==start and (np.diff(path[:,0])==F).all()
        result = outcomes(path,r.i)
        rows.append(dict(venue=r.venue,cutoff_ms=start,expires_ms=end,action=0,**result,
                         **{m+'_loss':(getattr(r,m)-int(result['event']))**2 for m in ('Vol','VolTree','Event')}))
    out.mkdir(parents=True)
    tail.to_csv(out/'future.csv',index=False,float_format='%.17g')
    (out/'retrieval.json').write_text(json.dumps(meta,indent=2)+'\n')
    pd.DataFrame(rows).to_csv(out/'settled.csv',index=False,float_format='%.17g')
    print('Two abstentions. Only event forecasts scored. No wins or trades assigned.')


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--replay',type=Path,help='Read previously collected future.csv and retrieval.json offline')
    args = parser.parse_args()
    main(args.output,args.replay)
