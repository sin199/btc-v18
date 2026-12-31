"""Run on the self-contained replay with system Chromium, no network."""
from pathlib import Path
from playwright.sync_api import sync_playwright
import shutil
import sys

FILE=Path(__file__).resolve().with_name('V23-F8.html')


def check(browser,width):
    page=browser.new_page(viewport={'width':width,'height':850},locale='zh-CN',offline=True)
    errors=[]
    page.on('pageerror',lambda exc:errors.append(str(exc)))
    page.set_content(FILE.read_text(),wait_until='load')
    def text(selector):
        return page.locator(selector).inner_text()
    def fits():
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    assert not errors,errors
    fits()
    assert text('#stamp')=='12-31 16:50 北京时间'
    assert text('#count').endswith('0 / 3')
    assert '逆势看反弹' in text('#reason')
    assert text('#price')=='51,035.1'
    assert '50,851.0' in text('#rows')
    if len(sys.argv)>1 and width==390:
        page.screenshot(path=sys.argv[1],full_page=True)
    page.locator('#next').click()
    assert '16:55' in text('#stamp')
    page.locator('#prev').click()
    for venue in ['bn','okx']:
        page.locator(f'#venue [data-v="{venue}"]').click()
        for delay in ['5','0']:
            page.locator(f'#delay [data-v="{delay}"]').click()
            for mode in ['fixed','broken','miss','all']:
                page.select_option('#filter',mode)
                assert page.locator('#filter').input_value()==mode
                fits()
                page.locator('#scrub').press('Home')
                assert page.locator('#prev').is_disabled()
                page.locator('#scrub').press('End')
                assert page.locator('#next').is_disabled()
                if mode=='miss':
                    for tr in page.locator('#rows tr').all():
                        row=tr.locator('td').all_text_contents()
                        assert row[1]!='观望' and row[1][-1]!=row[4]
                assert 'NaN' not in text('body')
    page.click('#reset')
    assert text('#count').endswith('0 / 3')
    assert not errors,errors
    page.close()


if __name__=='__main__':
    with sync_playwright() as p:
        b=p.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
        for width in (320,390,980):
            check(b,width)
        print('PASS offline replay, 3 widths, both venues, 2 clocks and 4 filters')
        b.close()
