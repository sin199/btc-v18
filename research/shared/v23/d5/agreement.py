"""Diagnostic only. Select the one subset specified in AGREEMENT.md."""
import argparse
import json
from pathlib import Path
from d5_model import HORIZONS, STEP, D, np, pd
from metrics import describe, paired_intervals


def agreement(g):
    return (g.strong & (g.d1==g.d5)).to_numpy(dtype=bool)


def score(data, period, block):
    rows = []
    for h in HORIZONS:
        g = data[data.h==h].reset_index(drop=True)
        days = (g.t-STEP)//(D*STEP)
        select = agreement(g)
        separate = ((g.t-g.t.iat[0]) % (h*60_000) == 0).to_numpy()
        for label, mask in [('agree', select),('other',~select),
                            ('separate_agree',select & separate)]:
            row = dict(period=period,h=h,group=label,**describe(g,mask))
            if label=='agree':
                if row['changes'] or row['fixed'] or row['broken']:
                    raise ValueError('directions must coincide')
                # Preserve the same block draws for both comparisons.
                row.update(paired_intervals(g,mask,days,block))
                swap = g.rename(columns={'d5':'d1','d1':'d5'})
                rev = paired_intervals(swap,mask,days,block)
                for bound in ['lo','hi']:
                    row['vs_all_d1_'+bound] = rev.get('vs_all_'+bound, np.nan)
                row['vs_all_d1'] = row['rate']-(g.d1==g.actual).mean()
                row['vs_all_d5'] = row['rate']-(g.d5==g.actual).mean()
            rows.append(row)
    return rows


def run(folder):
    results = []
    for period, block in [('archive',7), ('recent',2)]:
        results.extend(score(pd.read_csv(folder/f'{period}.csv.gz'),period,block))
    table = pd.DataFrame(results)
    table.to_csv(folder/'agreement.csv',index=False,float_format='%.9f',mode='x')
    votes = table[table.group=='agree'].copy()
    votes['pass'] = (votes.coverage>=.1) & (votes.vs_all_d1>0) & (votes.vs_all_d5>0)
    flags = votes.groupby('h')['pass'].all()
    print(votes[['period','h','n','d1','fade','coverage','rate','vs_all_d1','vs_all_d5','pass']].to_string(index=False))
    print('highlight', flags.tolist())
    return flags.tolist()


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('folder',type=Path)
    run(p.parse_args().folder)
