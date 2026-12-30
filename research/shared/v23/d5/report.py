"""Build the offline, self-contained comparison page from audited tables."""
import argparse
import csv
import gzip
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent


def rows(path):
    with path.open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f))


def examples(source, horizon, totals):
    """Only historical records already counted in the recent full-sample table."""
    packed = []
    with gzip.open(source/'recent.csv.gz', 'rt', newline='') as f:
        for r in csv.DictReader(f):
            if r['h'] != horizon:
                continue
            t = int(r['t'])
            if not packed:
                first = t
            start, end = float(r['start']), float(r['end'])
            one, five = int(r['d1']), int(r['d5'])
            if (one not in (-1,1) or five not in (-1,1) or r['strong'] not in ('True','False')
                    or t != first+300_000*len(packed) or min(start, end) <= 0
                    or int(r['actual']) != (end>start)-(start>end)):
                raise ValueError('unusable replay row')
            packed.append([start, end, one, five, int(r['strong']=='True')])
    if len(packed) != totals['n']:
        raise ValueError('incomplete recent replay')
    for key,j in (('d1',2),('d5',3)):
        if sum((r[1]-r[0])*r[j]>0 for r in packed) != totals[key]:
            raise ValueError('incorrect replay record totals')
    return dict(first=first, points=packed)


def comparisons(folder):
    data = {}
    phases = rows(folder/'robustness'/'phases.csv')
    for venue in ('okx','bn'):
        source = folder/venue
        stats = rows(source/'summary.csv')+rows(source/'agreement.csv')
        delay = rows(source/'delay.csv') if venue=='okx' else []
        data[venue] = {}
        for horizon in ('30','45','60'):
            group = {}
            for r in stats:
                if r['h']!=horizon or r['group'] not in ('all','strong','separate','agree','separate_agree'):
                    continue
                group.setdefault(r['period'],{})[r['group']] = {
                    key:float(v) for key,v in r.items() if v and key not in ('venue','period','h','group')}
            a, b = (group[k]['all'] for k in ('archive','recent'))
            expected = (104976 if venue=='okx' else 51768)
            if a['n']!=expected or b['n']!=3156:
                raise ValueError('wrong paired denominator')
            for item in group.values():
                for g in item.values():
                    if not (g['d5']-g['d1']==g['fixed']-g['broken'] and
                            g['up']+g['down']+g['flat']==g['n']):
                        raise ValueError('paired count mismatch')
            group['eligible'] = all(item['agree']['coverage']>=.1 and
                  item['agree']['rate']>max(item['all']['rate'],item['all']['reference'])
                  for item in group.values())
            for period in ('recent', 'archive'):
                offsets = [r for r in phases if (r['venue'],r['period'],r['h']) ==
                           (venue,period,horizon)]
                if (len(offsets) != int(horizon)//5 or
                        sum(int(r['n']) for r in offsets) != group[period]['all']['n']):
                    raise ValueError('incorrect phase memberships')
                group[period]['phases'] = [float(r['delta']) for r in offsets]
            group['recent']['examples'] = examples(source,horizon,b)
            for r in delay:
                if r['h']!=horizon or r['group'] not in ('all','agreement_strong'):
                    continue
                item = group[r['period']]
                fields = ('n','after_d1','after_d5','fixed','broken','changed_label')
                row = {k:int(r[k]) for k in fields}
                if row['after_d5']-row['after_d1']!=row['fixed']-row['broken']:
                    raise ValueError('bad shifted pairs')
                if r['group']=='all':
                    if row['n']+float(r['boundary'])+float(r['invalid'])!=item['all']['n']:
                        raise ValueError('shifted count differs')
                    item['delay']=row
                else:
                    item['delay_subset']=row
            data[venue][horizon] = group
    return data


def build(destination, forward=BASE/'results'/'forward'):
    data = comparisons(BASE/'results')
    if forward.is_dir():
        from session_table import display
        for h, record in display(forward).items():
            data['okx'][h]['forward'] = record
    text = (BASE/'report.html').read_text(encoding='utf-8')
    if text.count('/*TABLES*/')!=1:
        raise ValueError('invalid template')
    with destination.open('x',encoding='utf-8') as f:
        f.write(text.replace('/*TABLES*/',json.dumps(data,allow_nan=False,separators=(',',':'))))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('destination',type=Path)
    p.add_argument('--forward', type=Path, default=BASE/'results'/'forward')
    a = p.parse_args()
    build(a.destination, a.forward)
