"""Run against isolated Chromium with all pages and public HTTP responses intercepted."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright,expect
from build import build
from parity import d2, d1, ledger
from test_paired import sample
import score

T = ledger.START
NOW = T+8000
ORIGIN = 'http://127.0.0.1:8179/'
OKX_HOST = 'www.okx.com'
INST = 'BTC-USDT-SWAP'


def synthetic_data():
    data = [dict(slot=i+1,bar=t,horizon=h,state='upcoming') for i,t in enumerate(ledger.SLOTS)
            for h in ledger.HORIZONS]
    return dict(start=T,last=ledger.LAST,complete=False,results=score.report(data,False),rows=[],
                lock=ledger.frozen(),asof=0)


class PublicMock:
    def __init__(self):
        self.at=NOW
        self.frame=sample()
        self.fresh=True
        self.valid=True
        self.visible=True
        self.expiries={}
        self.requested=[]
        self.problems=[]

    def clock(self,page,at):
        self.at=at
        page.evaluate('v=>window.testClock=v',at)

    def set_visible(self,page,shown):
        page.evaluate("""v=>{window.testHidden=!v;document.dispatchEvent(new Event('visibilitychange'))}""",shown)

    @staticmethod
    def trade(num,t,px):
        return dict(instId=INST,tradeId=str(num),ts=str(t),px=str(px),sz='1')

    def serve(self,route):
        try:
            url=urlparse(route.request.url)
            assert url.hostname==OKX_HOST and url.scheme=='https'
            path=url.path.split('/api/v5/')[1]
            q={k:v[0] for k,v in parse_qs(url.query).items()}
            self.requested.append(path)
            if path=='public/time':
                rows=[dict(ts=str(self.at))]
            elif path=='market/trades':
                assert q==dict(instId=INST,limit='1')
                rows=[self.trade(55,self.at-(100 if self.fresh else 5100),10000)]
            elif path=='market/history-trades':
                assert q['instId']==INST
                if q['type']=='2':
                    due=int(q['after'])
                    assert due<=self.at
                    prev=1000+int((due-NOW)//60000)*10
                    self.expiries[prev]=due
                    rows=[self.trade(prev,due-1,10001)]
                else:
                    prev=int(q['after'])-2
                    due=self.expiries[prev]
                    if 'before' in q:
                        assert int(q['before'])==prev-1
                    rows=[self.trade(prev+(1 if self.valid else 2),due+80,10005),
                          self.trade(prev,due-1,10001)]
            else:
                assert path in ('market/candles','market/index-candles','market/mark-price-candles')
                assert q['bar']=='5m' and q['limit']=='300'
                rows=[]
                for b in self.frame.itertuples():
                    t=b.t-300000+(self.at//300000*300000-T)
                    if path=='market/candles':
                        assert q['instId']==INST
                        data=[t,b.open,b.high,b.low,b.close,b.volume*100,b.volume,b.vwap*b.volume,1]
                    else:
                        index=path=='market/index-candles'
                        assert q['instId']==('BTC-USDT' if index else INST)
                        value=b.index_px if index else b.mark_px
                        data=[t,value,value,value,value,1]
                    rows.append(list(map(str,data)))
                rows.reverse()
            route.fulfill(json=dict(code='0',data=rows),headers={'Access-Control-Allow-Origin':'*'})
        except Exception as e:
            self.problems.append(repr(e))
            route.abort()


def run(tmp,triple=False):
    compiled=tmp/'observer.html'
    data=synthetic_data()
    if triple:
        import three
        for s in data['results'].values():
            s['d3']={'correct':0}
        data.update(three=True,lock=three.c.frozen())
    build(compiled,data)
    srv=PublicMock()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        ctx=browser.new_context(viewport={'width':390,'height':844},accept_downloads=True)
        ctx.set_default_timeout(6000)
        ctx.add_init_script("""window.testHidden=false;
            Object.defineProperty(document,'hidden',{get:()=>window.testHidden});
            window.testClock=NOW; Date.now=()=>window.testClock;""".replace('NOW',str(NOW)))
        ctx.route(ORIGIN+'**',lambda r:r.fulfill(path=str(compiled),content_type='text/html'))
        ctx.route('https://www.okx.com/**',srv.serve)
        def open_page():
            page=ctx.new_page()
            page.on('pageerror',lambda e:srv.problems.append(str(e)))
            page.goto(ORIGIN)
            page.locator('#personal').click()
            expect(page.locator('#toggle')).to_be_enabled()
            return page

        def condition(page,cond):
            try:
                for _ in range(60):
                    if page.evaluate(cond):
                        return
                    page.wait_for_timeout(100)
                raise AssertionError(cond)
            except Exception:
                print('page state',page.locator('#livePanel').inner_text(),srv.problems)
                raise

        def download(page):
            with page.expect_download() as info:
                page.locator('#export').click()
            return json.loads(Path(info.value.path()).read_text())

        p=open_page()
        assert not srv.requested
        srv.set_visible(p,False)
        p.locator('#toggle').click()
        p.wait_for_timeout(550)
        assert not srv.requested
        srv.fresh=False
        srv.set_visible(p,True)
        condition(p,"document.getElementById('liveMessage').innerText.includes('过期')")
        assert p.locator('#export').is_disabled()
        srv.fresh=True
        srv.clock(p,NOW+3100)
        condition(p,"document.getElementById('liveNote').innerText.includes('本期首显')")
        condition(p,"!document.getElementById('export').disabled")
        r=download(p)['calls'][0]
        assert r['issued']==NOW+3100 and r['quote']['t']==r['issued']-100 and len(r['bars'])==289
        compare=d2.compare(srv.frame,d1.load('okx'),d2.load())
        if triple:
            compare=three.c.predict(srv.frame,three.c.follow.models())
            assert r['version']=='D1-D2-D3-visible-v1'
            assert 'D3' in p.locator('.liveHeader').inner_text()
            assert p.locator('#liveRows .liveItem').first.locator('span').count()==4
            assert p.locator('#scoreTitle').inner_text().startswith('D3')
        for k in compare:
            assert compare[k]['directions']==r[k]['directions']
        # A second tab uses the original first-visible timestamp and cannot overwrite it.
        q=open_page()
        srv.clock(q,NOW+9000)
        q.locator('#toggle').click()
        condition(q,"document.getElementById('liveNote').innerText.includes('本期首显')")
        assert download(q)['calls']==[r]
        q.close()
        srv.set_visible(p,False)
        assert '涨' not in p.locator('#liveRows').inner_text() and '跌' not in p.locator('#liveRows').inner_text()
        srv.set_visible(p,True)
        srv.fresh=False
        srv.clock(p,T+22000)
        condition(p,"document.getElementById('liveMessage').innerText.includes('过期')")
        assert '首显' not in p.locator('#liveNote').inner_text()
        srv.fresh=True
        srv.clock(p,T+300000+99000)
        condition(p,"document.getElementById('liveNote').innerText.includes('已过')")
        assert len(download(p)['calls'])==1
        p.evaluate('window.scrollTo(0,document.body.scrollHeight)')
        srv.clock(p,T+600000+8000)
        p.wait_for_timeout(900)
        assert len(download(p)['calls'])==1
        # Simulate a gapped expiry page. It must not be counted until good evidence arrives.
        p.locator('[data-h="30"]').click()
        p.evaluate('window.scrollTo(0,document.body.scrollHeight)')
        srv.valid=False
        srv.clock(p,r['issued']+30*60000+20000)
        condition(p,"document.getElementById('settleWarning').innerText.includes('暂缺')")
        assert not download(p)['answers']
        srv.valid=True
        srv.clock(p,r['issued']+30*60000+83000)
        condition(p,"document.getElementById('ratio').innerText.includes('1 已核验')")
        result=download(p)
        assert len(result['answers'])==1 and len(result['calls'])==1
        assert result['answers'][0]['trade']['t']==r['issued']+1800080
        p.locator('#toggle').click()
        assert '首显' not in p.locator('#liveNote').inner_text()
        p.locator('#research').click()
        assert p.locator('#export').is_disabled()
        p.reload()
        srv.clock(p,r['issued']+30*60000+83000)
        p.locator('#personal').click()
        condition(p,"!document.getElementById('export').disabled")
        assert download(p)['answers']==result['answers']
        assert not srv.problems,srv.problems
        browser.close()
        print('PASS visible timing, inactive tab, stale/expired, offscreen, exclusive write, adjacent IDs, recovery and export')


if __name__=='__main__':
    with tempfile.TemporaryDirectory() as dest:
        run(Path(dest),'--common' in sys.argv)
