"""Local Chromium test with captured 5m exchange responses and a deterministic clock."""
import gzip
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit,parse_qs

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parent
STEP=300000
LAST=1798757100000


def candles(venue):
    with gzip.open(ROOT/'snapshot'/f'{venue}-raw.json.gz','rt') as f:
        prices=json.load(f)
    bars={}
    for url,raw in prices.items():
        if '=5m' in url:
            data=json.loads(raw)
            for r in data['data'] if venue=='okx' else data:
                bars[int(r[0])+STEP]=r
    assert len(bars)==444
    return bars


def run(browser,width,shot):
    page=browser.new_page(viewport=dict(width=width,height=870),locale='zh-CN')
    errors=[]
    page.on('pageerror',lambda err:errors.append(str(err)))
    source={k:candles(k) for k in ('okx','bn')}
    mode='ok'
    requests=[]
    def respond(route):
        u=urlsplit(route.request.url)
        requests.append(u)
        if mode=='offline':
            return route.abort()
        ok=u.hostname=='www.okx.com'
        assert (ok or u.hostname=='fapi.binance.com') and route.request.method=='GET'
        if u.path.endswith('/time'):
            reply=[dict(ts=str(LAST+1000))] if ok else dict(serverTime=LAST+1000)
        else:
            query=parse_qs(u.query)
            end=int(query['after' if ok else 'endTime'][0])+(0 if ok else 1)
            count=int(query['limit'][0])
            reply=[source['okx' if ok else 'bn'][end-i*STEP] for i in range(count)]
            if mode=='gap': reply.pop()
            if not ok: reply.reverse()
        route.fulfill(json=dict(code='0',data=reply) if ok else reply,
                      headers={'access-control-allow-origin':'*'})
    page.route('**/*',respond)
    page.set_content((ROOT/'V23-T9.html').read_text())
    page.set_default_timeout(3500)
    text=lambda key:page.locator('#'+key).inner_text()
    click=lambda key:page.locator('#'+key).click()
    def fits():
        assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        assert not errors,errors
        assert 'NaN' not in page.locator('body').inner_text()
    fits()
    assert '16:35' in text('stamp') and text('price')=='51,082.5' and '51,202.8' in text('pivot')
    assert '16:35:03.714' in text('entry') and '51,095.9' in text('entry')
    assert '0 / 3' in text('score') and '3 / 3' in text('score')
    if shot and width==390:
        page.screenshot(path=shot,full_page=True)
    click('next')
    assert '观望' in text('score')
    click('next')
    assert '1 / 3' in text('score') and '2 / 3' in text('score')
    for v in ('bn','okx'):
        click(v)
        click('streak')
        assert '17:10' in text('stamp') and '0 / 3' in text('score') and '3 / 3' in text('score')
        assert '25 分钟' in text('clock')
        for _ in range(4):
            click('prev')
            assert '0 / 3' in text('score') and '3 / 3' in text('score')
        for button in ('case','bad'):
            click(button)
            if button=='bad':assert '原版 3 / 3' in text('score') and '试验 0 / 3' in text('score')
            fits()
            page.locator('#scrub').press('Home')
            assert page.locator('#prev').is_disabled()
            page.locator('#scrub').press('End')
            assert page.locator('#next').is_disabled()
            click('jump')
            fits()
    assert not requests
    page.evaluate('n=>{Date.now=()=>n}',LAST+1000)
    click('live')
    for v in ('okx','bn'):
        click(v)
        page.wait_for_selector('#board:visible')
        assert '已核验' in text('source') and '回调' in text('headline')
        assert not page.locator('#outcomes').is_visible()
        assert '试验 T9' not in page.locator('body').inner_text()
        assert ('2,478' if v=='okx' else '2,418') in text('stats')
        fits()
    mode='gap'
    click('refresh')
    page.wait_for_selector('#status:has-text("未通过")')
    assert page.locator('#board').is_hidden()
    mode='offline'
    click('refresh')
    page.wait_for_selector('#info:has-text("公开接口")')
    assert page.locator('#board').is_hidden()
    mode='ok'
    click('refresh')
    page.wait_for_selector('#board:visible')
    page.evaluate('n=>{Date.now=()=>n}',LAST+STEP)
    page.wait_for_selector('#board',state='hidden')
    click('history')
    click('case')
    assert '16:35' in text('stamp')
    fits()
    page.close()


if __name__=='__main__':
    with sync_playwright() as p:
        b=p.chromium.launch(headless=True,executable_path=shutil.which('chromium'))
        for width in (390,320,980):
            run(b,width,sys.argv[1] if len(sys.argv)>1 else None)
        print('PASS 3 widths, 2 venues, archived receipts, missed calls, bad flips, freshness and outage')
        b.close()
