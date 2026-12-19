"""Headless checks. Route only local test HTML and fixed, public Binance responses."""
from pathlib import Path
from urllib.parse import urlparse, parse_qs
import csv, gzip, json, shutil, sys
from playwright.sync_api import sync_playwright

here=Path(__file__).resolve().parent
out=Path(sys.argv[1]).resolve()
html=out/'BTC-Plus.html'
at=1797642080000
raw={p.name.split('.')[0]:json.loads(gzip.decompress(p.read_bytes()))
     for p in (here.parent/'v16-gates/inputs').glob('*.json.gz')}
with (here/'inputs/sources.csv').open() as f:
    for r in csv.DictReader(f):
        raw.setdefault(r['key'],[]).extend(json.loads(gzip.decompress((here/'inputs'/r['file']).read_bytes())))
deny=False
def route(req):
    u=urlparse(req.request.url)
    p=parse_qs(u.query)
    if u.hostname=='board.test' and u.path=='/':
        return req.fulfill(path=html,content_type='text/html')
    if u.hostname not in {'fapi.binance.com','data-api.binance.vision'} or req.request.method!='GET':
        return req.abort()
    def respond(x):
        return req.fulfill(json=x,headers={'Access-Control-Allow-Origin':'*'})
    if deny:
        return req.abort()
    if u.path.endswith('/time'):
        return respond({'serverTime':at})
    if u.path.endswith('/ticker/price'):
        return respond({'symbol':'BTCUSDT','price':'46232.8','time':at})
    k=('spot' if u.hostname=='data-api.binance.vision' else
       'idx' if 'indexPrice' in u.path else 'mark' if 'markPrice' in u.path else
       {'5m':'swap','15m':'quarter','1h':'hour','4h':'four','1d':'day'}[p['interval'][0]])
    rows=[b for b in raw[k] if b[0]>=int(p['startTime'][0]) and b[6]<=int(p['endTime'][0])]
    assert len(rows)==int(p['limit'][0])
    respond(rows)

with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=shutil.which('chromium'),args=['--no-sandbox'])
    p=b.new_page(viewport={'width':390,'height':844},timezone_id='America/New_York')
    p.set_default_timeout(6000)
    errors=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    p.route('**/*',route)
    p.add_init_script(f'Date.now=()=>{at}')
    p.goto('https://board.test/')
    get=p.locator
    assert get('#price').inner_text()=='46,232.8'
    assert '偏多' in get('#signals').inner_text()
    assert '112 / 202' in get('#scoreRows').inner_text()
    assert '74 / 129' in get('#additions').inner_text()
    for w in [320,360,375,390,768,800,1024,1220]:
        p.set_viewport_size({'width':w,'height':844 if w<800 else 975})
        p.wait_for_timeout(90)
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),w
        if w in (390,1220):
            p.screenshot(path=out/('phone.png' if w==390 else 'wide.png'),full_page=True)
    p.set_viewport_size({'width':390,'height':844})
    get('#prev').click()
    assert '08:55' in get('#state').inner_text()
    get('#back').click()
    assert '08:55' not in get('#state').inner_text()
    get('#forward').click()
    get('#end').click()
    get('#seek').press('Home')
    assert get('#prev').is_disabled()
    get('#seek').press('End')
    assert get('#next').is_disabled()
    get('#ranges button').last.click()
    for j in range(3):
        get('#signals button').nth(j).click()
        assert get('#signals button').nth(j).get_attribute('aria-pressed')=='true'
    get('#horizons button').first.click()
    assert '105 / 203' in get('#scoreRows').inner_text()
    get('#newer').click()
    assert '2 /' in get('#page').inner_text()
    get('#older').click()
    get('#side button').last.click()
    get('#models button').last.click()
    get('#diffOnly').check()
    assert 'V15' not in get('#log').inner_text()
    get('#log summary').first.click()
    get('#log button').first.click()
    assert get('#different').inner_text()!='方向一致'
    with p.expect_download() as download:
        get('#download').click()
    lines=download.value.path().read_text(encoding='utf-8-sig').splitlines()
    assert len(lines)>1 and all(',V17,' in s for s in lines[1:])
    assert any(',是,' in s for s in lines[1:]) and any(',否,' in s for s in lines[1:])
    get('#side button').first.click()
    get('#models button').first.click()
    get('#diffOnly').uncheck()
    get('#live').click()
    get('#tick').wait_for()
    assert '已核验' in get('#state').inner_text()
    assert '本机实测' in get('#period').inner_text()
    assert '待到期' in get('#log').inner_text()
    assert '趋势萌芽' in get('#signals').inner_text() or '偏多' in get('#signals').inner_text()
    get('#refresh').click()
    get('#tick').wait_for()
    assert '1 次复核' in get('#period').inner_text()
    assert p.evaluate('Object.keys(localStorage)')==['btc.plus.v1.bn.closed.calls']
    deny=True
    get('#refresh').click()
    p.get_by_text('重试',exact=True).wait_for()
    assert get('#workspace').is_hidden() and get('#signals').text_content()==''
    deny=False
    p.get_by_text('重试',exact=True).click()
    get('#tick').wait_for()
    p.evaluate(f'Date.now=()=>{at+300000}')
    get('#workspace').wait_for(state='hidden')
    get('#past').click()
    assert '完整七天' in get('#period').inner_text()
    assert not errors,errors
    b.close()
    print('PASS • eight layouts, replay, direction filters, CSV, live refresh, storage, failure, expiry')
