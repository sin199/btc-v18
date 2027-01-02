// Optional DOM integration test. jsdom is test-only. Fetch is replaced with in-memory fixtures.
const {JSDOM, VirtualConsole}=require('jsdom'),fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync(process.argv[2],'utf8');
const failures=[],downloads=[],attempts=[];
const virtual=new VirtualConsole();virtual.on('jsdomError',e=>{failures.push(e.message);console.error(e.message.slice(0,160))});
const size={width:866,height:402};
const sample=1798701300000;
let offset=sample+8150-Date.now(),deny=false,stale=false,cross=false;
const market=async(url,opts)=>{
  const {hostname,pathname,searchParams:q}=new URL(url);
  attempts.push(pathname);
  if(deny)return new Response('',{status:403});
  const ok=hostname==='www.okx.com';
  assert.equal(opts.method,'GET');assert.equal(opts.credentials,'omit');
  const data=x=>Response.json(ok?{code:'0',data:x}:x);
  const now=Date.now()+offset;
  if(pathname.endsWith('/time'))return data(ok?[{ts:now}]:{serverTime:now});
  assert.equal(q.get(ok?'instId':'symbol'),ok?'BTC-USDT-SWAP':'BTCUSDT');
  if(pathname.endsWith('/trades')){
    const price=cross?50600:50865.7,ts=now-(stale?8000:300);
    return data([ok?{instId:'BTC-USDT-SWAP',ts,px:price,sz:1,tradeId:now}:{time:ts,price,qty:1,id:now}]);
  }
  if(pathname.endsWith('candles')||pathname.endsWith('/klines')){
    const end=+(q.get('after')||+q.get('endTime')+1);
    const rows=w.eval('DB.tape').filter(b=>b[0]<=end).slice(-Number(q.get('limit')));
    return data(rows.map(([t,o,h,l,c,v])=>[t-3e5,o,h,l,c,...(ok?[100,v,c*v,'1']:[v,t-1,c*v])]));
  }
  throw Error(pathname);
};
const dom=new JSDOM(html,{url:'https://example.org/',runScripts:'dangerously',pretendToBeVisual:true,virtualConsole:virtual,beforeParse(win){
  const ep=win.HTMLElement.prototype;
  Object.assign(win,{fetch:market,Response,TextEncoder,TextDecoder,AbortController,AbortSignal,Blob});
  Object.defineProperty(win,'crypto',{value:crypto});
  win.scrollTo=()=>{};ep.scrollIntoView=()=>{};
  Object.defineProperties(ep,{clientWidth:{get:()=>size.width},clientHeight:{get:()=>size.height}});
  win.Date.now=()=>Date.now()+offset;
  ep.getBoundingClientRect=()=>({top:60,left:100,width:160,height:80,bottom:140});
  win.document.elementFromPoint=()=>win.document.getElementById('liveStrip');
  win.HTMLDialogElement.prototype.showModal=function(){this.open=true};win.HTMLDialogElement.prototype.close=function(){this.open=false};
  win.URL.createObjectURL=b=>{downloads.push(b);return 'blob:test'}; win.URL.revokeObjectURL=()=>{};
  win.HTMLAnchorElement.prototype.click=function(){};
}});
const w=dom.window,d=w.document,id=k=>d.getElementById(k), find=k=>d.querySelector(k);
const tap=k=>{const b=find('[data-do="'+k+'"]');assert(b,k);b.click()};
const change=(k,v,type='change')=>{id(k).value=v;id(k).dispatchEvent(new w.Event(type,{bubbles:true}))};
const text=k=>id(k).textContent.replace(/\s+/g,' ');
const nav=k=>{w.history.replaceState(null,'','#'+k);w.dispatchEvent(new w.Event('hashchange'))};
const wait=ms=>new Promise(r=>setTimeout(r,ms));
async function until(cond,ms=3000){for(let i=0;i<ms/25;i++){if(cond())return;await wait(25)}throw Error('timeout: '+text('notice')+' '+text('direction')+' '+text('entry'));}
(async()=>{

  assert.match(text('direction'),/56.23%/);assert.equal(attempts.length,0);
  assert(find('#plot svg').outerHTML.length>8000);
  assert(!/NaN|Infinity|undefined/.test(id('board').innerHTML));
  tap('proof');assert.match(text('modal'),/L1/);tap('band');assert.match(text('modal'),/3,923/);tap('close');
  tap('snapshot');const snapshot=await downloads.pop().text();
  assert(snapshot.includes('历史回放') && snapshot.includes('56.23%') && !/undefined|NaN|Infinity/.test(snapshot));
  tap('theme');assert.equal(d.documentElement.dataset.theme,'dark');tap('theme');
  for (const width of [328,650,920,1220]){
    size.width=width;
    for (const m of [60,15,5]){
      tap('frame:'+m);assert(!/NaN|undefined/.test(id('plot').innerHTML));assert(find('#plot svg'));
    }
  }
  tap('layers');tap('opt:ma');assert.equal(d.querySelectorAll('#plot polyline').length,0);tap('opt:ma');
  change('progress',58,'input');assert.match(text('direction'),/偏空/);assert.match(text('market'),/05:50/);assert(!/未中/.test(find('#recent tbody tr').textContent));
  tap('prev');tap('next');tap('play');tap('play');tap('h:1');tap('h:2');tap('h:0');
  change('jump','87');assert.match(text('entry'),/等待开盘/);assert(!text('entry').includes('50,146'));
  tap('next');assert.match(text('entry'),/等待期触线/);
  change('jump','102');assert.match(text('entry'),/51,372.63/);tap('next');assert.match(text('entry'),/开盘超出价带/);
  change('progress','0','input');assert.match(text('recent'),/缺失/);assert(!/偏多|偏空/.test(text('direction')));
  tap('log');assert.match(text('history'),/76 \/ 136/);change('filter','plan');assert.equal(d.querySelectorAll('#history tbody tr').length,3);tap('csv');
  assert.equal((await downloads[0].text()).split('\r\n').length,10);
  tap('row:1798680600000');assert.match(text('modal'),/GitHub/);tap('seek:102');
  nav('validation');assert.match(text('validation'),/56.91%/);assert.match(text('validation'),/-13.95/);
  tap('fees:15');assert.match(text('validation'),/-29.95/);tap('trials');assert.equal(d.querySelectorAll('#trials tbody tr').length,12);
  find('#trials [data-do="page:1"]').click();tap('trialcsv');
  nav('case-102');assert.match(text('entry'),/等待开盘/);
  nav('case-171');assert.match(text('market'),/15:15/);assert.equal(attempts.length,0);
  nav('live');await until(()=>text('entry').includes('0.62×'));
  assert(attempts.includes('/api/v5/market/history-candles'));
  assert.match(text('direction'),/本机签发/);
  cross=true;await until(()=>text('direction').includes('撤回'));cross=false;
  tap('log');assert.match(text('history'),/已撤回/);
  nav('board');await until(()=>text('direction').includes('撤回'));
  offset+=120000;change('venue','bn');
  await until(()=>text('direction').includes('观察快照'));tap('log');assert.match(text('history'),/暂无符合/);
  stale=true;nav('board');await until(()=>text('notice').length);assert(!text('direction').includes('偏空'));
  stale=false;deny=true;tap('refresh');await until(()=>text('notice').includes('403'));
  const count=attempts.length;tap('mode:replay');tap('mode:live');await wait(50);assert.equal(attempts.length,count);
  tap('mode:replay');assert.equal(failures.length,0);
  // All direction outcomes are masked until the first verified trade.
  for(let i=0;i<240;i+=1) {
    const snap=w.eval('replay('+i+')');
    assert(snap.bars.every(b=>b.t<=snap.row.t));
    assert(snap.rows.every(r=>r.missing||(r.calls.every(c=>!c.end||c.end<=snap.now))));
  }
  console.log('PASS offline navigation, history, missing/deferred outcomes, shape, costs, exports, simulated live & refusal.');
  dom.window.close();
})().catch(e=>{console.error(e.message.slice(0,500),e.stack?.split('\n').slice(-4));dom.window.close();process.exitCode=1});
