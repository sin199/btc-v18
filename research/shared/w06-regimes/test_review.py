"""Optional offline Chromium test of the event explorer, including all printed counts."""
import argparse
import csv
from pathlib import Path
import shutil

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent


def main(path,shots):
    failed = []
    with (HERE/'timing/miss.csv').open() as stream:
        expected = [r for r in csv.DictReader(stream) if r['phase']=='main']
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        page = browser.new_page(viewport={'width':1050,'height':940},offline=True,locale='zh-CN')
        page.on('pageerror',lambda e:failed.append(str(e)))
        page.on('request',lambda req:failed.append(req.url))
        page.set_content(path.read_text())
        if shots:
            page.screenshot(path=str(shots/'wide.png'),full_page=True)
        for k in ['bn','okx']:
            page.select_option('#venue',k)
            for lead in (0,1):
                page.select_option('#lead',str(lead))
                for label in ['Neutral','Daily98']:
                    record = next(r for r in expected if r['venue']==k and r['minutes']==str(10*lead)
                                  and r['method']==label)
                    columns = ['hit','below','cooldown','opposite','no_window','missing','tie','used']
                    counts = page.evaluate("""off=>why.map((_,i)=>data.rows[$('venue').value]
                         .filter(r=>r.why[off]===i).length)""",lead+2*(label=='Daily98'))
                    assert counts==[int(record[col]) for col in columns]
                    assert sum(counts)==int(record['events'])
                for s in ('1','-1','0'):
                    page.select_option('#side',s)
                    assert page.locator('#events').input_value()=='0'
                    page.locator('#next').click()
                    assert page.locator('#events').input_value()=='1'
                    page.locator('#prev').click()
                    assert page.locator('#events').input_value()=='0'
        page.locator('.row').filter(has_text='冷却拦截').click()
        assert '冷却' in page.locator('tbody').text_content()
        page.locator('.row').filter(has_text='命中').click()
        assert '★' in page.locator('tbody').text_content()
        page.emulate_media(color_scheme='dark')
        for w in (736,390,320):
            page.set_viewport_size({'width':w,'height':860})
            assert page.evaluate('document.documentElement.scrollWidth')<=w
            if shots and w==390:
                page.screenshot(path=str(shots/'narrow.png'),full_page=True)
        assert not failed,failed
        browser.close()
    print('Verified 515 events, both clocks, 8 reason distributions and offline controls.')


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('file',type=Path)
    p.add_argument('--shots',type=Path)
    a = p.parse_args()
    main(a.file,a.shots)
