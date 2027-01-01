"""Independent state, clock and issue parity without expiry labels."""
from prepare import HERE, FLOW, load, INTERVALS, D, STEP, np, pd
from verify_state import reference


def check():
    votes=pd.read_csv(HERE/'locked.csv.gz')
    events=pd.read_csv(HERE/'events.csv.gz')
    old=pd.read_csv(FLOW/'votes.csv.gz',usecols=['period','venue','h','t','g2'])
    assert len(votes)==181176 and not votes.duplicated(['venue','t','h']).any()
    assert (votes.g2.abs()==votes.t9.abs()).all()
    assert (votes.w==votes.g2.where(votes.t9==votes.g2,0)).all()
    assert (votes.t9==np.where(votes.state*votes.g2<0,votes.state,votes.g2)).all()
    idx=['period','venue','t','h']
    pd.testing.assert_series_equal(old.set_index(idx).g2.sort_index(),
         votes[votes.period!='extra'].set_index(idx).g2.sort_index())
    seen=0
    for venue in ('bn','okx'):
        for period in (*INTERVALS,'prior','year'):
            b=load(venue,period)
            group=votes[(votes.venue==venue)&(votes.period==period)]
            if period in INTERVALS:
                a=b.t.searchsorted(group.t.min())-D
                z=b.t.searchsorted(group.t.max(),side='right')
                b=b.iloc[a:z].reset_index(drop=True)
            state=reference(b)
            seen+=len(b)
            if len(group):
                for h in (30,45,60):
                    tab=group[group.h==h]
                    np.testing.assert_array_equal(b.t[D:],tab.t)
                    np.testing.assert_array_equal(state[D:],tab.state)
            # Validate every event's direction and every nonzero state has
            # evidence whose original expiry and pivot still permit it.
            log=events[(events.venue==venue)&(events.period==period)]
            loc=b.t.searchsorted(log.start)
            np.testing.assert_array_equal(b.t.iloc[loc],log.start)
            np.testing.assert_array_equal(state[loc],log.side)
            np.testing.assert_array_equal(log.end-log.start,12*STEP)
            np.testing.assert_array_equal(log.trigger,(log['to']*10+log['pivot']*10)/20)
            hot=np.flatnonzero(state!=0)
            ix=loc.searchsorted(hot,side='right')-1
            assert (ix>=0).all()
            np.testing.assert_array_equal(state[hot],log.side.to_numpy()[ix])
            assert np.all(hot-loc[ix]<12)
            assert np.all(state[hot]*(b.close.to_numpy()[hot]-log['pivot'].to_numpy()[ix])>0)
            if len(group):
                start=np.zeros(len(b),dtype=np.int64)
                start[hot]=log.start.to_numpy()[ix]
                np.testing.assert_array_equal(start[D:],tab.started)
    print('Checked',seen,'state rows,',len(events),'events,',len(votes),'horizon votes')


if __name__=='__main__':
    check()
