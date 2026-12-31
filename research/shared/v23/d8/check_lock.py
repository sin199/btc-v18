"""Run before scoring: validate clocks, immutable votes, no peeking and G2 parity."""
from predict import (HERE, H, CAL, D, END, STEP, TRAIN, INCIDENT, tape_for,
                     infer, fit_base, ev, json, pd, np, guard)
import subprocess
import sys


def check(path):
    df = pd.read_csv(path/'locked.csv.gz')
    assert set(df.period)=={'90d','dec','incident'} and len(df)==(25908+3156+277)*6
    assert df[['g2','r','d8','m']].isin((-1,0,1)).all().all()
    assert ((df.g2==df.m)|(df.m==0)).all() and (df.g2.abs()==df.r.abs()).all()
    assert (df.g2.abs()==df.d8.abs()).all()
    assert (df.g2==np.where(df.g2==0,0,df.l1)).all()
    assert (df.margin.isna()==(df.g2==0)).all()
    assert (df.d8==np.where(df.margin<0,-df.g2,df.g2)).all()
    refs = pd.read_csv(HERE.parent/'d6'/'G2.csv').query("sample=='all'").set_index(['period','venue','minutes'])
    incident = pd.read_csv(INCIDENT/'votes.csv').set_index(['venue','h','t']).sort_index()
    for venue in ('bn','okx'):
        w = json.loads((path/(venue+'.json')).read_text())
        assert w['base_through']==ev.d1.START+TRAIN*STEP
        for head in w['heads']:
            assert head['first_t']>=w['base_through']+3600000
            assert head['last_label']<=(ev.d1.START+CAL*STEP)-3600000
        for period in ('90d','dec','incident'):
            tape, start = tape_for(venue,period)
            sub = df[(df.venue==venue)&(df.period==period)]
            for h in (30,45,60):
                g = sub[sub.h==h]
                np.testing.assert_array_equal(g.t, tape.t[start:-H])
                np.testing.assert_allclose(g.close, tape.close[start:-H], atol=1e-9,rtol=0)
                np.testing.assert_array_equal(g.m, guard(g.t,g.g2,g.close,g.limit_bp,h))
                if period=='incident':
                    ref=incident.loc[(venue,h),:].sort_index()
                    np.testing.assert_array_equal(g.g2,ref.loc[g.t,'g2'])
                else:
                    ref=refs.loc[('90d' if period=='90d' else 'dec18-28',venue,h)]
                    assert (len(g),g.t.iat[0],g.t.iat[-1],(g.g2!=0).sum(),(g.g2<0).sum()) == (
                        ref.n,ref.first_t,ref.last_t,ref.g2_calls,ref.g2_down)
        # Recalculate with no data after successive cuts, including the incident.
        b, start = tape_for(venue,'incident')
        models = fit_base(venue, END)
        for k in (1,13,51,249,277):
            short = b.iloc[start-D:start+k].reset_index(drop=True)
            for result in infer(venue,short,models,w,'incident'):
                truth = sub[sub.h==result.h.iat[0]].iloc[:k].reset_index(drop=True)
                pd.testing.assert_frame_equal(truth,result,check_dtype=False,atol=1e-9,rtol=0)
        try:
            list(infer(venue,short.drop(10).reset_index(drop=True),models,w,'incident'))
        except ValueError:
            pass
        else:
            raise AssertionError('clock gap was accepted')
    print('D8 clocks, vote masks, prefix consistency, G2 parity and gap rejection passed')


if __name__=='__main__':
    from pathlib import Path
    subprocess.run([sys.executable,'-B',str(HERE/'guard.py')],check=True)
    check(Path(sys.argv[1]) if len(sys.argv)>1 else HERE)
