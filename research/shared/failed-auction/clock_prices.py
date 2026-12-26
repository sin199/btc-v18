"""FA06. First bracketed constituent print at each of four fixed delay clocks."""
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd

from anchor import CUT
from events import ZIP
from market import MIN, ROOT, START, read
from prints import Tape
from receipt import locate
from reconcile import Individual

CLOCKS = (15, 45, 75, 89)


class Earlier(Tape):
    """Read only the requested minutes from the 487 additional archive days."""
    def __init__(self, folder):
        self.folder = folder
        self.index = pd.read_csv(ROOT / 'clock_sources.csv').set_index('day')
        assert len(self.index) == 487 and self.index.index.is_unique


def evidence(times, earlier, recent, perp):
    requests = sorted(t + d*1000 + span*MIN for t in times for d in CLOCKS for span in (0, 30))
    assert len(requests) == len(set(requests)) == len(times)*8
    out = []
    for due in requests:
        minute = due - due % MIN
        tape = recent if minute >= CUT else earlier
        ticks = tape.minute(minute)
        bar = perp[(minute-START)//MIN]
        assert bar[0] == minute
        high, low = np.rint(100 * bar[2:4]).astype('int64') if bar[5] > 0 else (-1, -1)
        record = locate(ticks, due, high, low)
        out.append(record)
    proof = pd.DataFrame(out).set_index('due')
    # All previously published adjacent prices must agree, including failures.
    previous = pd.read_csv(ROOT/'raw_result/neighbors.csv.gz').set_index('due')
    common = sorted(t+d*1000+h*MIN for t in times if t>=CUT for d in (15,89) for h in (0,30))
    assert len(common) == 357*4
    pd.testing.assert_frame_equal(proof.loc[common],previous.loc[common])
    return proof


def ledger(signal, proof, mark, funding):
    records = []
    for delay in CLOCKS:
        entry_time = signal.t.values + delay*1000
        a = proof.loc[entry_time].reset_index()
        b = proof.loc[entry_time+30*MIN].reset_index()
        x = a.cents.where(a.reason == 'ok')
        y = b.cents.where(b.reason == 'ok')
        known = x.notna() & y.notna()
        assert ((a.ms[known] <= a.due[known]+5000) & (b.ms[known] <= b.due[known]+5000)).all()
        fee = np.where(known, 0., np.nan)
        paid = np.zeros(len(a),int)
        start = np.searchsorted(funding[:,0],a.ms,side='right')
        end = np.searchsorted(funding[:,0],b.ms,side='right')
        pay = known & (end > start)
        loc = start[pay]
        assert np.all((end-start)[pay] == 1)
        assert np.array_equal(mark[loc*480-1,0]+MIN,funding[loc,0])
        fee[pay] = funding[loc,1] * mark[loc*480-1,1]*1.e6/x[pay]
        paid[pay] = 1
        side = signal.side
        change = side*(y-x)
        realized = change*1.e4/x
        round_trip = (x+y)/x
        records.append(pd.DataFrame(dict(
            t=signal.t,side=side,clock=delay,entry_cents=x,exit_cents=y,
            entry_ms=a.ms.where(a.reason=='ok'),exit_ms=b.ms.where(b.reason=='ok'),
            issue_in=a.reason,issue_out=b.reason,known=known.astype(int),
            direction=np.sign(y-x).fillna(0).astype(int),right=(change>0).astype(int),
            five=(2000*change>=x).astype(int),flat=(change==0).astype(int),gross=realized,
            paid=paid,fund=fee,net=realized-side*fee-7*round_trip,
            stress=realized-side*fee-15*round_trip)))
    out = pd.concat(records,ignore_index=True)
    assert out.loc[out.known==0,['right','five','paid','flat']].sum().sum()==0
    return out


def compare_published(y):
    ref = pd.read_csv(ROOT/'raw_result/arrival.csv.gz').set_index(['t','delay'])
    z = y.loc[(y.t>=CUT)&y.clock.isin([15,89])].copy()
    assert len(z)==714
    p = ref.reindex(pd.MultiIndex.from_arrays([z.t,z.clock])).reset_index()
    assert p.sign.notna().all()
    np.testing.assert_array_equal(p.sign,z.direction)
    np.testing.assert_array_equal(p.paid,z.paid)
    np.testing.assert_allclose(p.fund,z.fund,rtol=0,atol=1e-9,equal_nan=True)
    np.testing.assert_allclose(p.gross.to_numpy()*z.side,z.gross,rtol=0,atol=1e-8,equal_nan=True)
    for col in ('entry','exit'):
        np.testing.assert_allclose(p[col]*100,z[col+'_cents'],rtol=0,atol=1e-7,equal_nan=True)


def main(cache, dest):
    for key in ('CLOCKS','CLOCK-REQUEST','CLOCK-DAYS','FILLS','RAW-RESULTS','RECEIVED-LOCK'):
        subprocess.run(['sha256sum','--quiet','-c',key+'.sha256'],cwd=ROOT,check=True)
    calls = pd.read_csv(ROOT/'received.csv',usecols=['t','side'])
    earlier = Earlier(cache/'clock_fills')
    recent = Individual(cache/'fills')
    evidence_rows = evidence(calls.t,earlier,recent,read(cache/'raw','perp'))
    outcomes = ledger(calls,evidence_rows,read(cache/'raw','mark'),read(cache/'raw','fee'))
    compare_published(outcomes)
    dest.mkdir(exist_ok=False)
    evidence_rows.reset_index().to_csv(dest/'neighbors.csv.gz',index=False,compression=ZIP)
    outcomes.to_csv(dest/'ledger.csv.gz',index=False,compression=ZIP)
    print('proof',evidence_rows.reason.value_counts().to_dict())
    print(outcomes.groupby('clock').known.agg(['size','sum']))


if __name__ == '__main__':
    assert __debug__
    main(*map(Path,sys.argv[1:]))
