import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import site from '../dist/server/index.js';
const page=await(await site.fetch(new Request('https://private.test/v16'))).text();
const file=await site.fetch(new Request('https://private.test/BTC-V16-Binance.xlsx'));
assert.deepEqual(Buffer.from(await file.arrayBuffer()),readFileSync('src/trend-review.xlsx'));
assert.equal((await site.fetch(new Request('https://private.test/v16',{method:'POST'}))).status,405);
const body=page.split('<script>')[0],code=page.split('<script>')[1].split('</script>')[0];
assert.equal((await site.fetch(new Request('https://private.test/v16/signals'))).status,200);
assert(!body.includes('<!--TREND_'));assert(body.includes('趋势 V16'));
assert.equal(body.match(/<article>/g).length,27);
const ids=[...body.matchAll(/ id="(\w+)"/g)].map(m=>m[1]);
assert.equal(new Set(ids).size,ids.length);
const nodes=Object.fromEntries(ids.map(id=>[id,{dataset:{},replaceChildren(){this.innerHTML=''}}]));
Object.defineProperty(nodes.trendPlan,'innerHTML',{get(){return this.html},set(html){this.html=html;delete nodes.trendGap;if(html.includes('id="trendGap"'))nodes.trendGap={}}});
let fetcher,clock;
const ctx={Date:class extends Date{static now(){return clock}},setTimeout(){},clearTimeout(){},AbortController,
 fetch:(...args)=>fetcher(...args),navigator:{},window:{location:{pathname:'/v16'},addEventListener(){}},
 document:{getElementById:id=>nodes[id],hidden:false,querySelectorAll:()=>[]}};
const lib=vm.runInNewContext(code.slice(0,code.lastIndexOf('initBinance();'))+`
;({V16,trendFeed,trendUI,
 async present(px,s){
  clockAt=Date.now();quote={at:clockAt-100,price:px};data={cut:clockAt-clockAt%F,info:{active:s?{s}:null},xs:[]};
  trendUI.clear();await trendUI.refresh(epoch)
 },
 change(px){quote={at:Date.now(),price:px};trendUI.render()},
 expire(){trendUI.render()}
})`,ctx);
lib.trendUI.bind();
assert(!nodes.trendCard.hidden&&nodes.signal.hidden);
nodes.tabIntra.onclick();assert(nodes.trendCard.hidden&&!nodes.signal.hidden);
nodes.tabTrend.onclick();assert(nodes.intradayBody.hidden);
assert.match(lib.trendUI.compareSides(1,-1),/分歧/);
assert.match(lib.trendUI.compareSides(-1,-1),/同向/);
assert.match(lib.trendUI.compareSides(0,0),/观望/);
assert.match(lib.trendUI.compareSides(null,-1),/等待/);
assert.equal(lib.V16.trail(1,200,{atr:4,mult:2.5}),190);
assert.equal(lib.V16.trail(-1,200,{atr:4,mult:3}),212);
console.log('PASS V16 route, 27 records, timeframe tabs, divergence and stop symmetry');
if(!process.argv[2])process.exit(0);
const {input,H,F,D,B,Q}=createRequire(import.meta.url)(process.argv[2]);
const frames=new Map();let prev;
const replay=lib.V16.run(input,r=>{
 if(prev?.live&&r.live){
  assert.equal(r.live.t,prev.live.t);assert(r.live.s*(r.live.stop-prev.live.stop)>=0)
 }
 prev=r;frames.set(r.t,r)
});
assert.equal(replay.events.length,27);
assert(!frames.get(input.start).d);
assert(frames.get(lib.V16.origin+200*D).d);
assert.throws(()=>lib.V16.run({...input,cut:input.cut-Q}),/收盘/);
assert.throws(()=>lib.V16.run({...input,spot:input.spot.slice(0,-1)}),/收盘/);
assert.throws(()=>lib.V16.run({...input,spot:input.spot.map((x,i)=>i?x:{...x,buy:x.v+1})}),/主动成交/);
let test='';
fetcher=async(path,options)=>{
 const u=new URL(path),q=u.searchParams;
 const spot=u.hostname==='data-api.binance.vision';
 assert(spot||u.hostname==='fapi.binance.com');assert.equal(options.credentials,'omit');
 assert.equal(q.get('symbol'),'BTCUSDT');
 const send=(rows,status=200)=>({ok:status===200,status,json:async()=>rows});
 if(u.pathname.endsWith('fundingRate'))return send([{symbol:'BTCUSDT',fundingRate:'.01',fundingTime:clock-9*H}]);
 if(u.pathname.endsWith('openInterestHist'))return send([],503);
 const interval=q.get('interval'),a=Number(q.get('startTime')),b=Number(q.get('endTime'));
 const [bars,step]=({'4h':[input.four,B],'1d':[input.day,D],'1h':[spot?input.spot:input.hour,H],'15m':[input.quarter,Q]})[interval];
 if(spot&&test==='block')return send([],451);
 assert(a>=bars[0].t&&b<clock);
 const out=bars.slice((a-bars[0].t)/step,(b+1-bars[0].t)/step).map(r=>[r.t,r.o,r.h,r.l,r.c,r.v||1,r.t+step-1,r.q,1,r.buy,0,0]);
 if(test==='gap'&&interval==='15m')out.pop();
 if(test==='bad'&&interval==='1h'&&spot)out.at(-1)[9]=null;
 return send(out)
};
const points=new Set([input.cut]);
for(const e of replay.events)if(e.t>lib.V16.origin+90*D){
 for(const t of [e.t-Q,e.t,e.t+Q,e.end-Q,e.end,e.end+Q])points.add(t)
}
for(const t of points){
 clock=t+15000;
 const r=await lib.trendFeed.load(t),target=frames.get(t);
 assert.equal(r.t,t);
 for(const k of ['live','a','d','h','c'])assert.deepEqual(r[k],target[k],new Date(t).toISOString()+' '+k)
}
console.log('PASS',points.size,'phone restarts match continuous simulation, no lookahead, no relaxed trailing lines');
for(const e of [1,-1].map(s=>replay.events.find(r=>r.t>lib.V16.origin+100*D&&r.s===s)).sort((a,b)=>a.t-b.t)){
 const s=e.s;
 clock=e.t+15000;await lib.present(e.price,-s);
 assert.equal(nodes.trendDir.textContent,s>0?'多':'空',nodes.trendWhy.textContent);
 assert.match(nodes.agreement.textContent,/分歧/);assert.match(nodes.trendPhase.textContent,/已确认/);
 assert.match(nodes.trendGap.textContent,/距跟踪线/);lib.change(e.initial);assert.match(nodes.trendGap.textContent,/等 15/);
 clock+=13000;lib.expire();assert(!nodes.trendGap);assert.equal(nodes.trendPlan.html,'')
}
clock=input.cut+15000;await lib.present(frames.get(input.cut).c,1);assert.equal(nodes.trendDir.textContent,'观望');
for(test of ['gap','block','bad']){
 await lib.present(frames.get(input.cut).c,1);
 assert.equal(nodes.trendDir.textContent,'暂停');assert.equal(nodes.briefIntra.textContent,'多');assert.equal(nodes.trendPlan.html,'')
}
console.log('PASS historical long, short, wait, price/volume expiry, spot outage, 451 and missing bars');
