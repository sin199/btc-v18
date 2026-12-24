"""Local-only browser test on the real export. No browser network requests escape."""
import argparse
import csv
import io
from pathlib import Path
import re
import shutil
from playwright.sync_api import sync_playwright


def check(source,images):
    with sync_playwright() as env:
        browser=env.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        page=browser.new_page(accept_downloads=True,locale='zh-CN')
        errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        calls=[]
        url='http://127.0.0.1:8181/V23.html'
        def route(req):
            calls.append(req.request.url)
            if req.request.url==url:
                req.fulfill(body=source.read_text(),content_type='text/html; charset=utf-8')
            else:
                req.abort()
        page.route('**/*',route)
        page.goto(url)
        assert not errors,errors
        tabs=page.locator('#studies button')
        assert tabs.count() in (2,3)
        page.locator('#changes summary').click()
        for width in [320,390,768,1440]:
            page.set_viewport_size(dict(width=width,height=900))
            for k in range(tabs.count()):
                tabs.nth(k).click()
                for j,h in enumerate((30,45,60)):
                    page.locator('#horizons button').nth(j).click()
                    assert str(h) in page.locator('#benchmark').inner_text()
                    assert page.locator('#turns .turnRow').count()==5
                    assert page.locator('#calls .turnRow').count()==6
                    totals=page.evaluate('''()=>[...document.querySelectorAll('#bars .bar:not(.ref) small')]
                      .slice(0,document.querySelector('#calls .turnRow').childElementCount-1)
                      .map((e,i)=>[e.textContent.split('/').map(Number),
                        [...document.querySelectorAll('#calls .turnRow')].slice(1)
                        .map(row=>row.children[i+1].textContent)
                        .filter(s=>s!=='—').reduce((a,s)=>s.split('/').map((x,k)=>a[k]+Number(x)),[0,0])])''')
                    assert len(totals)==(2 if not k else 3) and all(a==b for a,b in totals),totals
                    assert str(h) in page.locator('#turnIntro').inner_text()
                    assert page.locator('#bars .bar').count()==(6 if not k else 7)
                    values=page.locator('#horizons button').nth(j).locator('small').inner_text()
                    if not values.endswith('/ 0'):
                        assert '到期首笔' in page.locator('#detail').inner_text()
                    assert re.findall(r'(\d+) / (\d+)',values)[0]==re.findall(r'(\d+)/(\d+)',
                           page.locator('.bar.main small').inner_text())[0]
                    overflow=page.evaluate('''()=>[...document.querySelectorAll('main,.record,#detail,#horizons button,.bar,.card,.biasRow,.turnRow')].filter(x=>x.scrollWidth>x.clientWidth+1).map(x=>[x.className,x.clientWidth,x.scrollWidth])''')
                    assert not overflow,(width,overflow)
                    assert page.evaluate('document.body.scrollWidth<=innerWidth')
                if images and width in (390,1440):
                    page.evaluate('scrollTo(0,0)')
                    page.screenshot(path=str(images/f'v23-{width}-{k}.png'),full_page=True)
            assert not errors, errors
        for k in range(tabs.count()):
            tabs.nth(k).click()
            links=page.locator('#sources a').evaluate_all('(els)=>els.map(a=>a.href)')
            assert len(links)==4 and all(u.startswith('https://github.com/sin199/btc-v18/') for u in links)
            for scope in ['early','spaced','all']:
                page.select_option('#scope',scope)
                assert page.locator('#scope').input_value()==scope
                for f in range(page.locator('#filter button').count()):
                    page.locator('#filter button').nth(f).click()
                    if page.locator('#download').is_enabled():
                        page.locator('#list button').last.click()
                        assert page.locator('#detail h3').is_visible()
                        assert page.locator('#list button[aria-pressed=true]').count()==1
            page.locator('#filter button').first.click()
            if page.locator('#next').is_enabled():
                page.locator('#next').click()
                assert page.locator('#prev').is_enabled()
                page.locator('#prev').click()
            with page.expect_download() as info:
                page.locator('#download').click()
            data=list(csv.reader(io.StringIO(info.value.path().read_text(encoding='utf-8-sig'))))
            count=int(re.search(r'· (\d+) 组',page.locator('#info').inner_text())[1])
            assert len(data)==count+1 and all(len(x)==len(data[0]) for x in data)
            assert sum(x[3]=='已核验' for x in data[1:])==int(page.locator('.bar.main small').inner_text().split('/')[1])
            # Independently derive all call changes from the complete exported grid.
            m=2 if not k else 3
            last=None
            for r in data[1:]:
                signed=bool(r[5])
                tags=[] if signed else ['']*m
                if signed:
                    consecutive=last and int(last[1])+1==int(r[1])
                    for i in range(7,7+m):
                        tags.append(('再次判' if r[i]==last[i] else '改判')+r[i] if consecutive else '无前条')
                assert tags==r[-m:],(r[1],tags,r[-m:])
                last=r if signed else None
        assert not errors,errors
        assert calls==[url],calls
        print('PASS',tabs.count(),'studies, mobile & desktop, all scopes, horizons, filters, links, download')
        browser.close()


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('html',type=Path)
    ap.add_argument('--images',type=Path)
    a=ap.parse_args()
    if a.images:
        a.images.mkdir(parents=True,exist_ok=True)
    check(a.html,a.images)
