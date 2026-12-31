"""Clock checks, lag mutations, missing-flow behavior and vote parity."""
from model_f8 import (HERE, np, pd, D, STEP, HORIZONS, base, recent, design)
import json


def run():
    data=pd.read_csv(HERE/'votes.csv.gz')
    assert len(data)==6*(25896+4169) and not data.duplicated(['venue','h','t']).any()
    assert data[['g2','f0','f1','f8']].isin((-1,0,1)).all().all()
    assert data[['f0','f1','f8']].abs().eq(data.g2.abs(),axis=0).all().all()
    score = data.flow.fillna(data.px)
    np.testing.assert_array_equal(data.flow_ok,data.flow.notna())
    np.testing.assert_array_equal(data.strong,score.abs()>=data.cut)
    np.testing.assert_array_equal(data.f8,np.where(data.strong,data.f1,data.g2))
    for key,side in [(score,data.f1),(data.px,data.f0)]:
        np.testing.assert_array_equal(side,np.where((key==0)|(data.g2==0),data.g2,np.sign(key)))
    for venue in ('bn','okx'):
        b=recent(venue)
        a,f=design(b)
        for k in (D+1,2550,3892,4456):
            prefix=b.iloc[:k].copy()
            prefix.loc[k-1,'buy']=np.nan
            prefix.loc[k-1,'index']*=1.1
            prefix.loc[k-1,'mark']*=.9
            for x,y in zip(design(prefix),(a,f),strict=True):
                pd.testing.assert_frame_equal(x,y.iloc[:k],check_exact=True)
        z=b.copy()
        z.loc[4200,'buy']=np.nan
        a2,f2=design(z)
        pd.testing.assert_frame_equal(a,a2)
        assert f2.iloc[4201:4249].isna().any(axis=1).all()
        assert f.iloc[4250].equals(f2.iloc[4250])
        try:
            design(b.drop(411).reset_index(drop=True))
        except ValueError:
            pass
        else:
            raise AssertionError('gap accepted')
        w=json.loads((HERE/(venue+'.json')).read_text())
        prior=pd.read_csv(base.INCIDENT/'votes.csv').query('venue==@venue')
        for h,model in zip(HORIZONS,w['heads'],strict=True):
            sub=data.query('venue==@venue and period=="recent" and h==@h')
            np.testing.assert_array_equal(sub.t,b.t.iloc[D:-13])
            common=sub.merge(prior.query('h==@h'),on='t',validate='1:1')
            assert len(common)==276
            np.testing.assert_array_equal(common.g2_x,common.g2_y)
            assert model['last_label']+3600000<=model['first_cal']
            for period in ['90d','recent']:
                g=data.query('venue==@venue and period==@period and h==@h')
                assert g.t.min()>=model['last_cal']+3600000
                assert (g.t.diff().iloc[1:]==STEP).all()
                c0,c1=(m['cut'] for m in model['heads'])
                np.testing.assert_allclose(g.cut,np.where(g.flow_ok,c1,c0),rtol=0,atol=1e-12)
    print('lagged inputs, pre-T prefix parity, G2, fallback, coverage, clocks and gaps passed')


if __name__=='__main__':
    run()
