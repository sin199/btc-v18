"""Optional offline worksheet checks. Requires Playwright and system Chromium."""
from pathlib import Path
from shutil import which
import pandas as pd
from playwright.sync_api import sync_playwright
from boundary import quote

folder = Path(__file__).resolve().parent
records = pd.read_csv(folder/"results/calls.csv")
examples = records.query("phase == 'main'").groupby(["venue","s"]).head(1)
with sync_playwright() as runner:
    browser = runner.chromium.launch(executable_path=which("chromium"))
    errors = []
    page = browser.new_page(offline=True)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda req: errors.append(req.url))
    page.set_content((folder/"worksheet.html").read_text())
    text = lambda sel: page.locator(sel).inner_text()
    for width in [320,375,430,1024]:
        page.set_viewport_size(dict(width=width, height=850))
        for row in examples.itertuples():
            page.click("#"+row.venue)
            page.click("#long" if row.s > 0 else "#short")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            val = float(text("#quote").replace(",",""))
            assert abs(val-row.Response_bound)<.02
            assert abs(float(text("#ev").split()[0])-row.Response_expected_bp)<.01
            assert text(".center")+" bp" == text("#ev")
            assert page.locator("#table td").count() == 9
            for p in (0,40,100):
                page.fill("#prob",str(p))
                expected = quote(row.s,row.c1,round(row.Response_favorable,2),
                                 round(row.Response_unfavorable,2),p/100)
                assert abs(float(text("#quote").replace(",",""))-expected["bound"])<.01
            page.fill("#prob","101")
            assert text("#quote") == "—" and not text("#table")
            page.click("#reset")
            assert text("#quote") != "—"
    page.click("#long")
    for key, value in dict(price=100, good=101, bad=99, fee=0, slip=0, prob=50).items():
        page.fill("#"+key, str(value))
    assert text("#quote")=="100.00" and text("#ev")=="0.00 bp" and text("#required")=="50.00%"
    page.fill("#price","")
    assert text("#quote")=="—"
    assert not errors, errors
    browser.close()
print("PASS 4 widths, 4 archive samples, edge probabilities, reset, invalid inputs and zero costs")
