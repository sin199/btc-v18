"""Post-hoc one-bar confirmation attribution. No late information goes into the original selector."""
from decimal import Decimal as D
from pathlib import Path
import sys
from freeze import ROOT,read,save,verify

CONTROLS=['d1','d2','d3','up','down','trend','fade']


def classify(a):
    return bool(a and a['aligned']=='1')


def compare():
    frozen={int(r['slot']):r for r in read(ROOT/'frozen.csv')}
    clocks={(int(z['slot']),z['scenario']):z for z in read(ROOT/'results/ledger.csv')
            if z['horizon']=='60' and z['scenario'] in ('s15','s89')}
    for clock in ('s15','s89'):
        for i,r in frozen.items():
            if r['first']!='1':
                continue
            next_slot=frozen.get(i+1)
            side=int(r['d4_60'])
            confirmed=classify(next_slot) and int(next_slot['d4_60'])==side
            first=clocks.get((i,clock))
            second=clocks.get((i+1,clock))
            row=dict(scenario=clock,slot=i,side=side,confirmed=int(confirmed),
                     original=first['correct'] if first and first['verified']=='1' else '')
            row.update({k:'' for k in ['next_slot','new_start','new_both',*CONTROLS,'net','stress']})
            if not first:
                state='original_pending'
            elif not next_slot:
                state='gap' if i<145 else 'window_end'
            elif not confirmed:
                state='not_confirmed'
            elif not second:
                state='next_pending'
            elif '0' in (first['verified'],second['verified']):
                state='price_missing'
            else:
                state='paired'
                assert int(first['entry_ms'])<int(second['entry_ms'])<int(first['exit_ms'])<int(second['exit_ms'])
                assert int(second['side'])==side
                changed_start=int((D(first['exit'])-D(second['entry']))*side>0)
                row.update(next_slot=i+1,new_start=changed_start,new_both=second['correct'])
                row.update({k:second[k] for k in [*CONTROLS,'net','stress']})
            yield dict(**row,state=state)


def summary(rows):
    for clock in ('s15','s89'):
        for side in (0,1,-1):
            data=[d for d in rows if d['scenario']==clock and (not side or side==d['side'])]
            kept=[d for d in data if d['state']=='paired']
            def n(key):
                return sum(int(x[key]) for x in kept)
            def mean(k):
                return sum(D(x[k]) for x in kept)/len(kept) if kept else ''
            def status(key):
                return sum(x['state']==key for x in data)
            def changes(key,ref):
                return sum(max(0,int(x[key])-int(x[ref])) for x in kept)
            yield dict(scenario=clock,side=side,n=len(data),original_pending=status('original_pending'),
                       gap=status('gap'),window_end=status('window_end'),not_confirmed=status('not_confirmed'),
                       rejected_right=sum(int(x['original']) for x in data if x['state']=='not_confirmed'),
                       next_pending=status('next_pending'),price_missing=status('price_missing'),paired=len(kept),
                       prior_hit=n('original'),start_hit=n('new_start'),next_hit=n('new_both'),
                       start_gain=changes('new_start','original'),start_loss=changes('original','new_start'),
                       end_gain=changes('new_both','new_start'),end_loss=changes('new_start','new_both'),
                       **{k:n(k) for k in CONTROLS},net=mean('net'),stress=mean('stress'))


if __name__=='__main__':
    verify('RESULTS.sha256','FROZEN.sha256','CONFIRM.sha256')
    events=list(compare())
    assert len(events)==42
    out=Path(sys.argv[1])
    out.mkdir(exist_ok=False)
    save(out/'events.csv',events)
    save(out/'summary.csv',list(summary(events)))
