"""Optional Chromium test. The browser profile and synthetic answers are disposable."""
import json
import shutil
import tempfile
from pathlib import Path
from playwright.sync_api import sync_playwright
from build import build
from model import HERE

def run():
    reference=json.loads((HERE/'ledger/issues/okx-1797831900000.json').read_text())
    calls=[]
    start=reference['bar']+8000
    bars=[[str(b['t']-300000),b['open'],b['high'],b['low'],b['close'],0,
           b['volume'],b['volume']*b['close'],'1'] for b in reversed(reference['bars'])]
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        path=Path(tmp)/'test.html'
        build(path)
        browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        page=browser.new_page(viewport=dict(width=390,height=844))
        errors=[]
        page.on('pageerror',lambda err: errors.append(str(err)))
        page.add_init_script(f"""window.now={start}; Date.now=()=>window.now;
        window.off=false;Object.defineProperty(document,'hidden',{{get:()=>window.off}});""")
        def reply(route):
            url=route.request.url
            calls.append(url)
            if 'binance' in url:
                return route.fulfill(status=451,headers={'Access-Control-Allow-Origin':'*'})
            if 'candles' in url:
                data=bars
            elif 'trades' in url:
                data=[dict(ts=stamp[0]-100,instId='BTC-USDT-SWAP',px=45569.2+(stamp[0]>start))]
            else:
                data=[dict(ts=stamp[0])]
            route.fulfill(json={'data':data,'code':'0'},headers={'Access-Control-Allow-Origin':'*'})
        stamp=[start]
        page.route('https://**/*',reply)
        page.route('https://observer.test/',lambda route:route.fulfill(content_type='text/html',body=path.read_text()))
        page.goto('https://observer.test/')
        page.wait_for_function('localStorage.length===1',timeout=6500)
        assert '待验证' in page.inner_text('#counts')
        assert page.evaluate("JSON.parse(localStorage.getItem(localStorage.key(0))).directions")==reference['directions']
        for w in [320,390,960]:
            page.set_viewport_size(dict(width=w,height=844))
            assert page.evaluate('document.documentElement.scrollWidth<=window.innerWidth')
        page.set_viewport_size(dict(width=390,height=844))
        page.click('#refresh')
        page.reload()
        page.wait_for_timeout(400)
        assert page.evaluate('localStorage.length')==1
        assert len([u for u in calls if 'candles' in u])==1
        page.evaluate("window.off=true;document.dispatchEvent(new Event('visibilitychange'))")
        stamp[0]=start+1801000
        page.evaluate('t=>window.now=t',stamp[0])
        page.wait_for_timeout(1300)
        assert '0 / 0' in page.inner_text('#counts')
        page.evaluate("window.off=false;document.dispatchEvent(new Event('visibilitychange'))")
        page.wait_for_function("document.querySelector('#counts').innerText.includes('1 / 1')",timeout=5000)
        stamp[0]=start+2760000
        page.evaluate('t=>window.now=t',stamp[0])
        page.wait_for_function("document.querySelector('#gaps').hidden===false",timeout=5500)
        page.click('#bn')
        page.wait_for_function("document.querySelector('#status').innerText.includes('451')",timeout=4500)
        assert '待验证' in page.inner_text('#counts')
        page.click('#okx')
        assert page.evaluate('localStorage.length')==1 and not errors,errors
        print('PASS mocked mobile widths, visibility, no repaint duplicates, expiry, missing, venue isolation')
        browser.close()

if __name__=='__main__':
    run()
