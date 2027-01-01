"""Earlier replication per SIDE.md. Emit votes and event times before any scoring."""
import argparse
from pathlib import Path
from prepare import archive, D, fit_base, base_votes, HORIZONS, np, pd, scan
from predict import TRAIN, CAL
from verify_state import reference


def run(out):
    frames = []
    assert TRAIN == 215*D and CAL == TRAIN+60*D
    for v in ('bn', 'okx'):
        heads = fit_base(v, TRAIN)
        b = archive(v, CAL)
        sub = b.iloc[TRAIN-D:-13].reset_index(drop=True)
        g2 = base_votes(v, sub, heads)[0]
        times = sub.t.iloc[D+12:].to_numpy()
        votes = pd.DataFrame(g2[12:], index=times, columns=HORIZONS)
        tape, result = scan(v, b, votes)
        a = np.array(result['locked'], dtype=np.int64)
        assert a.shape == (17255, 12)
        np.testing.assert_array_equal(a[:, 0], b.t.iloc[TRAIN+12:CAL-13])
        np.testing.assert_array_equal(a[:, 3::3], votes)
        np.testing.assert_array_equal(a[:, 2], reference(tape)[D:])
        t, started, state = a[:, :3].T
        for j, h in enumerate(HORIZONS):
            old, new, w = a[:, 3+3*j:6+3*j].T
            np.testing.assert_array_equal(new, np.where(old*state<0, state, old))
            frames.append(pd.DataFrame(dict(period='early', venue=v, t=t, h=h, started=started,
                                            state=state, g2=old, t9=new, w=w)))
    locked = pd.concat(frames, ignore_index=True)
    out.mkdir(exist_ok=True, parents=True)
    locked.to_csv(out/'early.csv.gz', index=False, compression={'method':'gzip','mtime':0})
    print(len(locked), 'votes including no-calls, from', pd.to_datetime(t[0], unit='ms', utc=True),
          'to', pd.to_datetime(t[-1], unit='ms', utc=True))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('out', type=Path)
    run(parser.parse_args().out)
