"""Exercise the local standalone review and compiled V15–17 tab with no live HTTP."""
import gzip
import json
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import urlparse, parse_qs

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
out = Path(sys.argv[1]).resolve()
subprocess.run(["node", HERE/"build.mjs", out, "--with-tabs"],check=True)
raw = {p.name.split(".")[0]:json.loads(gzip.decompress(p.read_bytes()))
       for p in (HERE.parent/"v16-gates/inputs").glob("*.json.gz")}
at = 1797642520000

def route(req):
    u = urlparse(req.request.url)
    query = parse_qs(u.query)
    if u.hostname == "v16.test" and u.path == "/v16":
        return req.fulfill(path=out/"v16/index.html",content_type="text/html")
    def respond(x):
        return req.fulfill(json=x,headers={"Access-Control-Allow-Origin":"*"})
    if u.path == "/fapi/v1/time":
        return respond({"serverTime":at})
    if u.path == "/fapi/v2/ticker/price":
        return respond({"symbol":"BTCUSDT","price":"46220.7","time":at})
    if u.path.endswith("/klines") and query.get("interval",[""])[0]!="5m":
        kind = "spot" if u.hostname=="data-api.binance.vision" else {
            "1h":"hour","4h":"four","1d":"day","15m":"quarter"}[query["interval"][0]]
        rows = [b for b in raw[kind] if b[0]>=int(query["startTime"][0])
                and b[6]<=int(query["endTime"][0])]
        return respond(rows)
    # No new market requests. Non-V16 sources are intentionally unavailable.
    return req.abort()

def no_overflow(p):
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth"),p.viewport_size

with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path=shutil.which("chromium"),args=["--no-sandbox"])
    errors=[]
    page=b.new_page(viewport={"width":390,"height":844},timezone_id="UTC")
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.set_default_timeout(4500)
    page.set_content((out/"review.html").read_text())
    assert page.locator("#original").inner_text()=="观望"
    assert "偏多" in page.locator(".vs-title").inner_text()
    assert "46,380.0" in page.locator(".vs-hint").inner_text()
    page.screenshot(path=out/"phone.png",full_page=True)
    page.locator("#after summary").click()
    page.get_by_text("后续行情不足",exact=False).wait_for()
    page.locator("#confirmed").click()
    assert not page.locator("#outcomes").text_content()
    page.locator("#after summary").click()
    page.locator("#outcomes .score").first.wait_for()
    assert page.locator("#outcomes .score").count()==3
    assert "44,710.9" in page.locator("#outcomes").inner_text()
    assert "44,012.4" in page.locator("#outcomes .score").last.inner_text()
    assert page.locator("#outcomes").inner_text().count("命中")==3
    page.screenshot(path=out/"check.png",full_page=True)
    page.locator("#night").click()
    assert "趋势形成" in page.locator(".vs-title").inner_text()
    assert "偏多" in page.locator(".vs-title").inner_text()
    assert page.locator("#original").inner_text()=="观望"
    page.locator("#after summary").click()
    page.locator("#outcomes .score").first.wait_for()
    assert page.locator("#outcomes .score span:last-child").all_inner_texts()==["未中"]*3
    page.screenshot(path=out/"night.png",full_page=True)
    page.locator("#snapshot").click()
    page.locator("#stages summary").click()
    assert page.locator(".vs-row").count()==9
    assert '12-20 08:00' in page.locator("#stages details").inner_text()
    for w in [320,360,390,768,1024,1280]:
        page.set_viewport_size({"width":w,"height":900})
        no_overflow(page)
        if w==1024:
            page.screenshot(path=out/"wide.png",full_page=True)
        for k,stage,orig in [("prev","趋势形成","观望"),("confirmed","趋势确认","空"),
                             ("breakout","趋势形成","观望"),("next","趋势萌芽","观望")]:
            page.locator("#"+k).click()
            assert page.locator(".vs-title strong").inner_text()==stage
            assert page.locator("#original").inner_text()==orig
            assert page.locator("#stages details").get_attribute("open") is not None
            no_overflow(page)
    page.locator("#cursor").press("Home")
    assert page.locator("#prev").is_disabled()
    assert "12-12 09:15" in page.locator("#date").inner_text()
    page.locator("#cursor").press("End")
    assert page.locator("#next").is_disabled()
    page.set_viewport_size({"width":390,"height":844})
    page.add_init_script(f"Date.now=()=>{at}")
    page.route("**/*",route)
    page.goto("https://v16.test/v16")
    page.wait_for_timeout(500)
    if errors: print(errors)
    if not page.locator("#trendStages").is_visible():
        print(page.locator("#trendCard").inner_text())
    page.locator("#trendStages").wait_for(state="visible")
    assert page.locator("#trendAdx").inner_text()=="18.3 ↓"
    assert page.locator("#briefTrend").inner_text()=="观望"
    assert "趋势萌芽" in page.locator(".vs-title").inner_text()
    page.locator("#trendStages summary").click()
    page.locator("#trendCard").screenshot(path=out/"integrated.png")
    page.locator("#tabIntra").click()
    assert page.locator("#trendStages").is_hidden()
    page.locator("#tabConfirm").click()
    assert page.locator("#trendStages").is_hidden()
    page.locator("#tabTrend").click()
    for w in [320,390,1024]:
        page.set_viewport_size({"width":w,"height":900})
        no_overflow(page)
    page.evaluate("Date.now=()=>"+str(at+13000))
    page.locator("#trendStages").wait_for(state="hidden")
    assert not page.locator("#trendStages").text_content()
    assert page.locator("#trendDir").inner_text() in ("暂停","核对中")
    assert not errors,errors
    b.close()
    print("Standalone + V15–17 tab, 6 widths, phase changes, expired quote: PASS")
