"""Offline checks of publication-time snapshots. A later reading never replaces an earlier one."""
import argparse
import json
from pathlib import Path

from feeds import STOP,F,write
from inputs06 import HERE,KEYS,np,pd,read_csv


def run(out):
    initial = read_csv(HERE/'shadow/bars.csv')
    first = initial[(initial.t==STOP+28*F)&(initial.venue=='okx')].copy()
    assert len(first)==1 and not first.ok.item()
    stamp = json.loads((HERE/'shadow/times.json').read_text())
    first['start_ms'] = stamp['local_ms']
    # The finish timestamp bounds the response. It includes model processing.
    first['received_ms'] = stamp['finished_ms']
    first['target_s'] = 0
    initial_rows = [first]
    for sec in (120,240,960):
        z = read_csv(HERE/f'availability/{sec}.csv')
        assert len(z)==1 and z.t.item()==first.t.item()
        initial_rows.append(z.assign(start_ms=z.local_ms,target_s=sec))
    base = pd.concat(initial_rows).assign(boundary=STOP+29*F,status='received')
    later = read_csv(HERE/'probe.csv')
    expected = {(STOP+j*F,k,s) for j in (30,31,32) for k in KEYS for s in (15,60,120,240)}
    assert len(later)==24 and set(zip(later.boundary,later.venue,later.target_s))==expected
    result = []
    for (end,k),group in pd.concat([base,later]).groupby(['boundary','venue']):
        rows = group.sort_values('target_s').copy()
        assert (rows.start_ms>=end).all() and (rows.received_ms>=rows.start_ms).all()
        good = rows.status.eq('received')
        received = rows[good]
        assert (received.t==end-F).all()
        ok = np.isclose(received.v,received.total,atol=1e-6,rtol=1e-7)&received.buy.between(0,received.v)
        np.testing.assert_array_equal(received.ok,ok)
        ref = rows.iloc[-1]
        rows['start_s'] = (rows.start_ms-end)/1000
        rows['end_s'] = (rows.received_ms-end)/1000
        rows['total_minus_volume'] = rows.total-rows.v
        rows['buy_minus_last'] = rows.buy-ref.buy
        rows['sell_minus_last'] = (rows.total-rows.buy)-(ref.total-ref.buy)
        rows['max_price_revision'] = (rows[['o','h','l','c']]-ref[['o','h','l','c']].astype(float)).abs().max(axis=1)
        result.append(rows)
    frame = pd.concat(result)[['boundary','venue','target_s','start_s','end_s','status','ok','v',
          'total_minus_volume','buy_minus_last','sell_minus_last','max_price_revision']]
    write(frame,out)
    print(frame.drop(columns=['v','start_s']).round(5).to_string(index=False))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    run(p.parse_args().output)
