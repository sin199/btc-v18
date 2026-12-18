"""Bundle 515 archived events and their eligible slots. No service or network needed."""
import argparse
import json
from pathlib import Path
import subprocess

from inputs06 import HERE,T,F,D,KEYS,bars,read_csv,checks,ind,np,pd

WHY = ['hit','below','cooldown','opposite','no_window','missing','tie','used']


def main(dest):
    if dest.exists():
        raise FileExistsError(dest)
    checks()
    subprocess.run(['sha256sum','--quiet','-c','TIMING.sha256'],cwd=HERE,check=True)
    def load(name):
        z = read_csv(HERE/'timing'/name)
        return z[z.phase=='main']
    why = load('why.csv')
    decisions = load('decisions.csv.gz')
    events = load('events.csv.gz')
    data = dict(start=T,rows={})
    for k in KEYS:
        grid = decisions[decisions.venue==k].set_index('i')
        labels = why[why.venue==k].set_index(['e','minutes','method'])
        aligned = events[events.venue==k].set_index(['e','method'])
        b = bars(k)
        rows = []
        for e,(d,first,*_,ok) in ind.events(b):
            if not 275*D+12<=e<365*D:
                continue
            reasons = []
            matched = []
            for m in ['Neutral','Daily98']:
                r = aligned.loc[(e,m)]
                matched.append(int(r.i) if r.hit else -1)
                for lead in (0,10):
                    why_now = labels.loc[(e,lead,m)]
                    assert why_now.windows==sum(ok+lead//5<=first)
                    assert why_now.observed==sum((ok+lead//5<=first)&np.isin(ok,grid.index))
                    assert (why_now.reason=='hit')==(r.early if lead else r.hit)
                    reasons.append(WHY.index(why_now.reason))
            cells = []
            for i in ok:
                if i not in grid.index:
                    cells.append([i])
                else:
                    r = grid.loc[i]
                    cells.append([i,r.score*2048,r.cut*2048,r.daily*2048,r.choice,r.Neutral,r.Daily98])
            move = 100*(b[e,4]/b[e-12,4]-1)
            rows.append(dict(e=e,first=first,move=round(move,3),why=reasons,matched=matched,cells=cells))
        assert len(rows)*4==len(labels)
        data['rows'][k] = rows
    raw = json.dumps(data,ensure_ascii=False,separators=(',',':'),allow_nan=False,default=int)
    template = (HERE/'template.html').read_text()
    assert template.count('W06_DATA')==1
    dest.write_text(template.replace('W06_DATA',raw))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    main(p.parse_args().output)
