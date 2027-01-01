"""Optional Playwright smoke test in a fresh local, offline browser context."""
from pathlib import Path
import shutil
import sys
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parent
with sync_playwright() as pw:
    chrome = pw.chromium.launch(executable_path=shutil.which('chromium'),headless=True)
    page = chrome.new_page(viewport={'width':390,'height':860},offline=True)
    errors = []
    page.on('pageerror',lambda err: errors.append(str(err)))
    page.set_content((root/'BTC-15m.html').read_text())
    def check():
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        assert page.locator('#chart path').count()>2
        assert 'NaN' not in page.locator('body').inner_text()
    check()
    assert '漏报' in page.inner_text('#note')
    for i in range(3):
        page.select_option('#filter',str(i))
        check()
        if i==1:
            assert '50,927.9' in page.inner_text('#figures') and '先触止损' in page.inner_text('#title')
        if len(sys.argv)>1:
            page.emulate_media(media="screen")
            page.pdf(path=str(Path(sys.argv[1])/f'case-{i}.pdf'),width="390px",
                     height=str(page.evaluate("document.documentElement.scrollHeight")+4)+"px",
                     print_background=True)
            page.screenshot(path=str(Path(sys.argv[1])/f'btc-case-{i}.png'),full_page=True)
    for width in (360,820):
        page.set_viewport_size({'width':width,'height':860})
        for v in ('okx','bn'):
            page.select_option('#venue',v)
            for mode in ('screen','all','turn'):
                page.click('#'+mode)
                for i in range(page.locator('#filter option').count()):
                    page.select_option('#filter',str(i))
                    page.click('#reveal')
                    check()
                    page.click('#next')
                    page.click('#reveal')
                    page.click('#prev')
                    check()
    assert not errors,errors
    chrome.close()
print('passed offline replay')
