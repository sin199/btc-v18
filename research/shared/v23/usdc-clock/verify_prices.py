"""Audit each delayed decision using UTC minute lookups and direct settlement at the next funding slot."""
from clock_usdc import HERE,OLD,check,read,np,pd,sys,Path,MIN,BEGIN
from reach_data import market
from audit_approach import prior

SLOT = 8*60*MIN


def pricing(rows,m,base,cash,good=None,v=None):
    maxerr = 0
    for r in rows.itertuples():
        at = (r.t-base)//MIN
        j = at//5-1
        assert at%5==0 and j==r.j
        missing = not (v[j] if good is None else all(good[j:j+13]))
        assert missing==r.missing
        if missing:
            assert not (r.p or r.end or r.right or r.sustained or r.first_right or r.certain)
            assert np.isnan([r.gross,r.fund,r.net,r.stress]).all()
            continue
        start = r.t+r.delay*1000
        i = (start-base)//MIN
        assert start%MIN!=0
        p = int(m[i+1,0])
        moves = m[i+1:i+31].astype(np.int64)
        end = int(moves[14,3])
        assert (p,end)==(r.p,r.end)
        favorable = (moves[:,3]-p)*r.side>0
        assert (r.hit5,r.right,r.hit30,r.flat,r.sustained)==(
            favorable[4],favorable[14],favorable[29],p==end,favorable[14] and sum(favorable)>15)
        hit = 'quiet'
        for _,hi,lo,*_ in moves:
            up = hi>=(p*501+499)//500
            down = lo<=p*499//500
            if up or down:
                hit = 'dual' if up and down else ('first_right' if up==(r.side==1) else 'first_wrong')
                break
        for key in ('first_right','first_wrong','dual','quiet'):
            assert getattr(r,key)==(key==hit)
        x,y = m[i,1:3],m[i+15,1:3]
        assert (r.entry_hi,r.entry_lo,r.exit_hi,r.exit_lo)==(*x,*y)
        corners = [r.side*(int(b)-int(a)) for a in x for b in y]
        assert (r.certain,r.opposite,r.possible,r.ambiguous)==(
            min(corners)>0,max(corners)<0,max(corners)>0,min(corners)<=0<=max(corners))
        assert r.long==(end>p) and r.short==(end<p)
        for dt in (5,60):
            available = good is None or good[(at-dt)//5]
            trend = 1 if m[at-dt,0]<=m[at-1,3] else -1
            assert getattr(r,'bad_prior'+str(dt))==(not available)
            assert getattr(r,'trend'+str(dt))==(available and trend*(end-p)>0)
            if dt==5:
                assert r.fade==(available and trend*(end-p)<0)
        t0 = base+(i+1)*MIN
        event = (t0//SLOT+1)*SLOT
        assert (event<=t0+15*MIN)==r.fund_event
        cost = cash[event] if r.fund_event else 0
        gross = r.side*(end/p-1)*1e4
        paid = r.side*cost/(p/1e4)*1e4
        maxerr = max(maxerr,abs(gross-r.gross),abs(paid-r.fund),
                     abs(gross-paid-7*(1+end/p)-r.net),abs(gross-paid-15*(1+end/p)-r.stress))
    assert maxerr<1e-8
    return dict(rows=len(rows),missing=sum(rows.missing),funded=sum(rows.fund_event),
                right=sum(rows.right),max_error_bp=maxerr)


def run(out):
    check('DATA','LOCK','GRADE','RESULTS')
    q = read(HERE/'locked/calls.csv.gz')
    ledger = read(HERE/'graded/ledger.csv.gz')
    for d in (15,89):
        def ordered(x):
            return x[q.columns].sort_values(['clock','t']).reset_index(drop=True)
        pd.testing.assert_frame_equal(ordered(q),ordered(ledger[ledger.delay==d]),check_exact=True)
    assert len(ledger)==len(q)*2
    data = np.load(HERE/'data/bars.npz')
    m,good = data['one'],data['good']
    cash = {}
    for r in read(HERE/'data/funding.csv').itertuples():
        at = ((r.calc_time+500)//1000)*1000
        if at>BEGIN:
            mark = m[(at-BEGIN)//MIN-1,3]/1e4 if pd.isna(r.mark) else r.mark
            cash[at] = mark*r.last_funding_rate
    stats = []
    for clock,g in ledger[ledger.clock!='reference'].groupby('clock'):
        stats.append(dict(clock=clock,period='all',**pricing(g,m,BEGIN,cash,good=good)))
    for period,year in zip(['first','second','recent','extra'],[2024,2025,2026,1222]):
        bars,m,v,_ = market('bn',year)
        if year!=1222:
            flows = prior.cash('bn',year,bars)
        else:
            flows = {}
            for folder in ['receipt-extension','delay-attribution']:
                for r in read(HERE.parent/folder/'data/funding.csv').query("venue=='bn'").itertuples():
                    assert np.isfinite(r.mark) and r.mark>0
                    flows[r.stamp] = r.mark*r.rate
        g = ledger[(ledger.clock=='reference')&(ledger.period==period)]
        stats.append(dict(clock='reference',period=period,
                          **pricing(g,m,bars.t.iat[0]-300000,flows,v=v)))
    frame = pd.DataFrame(stats)
    assert frame.rows.sum()==len(ledger)
    print(frame.to_string(index=False))
    frame.to_csv(out/'pricing.csv',index=False)


if __name__=='__main__':
    run(Path(sys.argv[1]))
