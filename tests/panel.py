"""Optional Chromium UI test. Intercept all routes, including the market clock."""
from pathlib import Path
from urllib.parse import urlparse
import argparse
import json
import mimetypes
import shutil

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'web'
START = json.loads((WEB / 'bn.json').read_text())['start']
F = 300_000
END = START + F


def candles():
    # One archived fixture shifted to the first model bar for UI checks only.
    fixture = json.loads((ROOT / 'tests/bn-archive.json').read_text())
    bars = fixture['rows'][1]['bars']
    rows = {'klines': [], 'indexPriceKlines': [], 'markPriceKlines': []}
    for j, (_, o, h, lo, c, v, q, index, mark) in enumerate(bars):
        t = END - (len(bars) - j) * F
        rows['klines'].append([t, o, h, lo, c, v, t+F-1, q])
        for key, price in [('indexPriceKlines', index), ('markPriceKlines', mark)]:
            rows[key].append([t, price, price, price, price, 0, t+F-1])
    return rows


def run(page, out):
    clock = END + 5000
    flags = {'archive': False, 'market': True, 'okx': False}
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    fixture = candles()

    def serve(route):
        url = urlparse(route.request.url)
        if url.netloc == 'panel.test':
            name = url.path[1:] or 'index.html'
            path = WEB / name
            if name == 'review.json' and not flags['archive']:
                return route.fulfill(status=503)
            if path.parent != WEB or not path.is_file():
                return route.abort()
            mime = 'text/javascript' if name.endswith('.mjs') else mimetypes.guess_type(name)[0]
            return route.fulfill(body=path.read_bytes(), content_type=mime)
        okx = url.netloc == 'www.okx.com' and flags['okx']
        if (not okx and url.netloc != 'fapi.binance.com') or not flags['market']:
            return route.abort()
        kind = url.path.split('/')[-1]
        if okx:
            if kind == 'time':
                rows = [dict(ts=str(clock))]
            elif kind == 'ticker':
                rows = [dict(instType='SWAP', instId='BTC-USDT-SWAP', ts=str(clock),
                             last=fixture['klines'][-1][4])]
            else:
                key = {'candles': 'klines', 'index-candles': 'indexPriceKlines',
                       'mark-price-candles': 'markPriceKlines'}[kind]
                rows = [[*r[:6], r[5], r[7], '1'] if key == 'klines' else [*r[:5], '1']
                        for r in reversed(fixture[key])]
                if 'bar=1H' in url.query:
                    rows = [[START, 1, 1, 1, 1, 1, 1, 1, '0']]
            data = dict(code='0', data=rows)
        elif kind == 'time':
            data = dict(serverTime=clock)
        elif kind == 'price':
            data = dict(symbol='BTCUSDT', time=clock, price=fixture['klines'][-1][4])
        elif 'interval=1h' in url.query:
            data = []
        else:
            data = fixture[kind]
        route.fulfill(json=data, headers={'access-control-allow-origin': '*'})

    page.route('**/*', serve)
    page.add_init_script(f'Date.now=()=>{clock}')
    page.add_init_script("""
      window.WebSocket = class {
        constructor(){window.socket = this}
        close(){if(this.onclose)this.onclose()}
        emit(tradeId){
          const data = [{instId:'BTC-USDT-SWAP', tradeId, ts:Date.now(), side:'buy', sz:1, px:60000}]
          this.onmessage({data:JSON.stringify({arg:{channel:'trades-all'},data})})
        }
      }
    """)
    page.set_default_timeout(6000)
    page.goto('http://panel.test/')
    page.get_by_text('历史归档未通过', exact=False).wait_for()
    page.get_by_text('报价已核验').wait_for()
    flags['archive'] = True
    page.click('#refresh')
    page.wait_for_selector('#metrics strong')
    assert page.is_disabled('#full')
    assert '50.00%' in page.inner_text('#metrics')
    assert page.locator('#chart polyline,#chart path').count() > 1
    page.click('[data-n="144"]')
    page.locator('#chart').press('ArrowLeft')
    assert page.is_visible('#tip')
    page.locator('#chart').press('Escape')
    assert not page.is_visible('#tip')
    call = page.inner_text('#call')
    page.click('[data-model="R15"]')
    assert call == page.inner_text('#call') and page.get_attribute('#price', 'aria-pressed') == 'true'
    for w in (1366, 768, 390, 320):
        page.set_viewport_size({'width': w, 'height': 1000})
        for tab in ('history', 'misses', 'evidence'):
            page.click('[data-tab="'+tab+'"]')
            if tab == 'history':
                page.locator('#rows summary').first.click()
                assert '入场参考' in page.locator('#rows .expanded').first.inner_text()
            if tab == 'misses':
                page.locator('#lost summary').first.click()
                assert '202 次漏报' in page.inner_text('#missCount')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth'), (w, tab)
            if out and (tab == 'history' or w == 390):
                page.screenshot(path=out/f'{w}-{tab}.png', full_page=True)
    page.click('[data-tab="history"]')
    assert '−13.39' in page.inner_text('#metrics') or '-13.39' in page.inner_text('#metrics')
    page.select_option('#cost', '10/0')
    assert '-19.39' in page.inner_text('#metrics')
    page.select_option('#delay', '10')
    page.select_option('#filter', '-1')
    page.select_option('#outcome', 'falseAlerts')
    assert '225 条' in page.inner_text('#count')
    page.click('#more')
    assert page.locator('#rows details').count() == 30
    page.click('[data-tab="misses"]')
    page.select_option('#cause', 'absent')
    assert page.locator('#lost details').count() == 10
    page.click('#okx')
    page.get_by_text('已暂停').wait_for()
    assert page.is_enabled('#full')
    assert page.inner_text('#quote') == '—' and page.inner_text('#long') == '—'
    assert 'OKX' in page.inner_text('#historyName')
    page.select_option('#filter', '0')
    assert '55 / 259' in page.inner_text('#metrics')
    page.click('[data-tab="evidence"]')
    assert 'V16' not in page.inner_text('#bench')
    flags['okx'] = True
    page.click('#full')
    page.get_by_text('报价已核验').wait_for()
    assert page.inner_text('#call') == '等待'
    page.evaluate('socket.emit(1);socket.emit(3)')
    assert '不连续' in page.inner_text('#why') and page.inner_text('#short') == '—'
    page.evaluate('socket.close()')
    assert '断流' in page.inner_text('#why')
    flags['market'] = False
    page.click('#bn')
    page.get_by_text('已暂停').wait_for()
    assert page.inner_text('#quote') == '—' and not page.locator('#chart path').count()
    assert 'V16' in page.inner_text('#bench')
    assert not errors, errors
    print('PASS: 4 viewports, chart, model isolation, cost grid, filters, outages and retry')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshots', type=Path)
    output = parser.parse_args().screenshots
    if output:
        output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which('chromium'))
        run(browser.new_page(), output)
        browser.close()
