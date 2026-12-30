"""Read completed, independently audited study outputs. Purely offline."""
import csv
from hashlib import sha256
import json
from pathlib import Path

PAYLOAD = ('comparison.csv', 'publication.csv', 'review.json', 'summary.json', 'trade-pages.jsonl.gz')
FREEZE = '7b916127b23a92d71e71f3f926b034397f7d8d2d3e8c0b2719649664142eea9f'


def require(value, name):
    if not value:
        raise ValueError('invalid completed session: '+name)


def packet(folder):
    folder = Path(folder)
    sums = ''.join(sha256((folder/k).read_bytes()).hexdigest()+'  '+k+'\n' for k in PAYLOAD)
    require((folder/'SHA256SUMS').read_text() == sums, 'file digests')
    meta, stats = [json.loads((folder/name).read_bytes()) for name in ('review.json','summary.json')]
    require(meta['complete'] and meta['slots'] == 240 and meta['batches'] == 48 and
            meta['lock'] == FREEZE and len(meta['last_commit']) == 40, 'plan or batch count')
    require(0 <= meta['early'] <= meta['timed'] <= meta['covered'] == meta['browser']['issues']
            <= 240 and 0 <= meta['github']['confirmed_batches'] <= 48 and
            0 <= meta['github']['confirmed_issues'] <= meta['covered'], 'coverage')
    with (folder/'comparison.csv').open(newline='') as f:
        records = list(csv.DictReader(f))
    with (folder/'publication.csv').open(newline='') as f:
        journal = list(csv.DictReader(f))
    require(len(journal)==240 and len(records)==720 and
            sum(r['status']=='issued' for r in journal)==meta['covered'] and
            sum(r.get('published_early')=='1' for r in journal)==meta['early'], 'publication table')
    require(sum(s['verified'] for s in stats.values()) == meta['browser']['answers'], 'expiry count')
    for j,h in enumerate(('30','45','60')):
        s = stats[h]
        g = s['all']
        require(s['pending'] == s['future'] == 0 and s['issued']+s['missed']==240 and
                g['n'] == s['verified'] == s['issued']-s['missing'] and
                s['issued']==meta['covered'] and 0 < g['n'] <= 240 and
                len(s['interval']) == 2, 'settled observations')
        for i,row in enumerate(records[j::3]):
            require(row['h']==h and int(row['slot'])==i+1 and row['t']==journal[i]['bar']
                    and row['status'] in ('missed','missing','verified'), 'grid')
        browser = meta['browser']['totals'][j]
        require(str(browser['h']) == h and browser['verified']==g['n'] and
                all(browser[k]==g[k] for k in ('d1','d5','fixed','broken','flat','fade')) and
                g['d5'] - g['d1'] == g['fixed'] - g['broken'] and
                g['n']==g['up']+g['down']+g['flat'] and
                g['n']==s['agreement_strong']['n']+s['other']['n'], 'totals')
    return meta, stats, records


def display(folder):
    meta, stats, records = packet(folder)
    result = {}
    for h,day in stats.items():
        pts = []
        subset = dict(n=0, d5=0)
        for row in records:
            if row['h'] != h or row['status']!='verified':
                continue
            a, b = float(row['start']), float(row['end'])
            one, five = int(row['d1']), int(row['d5'])
            require((b>a)-(a>b)==int(row['actual']) and one in (-1,1) and five in (-1,1)
                    and row['strong'] in ('True','False'), 'directions')
            if one == five and row['strong']=='True' and row['separate']=='True':
                subset['n'] += 1
                subset['d5'] += int((b-a)*five>0)
            pts.append([a,b,one,five,int(row['strong']=='True'),int(row['issued']),
                        int(row['end_t']),int(row['early']=='True')])
        g = day['all']
        require(len(pts)==g['n'] and
                sum((r[1]-r[0])*r[2]>0 for r in pts)==g['d1'] and
                sum((r[1]-r[0])*r[3]>0 for r in pts)==g['d5'], 'example counts')
        result[h] = dict(all=dict(g,delta_lo=day['interval'][0],delta_hi=day['interval'][1]),
                         separate=day['separate'], separate_agree=subset,
                         strong=day['strong'], agree=day['agreement_strong'],
                         examples=dict(points=pts), issued=day['issued'], missed=day['missed'],
                         missing=day['missing'], early=meta['early'], post=day.get('post'),
                         id_pages=meta['pages'], wait=meta['max_issue_ms'], age=meta['browser']['maxAge'])
    return result
