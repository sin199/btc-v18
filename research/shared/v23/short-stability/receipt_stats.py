"""Fixed summary and paired-draw formulas from dual-clock, without its experiment paths."""
from models import pd,np,day0
COUNT = 'right flat unavailable long short trend5 fade5 trend60 late_entry late_exit fund_event'.split()
MEAN = 'gross fund net stress'.split()
KEEP = 'year day t j side route delay receipt entry_ms entry_px exit_ms exit_px'.split()+COUNT+MEAN


def summary(a):
    return dict(n=len(a),**{key:int(a[key].sum()) for key in COUNT},
                accuracy=a.right.mean(),**{key:a[key].mean() for key in MEAN})


def intervals(a,b,weights):
    def draws(x):
        w = (x.day-day0('2024-09-17'))//7
        cols = [np.ones(len(x)),x.right,x.fade5]
        counts = np.array([np.bincount(w,weights=y,minlength=104) for y in cols])
        n,good,fade = counts@weights.T
        assert min(n)>0
        return good/n,fade/n
    p,ref = draws(a)
    old,_ = draws(b)
    out = {}
    for label,obs,sim in [('accuracy',a.right.mean(),p),
                          ('vs_fade',a.right.mean()-a.fade5.mean(),p-ref),
                          ('vs_price',a.right.mean()-b.right.mean(),p-old)]:
        out[label] = obs
        out[label+'_lo'],out[label+'_hi'] = np.quantile(sim,[.025,.975])
    return out
