"""Attribute the existing change in hits to start vs end prints. No new selections."""
from pathlib import Path
import csv
import sys
from collections import Counter, defaultdict
# Several upstream folders also contain latency.py and alter sys.path.
ROOT = Path(__file__).resolve().parent
WINDOWS = {'spring':[2023], 'main':[2024,2025], 'first':[2024], 'second':[2025],
           'recent':[2026], 'tail':[1222]}


def read(name):
    with (ROOT/name).open(newline='') as f:
        return list(csv.DictReader(f))


def bit(x):
    return {'True': 1, 'False': 0}[x]


def bridge(side, a0, a1, b0, b1):
    # Hold the end fixed when changing the start, then reverse the order.
    h00, h10, h01, h11 = (int(side * (y-x) > 0)
                          for x,y in ((a0,a1),(b0,a1),(a0,b1),(b0,b1)))
    return Counter(n=1, at15=h00, at89=h11, start89_end15=h10, start15_end89=h01,
                   both=h00*h11, only15=h00*(1-h11), only89=h11*(1-h00),
                   neither=(1-h00)*(1-h11), net=h11-h00,
                   start_change=(h10-h00+h11-h01)/2, end_change=(h01-h00+h11-h10)/2)


def paired(file, method):
    pairs = defaultdict(dict)
    for row in read(file+'/ledger.csv'):
        t,d = int(row['t']),int(row['delay'])
        assert d in (15,89) and d not in pairs[t]
        assert not bit(row['unavailable'])
        for name,wait in (('entry',0), ('exit',900000)):
            due = t + d*1000 + wait
            when = int(row[name+'_ms'])
            assert due <= when <= due+5000 and due//60000 == when//60000
        pairs[t][d] = row
    tab = defaultdict(Counter)
    for rows in pairs.values():
        a,b = rows[15],rows[89]
        assert all(a[k]==b[k] for k in ('year','side',method,'m0','j'))
        new,old = bit(a[method]),bit(a['m0'])
        assert new or old
        year,side = int(a['year']),int(a['side'])
        delta = bridge(side,*(int(r[p+'_px']) for r in (a,b) for p in ('entry','exit')))
        assert (bit(a['right']),bit(b['right'])) == (delta['at15'],delta['at89'])
        assert delta['net'] == delta['start_change'] + delta['end_change']
        for period,years in WINDOWS.items():
            if year not in years:
                continue
            for s in (0,side):
                groups = ['common' if new and old else 'added' if new else 'lost']
                if new:
                    groups.append('all')
                if old:
                    groups.append('price20')
                for group in groups:
                    tab[period,s,group].update(delta)
    zero = {k:0 for k in bridge(1,1,1,1,1)}
    for period in WINDOWS:
        if (period,0,'all') not in tab:
            assert method=='blend' and period=='spring'
            continue
        for s in (0,1,-1):
            for group,apart in [('all','added'),('price20','lost')]:
                assert all(tab[period,s,group][k] == tab[period,s,'common'][k]+tab[period,s,apart][k]
                           for k in zero)
            for g in ('all','price20','common','added','lost'):
                item = tab[period,s,g]
                assert item['net'] == item['only89']-item['only15']
                yield dict(method=method,period=period,side=s,group=g,**{**zero,**item})


def admissions():
    table = defaultdict(Counter)
    for r in read('bars/followup.csv'):
        allow,helpful = bit(r['allowed']),bit(r['helpful'])
        assert helpful == (float(r['delta']) < 0)
        assert bit(r['false_allow']) == allow*(1-helpful)
        assert bit(r['missed']) == (1-allow)*helpful
        for period,years in WINDOWS.items():
            if int(r['year']) not in years:
                continue
            for feature in ('all',r['feature']):
                key = r['venue'],int(r['side']),period,feature
                table[key].update(n=1,allowed=allow,helped=allow*helpful,
                                  false_allow=allow*(1-helpful),missed=(1-allow)*helpful,
                                  correctly_skipped=(1-allow)*(1-helpful))
    for (venue,side,period,feature),counts in sorted(table.items()):
        assert counts['n']==counts['allowed']+counts['missed']+counts['correctly_skipped']
        yield dict(venue=venue,side=side,period=period,feature=feature,**counts)


def write(path,rows):
    with path.open('x',newline='') as f:
        w = csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def main(out):
    out.mkdir()
    rows = list(paired('results','gate'))+list(paired('supplemental','blend'))
    latency = read('latency.csv')
    for a,b in zip((r for r in rows if r['group'] != 'common'),latency,strict=True):
        assert int(b['unavailable'])==0 and all(str(a[k])==b[k] for k in b if k!='unavailable')
    write(out/'endpoints.csv',rows)
    write(out/'admissions.csv',list(admissions()))


if __name__=='__main__':
    main(Path(sys.argv[1]))
