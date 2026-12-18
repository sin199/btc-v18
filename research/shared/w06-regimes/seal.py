"""One prospective check, paper only. Default mode replays the stored inputs offline."""
import argparse
import json
import time

from feeds import clocks,candles,write,STOP
from inputs06 import HERE,T,F,D,END,KEYS,source,attach,checks,read_csv,np,pd
from design06 import features,pair,forecast,choose,STATES

MODELS = ['Pool','State','OwnLag','Cross']


def predict(sources,frozen,boundary):
    q = int((boundary-T)//F-1)
    rows = []
    local = {k:features(attach(sources[k],frozen,k)) for k in KEYS}
    for k,peer in zip(KEYS,KEYS[::-1]):
        loc = local[k]
        ctx = pair(loc,local[peer])
        assert q==len(loc.valid)-1 and q//D==367
        ready = bool(loc.valid[q] and ctx.common[q] and local[peer].valid[q])
        if ready:
            pred,fit = forecast(ctx,q//D,np.array([q]),3)
            assert fit['last_label']<END
        for m in MODELS:
            record = dict(venue=k,i=q,decision_ms=boundary,entry_ms=boundary+F,expiry_ms=boundary+3*F,
                          close=loc.b[q,4],state=STATES[loc.state[q]],model=m,ready=ready,action=0)
            if ready:
                mu = pred[m+'Mu'].item()
                side,action,net = choose(mu)
                record.update(mu=mu,best_net=net,lean=int(side),action=int(action),
                              train_n=fit['train'],common_n=fit['common_n'],last_label=fit['last_label'])
            rows.append(record)
    return pd.DataFrame(rows)


def main(live,folder):
    checks()
    sources = {k:source(k)[0] for k in KEYS}
    assert T+END*F==STOP
    ticket = folder/'times.json'
    if live:
        folder.mkdir(parents=True)
        meta = clocks()
        ticket.write_text(json.dumps(meta,indent=2)+'\n')
    else:
        meta = json.loads(ticket.read_text())
    boundary = min(meta[x] for x in ('binance_ms','okx_ms'))//F*F
    path = folder/'bars.csv'
    if live:
        write(pd.concat([candles(k,STOP,boundary) for k in KEYS]),path)
    result = predict(sources,read_csv(path),boundary)
    out = folder/'predictions.csv'
    if live:
        write(result,out)
        meta['finished_ms'] = int(time.time()*1000)
        ticket.write_text(json.dumps(meta,indent=2)+'\n')
    else:
        pd.testing.assert_frame_equal(result,read_csv(out),rtol=1e-10,atol=1e-10)
    assert max(meta.values())<boundary+F, 'too late for this paper entry'
    print(meta)
    print(result.to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--record',action='store_true',help='First collection only')
    main(p.parse_args().record,HERE/'shadow')
