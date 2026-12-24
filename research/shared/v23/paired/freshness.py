"""Describe repeated directions versus advancing market inputs. No new forecast or score."""
import argparse
from collections import Counter
import csv
from pathlib import Path
import ledger
import score
from ledger import require, HORIZONS


def compare(rows,model):
    stats=Counter()
    previous=None
    for r in rows:
        if 'issued' not in r:
            previous=None
            continue
        stats['issued']+=1
        if previous is not None:
            require(previous['slot']+1==r['slot'],'not ordered')
            stats['consecutive_pairs']+=1
            stats['start_price_unchanged']+=r['price']==previous['price']
            stats['quote_id_advanced']+=r['start_id']>previous['start_id']
            stats['trade_time_advanced']+=r['start_t']>previous['start_t']
            stats['score_changed']+=r['prob_'+model]!=previous['prob_'+model]
            stats['repeated_up']+=r[model]==previous[model]==1
            stats['repeated_down']+=r[model]==previous[model]==-1
            stats['switched']+=r[model]!=previous[model]
        previous=r
    require(stats['consecutive_pairs']==sum(stats[k] for k in ['repeated_up','repeated_down','switched']),
            'adjacency accounting')
    return {k:stats[k] for k in ['issued','consecutive_pairs','start_price_unchanged',
            'quote_id_advanced','trade_time_advanced','score_changed','repeated_up','repeated_down','switched']}


def by_trend(data,model,trend):
    signed = [r for r in data if r.get('trend')==trend]
    done = [r for r in signed if r['state']=='verified']
    return dict(prior_60_sign=trend,issued=len(signed),issued_up=sum(r[model]==1 for r in signed),
                issued_down=sum(r[model]==-1 for r in signed),verified=len(done),
                correct=sum(r['hit_'+model] for r in done),actual_up=sum(r['actual']==1 for r in done),
                actual_down=sum(r['actual']==-1 for r in done),
                right_up=sum(r['actual']==r[model]==1 for r in done),
                right_down=sum(r['actual']==r[model]==-1 for r in done))


def timeline(folder):
    result=[]
    for r in ledger.originals(folder):
        source=r['source']
        row=dict(bar=r['bar'],exchange_clock=source['clock'],swap_received=source['received']['swap'],
                 index_received=source['received']['index'],mark_received=source['received']['mark'],
                 start_t=r['quote']['t'],start_id=r['quote']['trade_id'],start_price=r['price'],
                 quote_received=r['quote']['received'],issued=r['issued'],
                 quote_age_ms=r['issued']-r['quote']['t'],source_age_ms=r['issued']-min(source['received'].values()))
        for k in score.MODELS:
            for j,h in enumerate(HORIZONS):
                row[k+'_'+str(h)]=r[k]['directions'][j]
        result.append(row)
    return result


def table(path,rows):
    with path.open('x',newline='') as out:
        w=csv.DictWriter(out,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('folder',type=Path)
    ap.add_argument('out',type=Path)
    args=ap.parse_args()
    data=score.collect(args.folder)
    logs=timeline(args.folder)
    history,prices=[],[]
    for h in HORIZONS:
        rows=[r for r in data if r['horizon']==h]
        for k in score.MODELS:
            history.append(dict(horizon=h,model=k,**compare(rows,k)))
            sides=[by_trend(rows,k,s) for s in (1,-1,0)]
            require(sum(x['issued'] for x in sides)==len(logs),'wrong side total')
            prices.extend(dict(horizon=h,model=k,**x) for x in sides)
    args.out.mkdir(parents=True,exist_ok=False)
    table(args.out/'input_times.csv',logs)
    table(args.out/'adjacent.csv',history)
    table(args.out/'prior_direction.csv',prices)


if __name__=='__main__':
    main()
