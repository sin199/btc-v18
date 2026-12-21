"""Confirm on the next closed candle using the frozen V23 and A1 heads."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ADVANCE = HERE.parent / 'advance'
sys.path.insert(0, str(ADVANCE))
from cadence import data, rate, inputs, clocks, check, np, pd, STEP
from model import HISTORY, digest

RULES = ('first', 'wait', 'refresh', 'same', 'double', 'price')


def anchors():
    check('FREQUENCY.sha256')
    frame = pd.read_csv(ADVANCE/'frequency/results/ledger.csv', float_precision='round_trip')
    return frame[frame.original].copy()


def lock(year, venue):
    check('PRIOR_LOCK.sha256' if year==2024 else 'FROZEN.sha256')
    folder = (ADVANCE/'prior' if year==2024 else ADVANCE)/'locked'
    file = folder/f'{venue}{year}.json'
    assert digest(file)==json.loads((folder/'lock.json').read_text())[file.name]
    return json.loads(file.read_text())


def decisions(model, bars, initial):
    j = initial.i.to_numpy()+1
    assert np.array_equal(bars.t.values[j],initial.t+STEP)
    fields = inputs(bars)
    use = fields.iloc[j].notna().all(axis=1).to_numpy()
    time_features = clocks(bars,fields)
    rows = initial[['year','venue','i','t','side']].rename(columns={'side':'first'}).copy()
    rows['confirm_t'] = bars.t.values[j]
    rows['ready'] = use
    for name,feat in [('V23',fields),('A1',time_features)]:
        raw = np.full((len(j),2), np.nan)
        if use.any():
            raw[use] = rate(model[name],feat.iloc[j[use]])
        rows[name+'_up'],rows[name+'_down'] = raw.T
    score = rows[['V23_up','V23_down']].values / model['V23']['cuts']
    phase = rows[['A1_up','A1_down']].values / model['A1']['cuts']
    refresh = np.zeros(len(j), dtype=int)
    refresh[use] = np.sign(score[use,0]-score[use,1]).astype(int)
    rows['wait'] = np.where(use,rows['first'],0)
    rows['refresh'] = refresh
    rows['same'] = np.where(refresh==rows.wait, rows.wait,0)
    again = (phase.max(axis=1)>=1) & (phase[:,0]!=phase[:,1])
    rows['double'] = np.where(again,rows.same,0)
    change = 1e4*rows['first'].to_numpy()*(bars.close.values[j]/bars.close.values[j-1]-1)
    rows['move_bp'] = change
    rows['price'] = np.where(use & (change>0) & (change<=15+1e-9), rows['first'],0)
    return rows


def verify_inputs():
    import subprocess
    subprocess.run(['sha256sum','--quiet','-c','INPUTS.sha256'], cwd=HERE, check=True)


def run(out):
    verify_inputs()
    tape = anchors()
    rows = []
    for (year,venue),group in tape.groupby(['year','venue']):
        bars = data(year,venue)
        rec = lock(year,venue)
        # Check a fixed sample against individual prefixes with only required warmup.
        narrow = bars.iloc[:group.i.max()+2]
        batch = decisions(rec, narrow, group)
        for p in range(0,len(group),max(1,len(group)//12)):
            one = group.iloc[[p]].copy()
            index = int(one.i.iat[0])
            short = bars.iloc[index+1-HISTORY:index+2].reset_index(drop=True)
            one['i'] = HISTORY-1
            truncated = decisions(rec,short,one)
            pd.testing.assert_frame_equal(batch.iloc[[p]].drop(columns='i'),
                                          truncated.drop(columns='i'),check_exact=True)
        rows.append(batch)
    output = pd.concat(rows,ignore_index=True)
    assert len(output)==1070
    out.mkdir(parents=True,exist_ok=False)
    output.to_csv(out/'calls.csv',index=False)
    print(output.groupby(['year','venue'])[list(RULES)].agg(lambda x:x.ne(0).sum()))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    run(p.parse_args().out)
