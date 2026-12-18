"""Optional local Chromium test. Compare the offline output with every main cost row."""
import argparse
import csv
from pathlib import Path
import shutil
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent


def main(file,shots):
    with (ROOT/'results/stress.csv').open() as f:
        cases = [r for r in csv.DictReader(f) if r['phase']=='main' and r['side']=='all']
    assert len(cases)==384
    failures = []
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        page = browser.new_page(viewport={'width':1100,'height':960},offline=True,locale='zh-CN')
        page.on('pageerror',lambda error:failures.append(str(error)))
        page.on('request',lambda req:failures.append(req.url) if not req.url.startswith('file:') else None)
        page.set_content(file.read_text())
        assert page.locator('#avg').text_content()=='-8.54'
        page.locator('#example').click()
        assert [page.locator('#'+name).text_content() for name in ['avg','drop','exclude']]==['+1.28','-3.12','-3.35']
        assert '12-04 22:15' in page.locator('#detail').text_content()
        page.locator('#worst').click()
        assert '12-05 16:45' in page.locator('#detail').text_content()
        page.locator('#prev').click()
        page.locator('#next').click()
        assert '12-05 16:45' in page.locator('#detail').text_content()
        page.locator('#plot').click(position={'x':50,'y':40})
        assert '第 1 笔' in page.locator('#detail').text_content()
        page.locator('#best').click()
        if shots:
            shots.mkdir(exist_ok=True,parents=True)
        for width,theme in [(1100,'light'),(740,'dark'),(390,'light'),(320,'dark')]:
            page.set_viewport_size({'width':width,'height':950})
            page.emulate_media(color_scheme=theme)
            page.evaluate('draw()')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert page.locator('#plot line').count()>200
            if shots:
                page.screenshot(path=str(shots/f'{width}.png'),full_page=True)
        outcomes = page.evaluate("""cases => cases.map(c => {
          document.getElementById('venue').value=c.venue
          document.getElementById('method').value=c.method
          document.getElementById('delay').value=String(Number(c.delay)/5)
          document.getElementById('cost').value=c.fee+' + '+c.slip
          render()
          return [rows.length,avg(rows),document.getElementById('empty').hidden,
                  document.documentElement.scrollWidth<=innerWidth]
        })""",cases)
        for case,(n,value,hidden,fits) in zip(cases,outcomes,strict=True):
            assert n==int(case['n']) and hidden==bool(n) and fits
            if n:
                assert abs(value-float(case['net_bp']))<1e-8
        assert not failures,failures
        browser.close()
    print('PASS',len(cases),'costs, four widths, light and dark, local only')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('file',type=Path)
    p.add_argument('--shots',type=Path)
    args = p.parse_args()
    main(args.file,args.shots)
