"""Additional diagnostic. Cap the scheduled arm on the prefix count of live triggers."""
from predict import H,pd,sys,Path
if not __debug__:
    raise RuntimeError('Assertions required')
frame = pd.read_csv(H/'frozen/calls.csv',float_precision='round_trip')
pieces = []
for _,g in frame.groupby(['venue','start']):
    earned = set(g[g.policy=='Clock1'].i)
    allowed,used = 0,[]
    scheduled = set(g[g.policy=="Week"].i)
    for i in sorted(earned|scheduled):
        allowed += int(i in earned)
        if i in scheduled and allowed:
            used.append(i)
            allowed -= 1
    assert len(used)<=len(earned)
    pieces.append(g[(g.policy=='Week')&g.i.isin(used)].assign(policy='WeekCap'))
with Path(sys.argv[1]).open('x') as f:
    pd.concat(pieces).to_csv(f,index=False)
