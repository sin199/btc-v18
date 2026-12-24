"""Compile an offline audit and opt-in OKX first-visible observer in one local file."""
import argparse
import json
from pathlib import Path
import parity
from parity import HERE, d1, d2, ledger, VENUE
import score
import observe


def as_json(data):
    # Input never enters markup or arbitrary code.
    return json.dumps(data,ensure_ascii=False,allow_nan=False,separators=(',',':')).replace('<','\\u003c')


def payload(folder):
    rows=score.collect(folder,replay=True)
    done=observe.now()>ledger.LAST+observe.WINDOW+max(ledger.HORIZONS)*60000+observe.GRACE
    results=score.report(rows,done)
    forecasts=[r for r in rows if 'issued' in r]
    return dict(start=ledger.START,last=ledger.LAST,complete=done,results=results,
                rows=forecasts,lock=ledger.frozen(),asof=max([0]+[r.get('checked',r['issued']) for r in forecasts]))


def build(dest,data):
    if data.get('three'):
        import three
        weights=three.params()
    else:
        weights=dict(d1=d1.load(VENUE),d2=d2.load())
    source='\n'.join((HERE/p).read_text() for p in ('feed.js','visible.js','display.js'))
    js='\n'.join(['(() => {',"'use strict';",'const MODELS='+as_json(weights)+';',
        'const STUDY='+as_json(data)+';',parity.runtime(),source,'})();'])
    tpl=(HERE/'page.html').read_text()
    assert tpl.count('<!--APP-->')==tpl.count('<!--CSS-->')==1 and '</script' not in js.lower()
    html=tpl.replace('<!--CSS-->','<style>\n'+(HERE/'style.css').read_text()+'\n</style>')
    dest.write_text(html.replace('<!--APP-->','<script>\n'+js+'\n</script>'))


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--common',action='store_true',help='completed three-model confirmation ledger')
    args=p.parse_args()
    if args.common:
        import three
        build(args.dest,three.payload(args.folder))
    else:
        build(args.dest,payload(args.folder))
