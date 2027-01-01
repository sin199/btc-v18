"""Anonymous paired audit, 30 minutes. Standard library only. No model or scoring imports."""
from argparse import ArgumentParser
from csv import DictReader, DictWriter
from decimal import Decimal, getcontext
import gzip
from hashlib import sha256
from pathlib import Path

getcontext().prec = 36
D = Decimal
H, DELAYS = 30, (2, 5)
N = {'early': 17255, '90d': 25896}
VENUES = ('bn', 'okx')


def rows(path):
    with gzip.open(path, 'rt', encoding='utf-8', newline='') as stream:
        for row in DictReader(stream):
            if row['h'] == str(H):
                yield row


def anonymous(path):
    groups = {(era, v): {} for era in N for v in VENUES}
    for r in rows(path):
        book = groups[r['period'], r['venue']]
        t = int(r['t'])
        if t in book or t % 300000:
            raise ValueError('invalid/duplicate vote clock')
        fields = {k:int(r[k]) for k in ['strong','axis','u','v','x','y']}
        if not set(fields.values()) <= {-1,0,1} or fields['strong'] not in (0,1):
            raise ValueError('invalid vote')
        if fields['strong'] and not fields['axis']:
            raise ValueError('axis missing in strong state')
        book[t] = fields
    for (era,venue), book in groups.items():
        if len(book) != N[era] or max(book)-min(book) != 300000*(N[era]-1):
            raise ValueError(f'incomplete votes {era} {venue}')
    return groups


def prices(path, era):
    books = {(v, delay):{} for v in VENUES for delay in DELAYS}
    for r in rows(path):
        delay = int(r['delay'])
        if delay not in DELAYS or r['period'] != era:
            continue
        book = books[r['venue'], delay]
        t = int(r['t'])
        if t in book:
            raise ValueError('duplicate endpoint clock')
        if not r['entry'] or not r['exit_px']:
            book[t] = None
            continue
        if r.get('reason'):
            raise ValueError(f'price has exclusion flag at {t}')
        p, q = D(r['entry']), D(r['exit_px'])
        funding = D(r['fund_bp']) if era == '90d' else D(0)
        if min(p,q) <= 0 or not all(v.is_finite() for v in (p,q,funding)):
            raise ValueError('unusable endpoint')
        # Expanded original-quantity cash flow including the fee/slippage product.
        overhead = D('0.0007')*(p+q)*10000/p
        edge = D('1.00000010')*(q-p)*10000/p - funding
        book[t] = (int(q > p)-int(q < p), edge, overhead)
    return books


def compare(votes, endpoints, era, venue, delay, orig, repl):
    if votes.keys() != endpoints.keys():
        raise ValueError('price clock is not identical to vote clock')
    rec = dict(period=era,venue=venue,h=H,delay=delay,pair=f'{orig}_to_{repl}',slots=len(votes))
    for key in ('old_calls','new_calls','paired','missing','n','ties','old_hits','new_hits',
                'fixed','broken','strong_n','strong_ties','continue_n','continue_old','continue_new',
                'reverse_n','reverse_old','reverse_new'):
        rec[key] = 0
    old_total = new_total = D(0)
    for t in sorted(votes):
        v = votes[t]
        a, b = v[orig], v[repl]
        rec['old_calls'] += int(bool(a))
        rec['new_calls'] += int(bool(b))
        if not a or not b:
            continue
        rec['paired'] += 1
        if endpoints[t] is None:
            rec['missing'] += 1
            continue
        y, edge, overhead = endpoints[t]
        old, new = int(a == y), int(b == y)
        rec['n'] += 1
        rec['ties'] += int(y == 0)
        rec['old_hits'] += old
        rec['new_hits'] += new
        rec['fixed'] += int(new > old)
        rec['broken'] += int(old > new)
        old_total += a*edge - overhead
        new_total += b*edge - overhead
        if not v['strong']:
            continue
        rec['strong_n'] += 1
        if not y:
            rec['strong_ties'] += 1
            continue
        branch = 'continue' if y == v['axis'] else 'reverse'
        rec[branch+'_n'] += 1
        rec[branch+'_old'] += old
        rec[branch+'_new'] += new
    assert rec['n'] + rec['missing'] == rec['paired']
    assert rec['new_hits'] - rec['old_hits'] == rec['fixed'] - rec['broken']
    assert rec['strong_n'] == rec['continue_n'] + rec['reverse_n'] + rec['strong_ties']
    for name, value in [('old_acc',rec['old_hits']), ('new_acc',rec['new_hits']),
                        ('old_net14',old_total), ('new_net14',new_total)]:
        rec[name] = format(D(value)/rec['n'], '.10f')
    return rec


def run(args):
    votes = anonymous(args.blind)
    output = []
    for era,path in [('early','replication/early_ledger.csv.gz'),('90d','results/ledger.csv.gz')]:
        books = prices(args.t9/path, era)
        for venue in VENUES:
            for delay in DELAYS:
                for a,b in [('v','u'),('x','y')]:
                    output.append(compare(votes[era,venue],books[venue,delay],era,venue,delay,a,b))
    args.out.mkdir(exist_ok=True,parents=True)
    csv = args.out/'recount.csv'
    with csv.open('w', encoding='utf-8', newline='') as stream:
        writer = DictWriter(stream, fieldnames=list(output[0]),lineterminator='\n')
        writer.writeheader()
        writer.writerows(output)
    for f in (args.blind,csv):
        print(sha256(f.read_bytes()).hexdigest(),f.name)


if __name__ == '__main__':
    p = ArgumentParser(description=__doc__)
    p.add_argument('blind',type=Path)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--t9',type=Path,default=Path(__file__).resolve().parents[3]/'t9')
    run(p.parse_args())
