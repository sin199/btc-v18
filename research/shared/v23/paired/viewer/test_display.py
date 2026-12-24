"""Synthetic layout checks or offline inspection of a built observer with zero network."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import shutil
import sys
from playwright.sync_api import sync_playwright
from build import build
from test_visible import ORIGIN
from parity import ledger
import score
from test_score import row


def full_fixture(triple=False):
    # Never published. Exercises all chart states including ties, errors and gaps.
    import math
    records=[]
    for i,t in enumerate(ledger.SLOTS):
        for h in ledger.HORIZONS:
            record=row(i,1 if i%3==0 else -1,1 if i%4<2 else -1,1 if i%7<3 else -1,h)
            due=record['due']
            price=10000+round(70*math.sin(i/9)+20*math.cos(i/5),1)
            record.update(bar=t,price=price,start_id=1234567890+i,start_t=t+3750,quote_age_ms=250,
                          previous_id=1234999998+i,previous_t=due-11,previous_price=price+1,
                          end_id=1234999999+i,end_t=due+37,end_price=price+record['actual']*2,
                          end_delay_ms=37)
            records.append(record)
    results=score.report(records,True)
    if triple:
        for r in records:
            r['d3']=-r['d2'] if r['slot']%3 else r['d2']
            r['hit_d3']=int(r['d3']==r['actual'])
        for h,s in results.items():
            s['d3']={'correct':sum(r['hit_d3'] for r in records if r['horizon']==int(h))}
            s['d3']['accuracy']=s['d3']['correct']/s['verified']
            s.pop('intervals',None)
    return dict(three=triple,start=ledger.START,last=ledger.LAST,complete=True,results=results,
                rows=records,lock='SYNTHETIC-TEST-ONLY',asof=0)


def run(src):
    errors=[]
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        page=b.new_page(viewport={'width':390,'height':844})
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.set_default_timeout(4000)
        def local(r):
            if r.request.url==ORIGIN:
                r.fulfill(path=str(src),content_type='text/html')
            else:
                errors.append(r.request.url)
                r.abort()
        page.route('**/*',local)
        page.goto(ORIGIN)
        def assert_layout():
            widths=page.evaluate('[innerWidth,document.documentElement.scrollWidth]')
            assert widths[0]==widths[1],widths
            assert page.locator('#failure').is_hidden()
        for width in [320,360,390,430,820,1440]:
            page.set_viewport_size({'width':width,'height':844})
            page.wait_for_timeout(120)
            assert_layout()
        page.set_viewport_size({'width':390,'height':844})
        with page.expect_download() as info:
            page.locator('#export').click()
        saved=json.loads(Path(info.value.path()).read_text())
        key='d3' if saved.get('three') else 'd2'
        assert saved['source']==('V23-D1-D2-D3-signed' if key=='d3' else 'V23-D1-D2-signed')
        assert key.upper() in page.locator('#scoreTitle').inner_text()
        for h in ledger.HORIZONS:
            page.locator(f'[data-h="{h}"]').click()
            s=saved['results'][str(h)]
            if s['verified']:
                assert page.locator('#accuracy').inner_text()==f"{100*s[key]['accuracy']:.2f}%"
            else:
                assert page.locator('#accuracy').inner_text()=='—'
            for which in ['diff','fixed','lost','gap','all']:
                page.locator(f'[data-filter="{which}"]').click()
                assert_layout()
            if s['issued']>8:
                page.locator('#next').click()
                assert page.locator('#page').inner_text().startswith('2 /')
                page.locator('#prev').click()
            page.locator('#itemRows button').first.click()
            assert page.locator('#detail a').get_attribute('href').endswith('.json')
            page.locator('#chart').click(position={'x':12,'y':20})
            assert page.locator('#detail').is_visible()
        assert not errors,errors
        b.close()
    print('PASS offline, widths 320–1440, all horizons, summary, timeline, filter, pages, details and export')


if __name__=='__main__':
    if len(sys.argv)==2 and sys.argv[1]!='--common':
        run(Path(sys.argv[1]).resolve())
    else:
        with TemporaryDirectory() as tmp:
            dest=Path(tmp)/'layout.html'
            build(dest,full_fixture('--common' in sys.argv))
            run(dest)
