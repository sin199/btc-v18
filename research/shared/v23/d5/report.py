"""Build the offline, self-contained comparison page from audited tables."""
import argparse
import csv
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent


def rows(path):
    with path.open(encoding='utf-8',newline='') as f:
        return list(csv.DictReader(f))


def comparisons(folder):
    data = {}
    for venue in ('okx','bn'):
        source = folder/venue
        stats = rows(source/'summary.csv')+rows(source/'agreement.csv')
        data[venue] = {}
        for horizon in ('30','45','60'):
            group = {}
            for r in stats:
                if r['h']!=horizon or r['group'] not in ('all','strong','separate','agree'):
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
            data[venue][horizon] = group
    return data


def build(destination):
    data = comparisons(BASE/'results')
    text = (BASE/'report.html').read_text(encoding='utf-8')
    if text.count('/*TABLES*/')!=1:
        raise ValueError('invalid template')
    with destination.open('x',encoding='utf-8') as f:
        f.write(text.replace('/*TABLES*/',json.dumps(data,allow_nan=False,separators=(',',':'))))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('destination',type=Path)
    build(p.parse_args().destination)
