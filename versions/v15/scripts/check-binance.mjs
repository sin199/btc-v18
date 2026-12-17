import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import site from '../dist/server/index.js';
const ref=createRequire(import.meta.url)('../src/muse-v15.txt');
ref.verify();
const request=path=>site.fetch(new Request('https://private.test'+path));
const page=await(await request('/v15/signals')).text(),wk=await(await request('/v15/kronos.js')).text();
assert.equal(page,await (await request('/')).text());
assert((await (await request('/v14')).text()).includes('OKX 永续'));
assert(page.includes('币安 U 本位永续')&&page.includes('Kronos 对照')&&page.includes('V15'));
assert(!page.includes('readOKX')&&!page.includes('www.okx.com')&&!page.includes('436 / 782'));
const js=page.split('<script>')[1].split('</script>')[0];
new vm.Script(js);new vm.Script(wk);
const nodes=Object.fromEntries(Array.from(page.matchAll(/ id="([a-zA-Z]+)"/g),([,id])=>[id,{dataset:{},replaceChildren(){this.innerHTML=''}}]));
const ctx={document:{getElementById:id=>nodes[id],hidden:false,querySelectorAll:()=>[]},navigator:{},localStorage:{getItem(){return null},setItem(){}},setTimeout,clearTimeout,AbortController};
const lib=vm.runInNewContext(js.slice(0,js.lastIndexOf('initBinance();'))+` ;({
 market:MARKET,tick,candles,feedBars,inspect,binancePath,compare,dayStart,replayDay,book10,calibrate,pairOf,
 simulate(z,q,at){skew=at-Date.now();clockAt=Date.now();kPaused=true;series=z;quote=q;reconcile();return data},
 pause(msg){quote=null;series=null;quoteReason=msg;reconcile()},
 restore(k){results.set(k.cut,k);kView()},
 stale(){skew+=13000;reconcile()}
})`,ctx);
const F=300000,H=3600000,D=86400000;
assert.equal(lib.market,'BTCUSDT');assert.equal(lib.binancePath('trade'),'v2/ticker/price?symbol=BTCUSDT');
assert.match(lib.binancePath('hist-idx-1797379200000-260'),/v1\/indexPriceKlines\?pair=BTCUSDT&interval=5m&startTime=1797301200000&endTime=1797379199999&limit=260/);
assert.throws(()=>lib.binancePath('hist-bad-1797379200000'));
assert.throws(()=>lib.tick({symbol:'BTCUSDT',price:123,time:1797379200000},1797379213000),/过期/);
assert.throws(()=>lib.tick({symbol:'BTCUSD',price:123,time:1797379200000},1797379201000),/合约/);
lib.pause('币安校时 HTTP 451');
assert.equal(nodes.direction.textContent,'暂停');assert.match(nodes.warning.textContent,/受限/);
const ids=new Set(Object.keys(nodes));for(const [,id] of js.matchAll(/(?:put|\$)\('([A-Za-z]+)'/g))assert(ids.has(id),'unknown id '+id);
console.log('PASS V15 routes / strict USD-M / price isolation / expiry / offline guard');
if(!process.argv[2])process.exit(0);
const series=JSON.parse(readFileSync(process.argv[2]));
const end=series.swap.at(-1)[0]+F;
let num=0;
async function read(key){
 const url=new URL('https://fapi.binance.com/fapi/'+lib.binancePath(key));
 const p=url.searchParams;
 const kind=url.pathname.endsWith('markPriceKlines')?'mark':url.pathname.endsWith('indexPriceKlines')?'idx':p.get('interval')==='5m'?'swap':'hour';
 assert.equal(p.get(kind==='idx'?'pair':'symbol'),'BTCUSDT');
 const sub=series[kind].filter(a=>a[0]>=+p.get('startTime')&&a[0]<=+p.get('endTime'));num++;
 assert.equal(sub.length,+p.get('limit'));return sub
}
const z=await lib.feedBars(end,read);
assert.equal(num,4);assert.equal(z.xs.length,260);assert.equal(z.hs.length,180);
assert.equal(z.xs.at(-1).c,+series.swap.at(-1)[4]);
assert.equal(z.xs.at(-1).index,+series.idx.at(-1)[4]);
assert.equal(z.xs.at(-1).mark,+series.mark.at(-1)[4]);
assert(Math.abs(z.ofi-(2*+series.swap.at(-1)[9]/+series.swap.at(-1)[5]-1))<1e-10);
const confirm=series.swap.slice(-2);
assert.equal(lib.candles(confirm,end-F,F,1,'swap')[0].t,end-2*F);
assert.throws(()=>lib.candles(confirm.slice(0,1),end,F,2,'swap'),/未连续/);
assert.throws(()=>lib.candles([...confirm,...confirm],end,F,2,'swap'),/重复/);
let targets=[],count=0;
for(let j=0;j<7;j++){
 const day=await lib.replayDay(z,lib.dayStart(end)-D*j,read);
 for(const r of day.rows){
  const cut=r.t;
  const h=await lib.feedBars(cut,read);
  const raw=ref.infer(h.xs,h.hs);
  assert.equal(raw.call,r.s);assert.equal(raw.t,r.t);
  const row=series.swap.find(a=>a[0]===r.t-F);
  assert.equal(r.price,+row[4]);if(r.due<=end)assert.equal(r.finish,+series.swap.find(a=>a[0]===r.due-F)[4]);
  if(!targets.some(x=>x.r.s===r.s))targets.push({h,r});
  count++
 }
}
console.log('Archive replay',count,'signals, all match shipped model');assert.equal(targets.length,2);
const q=z=>lib.tick({symbol:'BTCUSDT',price:z.xs.at(-1).c,time:z.cut+14500},z.cut+15000);
lib.simulate(null,q(z),z.cut+15000);
assert.notEqual(nodes.quote.textContent,'—');
for(const {h,r} of targets){
 const out=lib.simulate(h,q(h),h.cut+15000);
 assert(out,nodes.reason.textContent);
 assert.equal(nodes.direction.textContent,r.s===1?'多':'空');assert.equal(nodes.badge.textContent,'已确认');
 assert.match(nodes.plan.innerHTML,/收盘失效/);
 assert.equal(nodes.connection.textContent,'币安已连接')
}
const {h,r}=targets.at(-1);
if(process.argv[3]){
 const weights=process.argv[3];
 const wc={self:{},TextDecoder,TextEncoder,crypto,atob,setTimeout,clearTimeout,AbortController,
  fetch:async (u,opt)=>{
    assert(u.startsWith('https://huggingface.co/NeoQuasar/'));
    const name=u.split('/')[4];assert(['Kronos-small','Kronos-Tokenizer-base'].includes(name));
    return new Response(readFileSync(weights+'/'+name+'.safetensors'))
  }};
 const w=vm.runInNewContext(wk+';({calculate})',wc);
 const bars=h.xs.slice(-144).map(b=>[b.t,b.o,b.h,b.l,b.c,b.v,b.q]);
 const b=await w.calculate(bars);
 const nodeRef=createRequire(import.meta.url)(process.argv[3]+'/../../v15.cjs');
 const expected=await nodeRef.workerPredict(bars,24000);
 assert.deepEqual({...b,final:[...b.final]},expected);
 const pair=lib.compare(r,b);assert(['agree','disagree','flat'].includes(pair.tag));
 lib.restore(b);
 assert.match(nodes.paired.textContent,/同向|分歧|持平/);
 console.log('Kronos 16 paths match Muse runtime using identical Binance inputs',r.t,pair.tag)
}
lib.stale();assert.equal(nodes.direction.textContent,'暂停');assert.equal(nodes.quote.textContent,'—');
assert.equal(nodes.paired.textContent,'等待主信号');
let neutral=false;
for(let i=0;i<15;i++){
 const quiet=await lib.feedBars(end-F*i,read);
 if(!lib.inspect(quiet).active){
  const view=lib.simulate(quiet,q(quiet),quiet.cut+15000);
  assert(view,nodes.reason.textContent);
  assert.equal(nodes.direction.textContent,'观望');neutral=true;break
 }
}
assert(neutral);
console.log('PASS long, short, neutral, duplicate, incomplete, stale, price only and native-hour checks');
// Simulate an app launch with matching clock and a valid ticker, and with an isolated bar outage.
// Production uses no replay data in this feed.
for(const failIdx of [false,true]){
 const history=[], time=end+15000;
 const clockClass=class extends Date {static now(){return time}};
 const ui={...ctx,Date:clockClass,navigator:{connection:{saveData:true}},document:{...ctx.document,addEventListener(){}},window:{addEventListener(){}},setInterval(){},setTimeout(){return 0},clearTimeout(){}};
 ui.fetch=async input=>{
  const u=new URL(input);assert.equal(u.hostname,'fapi.binance.com');history.push(u.pathname);
  const path=u.pathname.split('/').at(-1);
  const send=(data,status=200)=>new Response(JSON.stringify(data),{status});
  if(path==='time')return send({serverTime:time});
  if(path==='price')return send({symbol:'BTCUSDT',time:time-200,price:series.swap.at(-1)[4]});
  if(path==='depth')return send({},503);
  if(path==='indexPriceKlines'&&failIdx)return send({},502);
  const kind=path==='indexPriceKlines'?'idx':path==='markPriceKlines'?'mark':u.searchParams.get('interval')==='1h'?'hour':'swap';
  return send(series[kind].filter(r=>r[0]>=+u.searchParams.get('startTime')&&r[0]<=+u.searchParams.get('endTime')))
 };
 vm.runInNewContext(js,ui);
 await new Promise(resolve=>setTimeout(resolve,120));
 assert.equal(nodes.quote.textContent,'44,281.3');
 assert(history.includes('/fapi/v1/time'));assert(history.includes('/fapi/v2/ticker/price'));
 if(!failIdx){
  assert.equal(nodes.connection.textContent,'币安已连接',nodes.reason.textContent);
  assert.equal(nodes.dayBody.hidden,false,nodes.dayStatus.textContent)
 }else{
  assert.equal(nodes.direction.textContent,'暂停');
  assert.match(nodes.reason.textContent,/指数.*502/);
  assert.equal(nodes.dayBody.hidden,true)
 }
}
console.log('PASS startup, archived futures data, no exchange mixing, isolated HTTP 502 leaves valid ticker visible');
