// All data here are synthetic. No exchange access, signal generation or external writes.
import assert from 'node:assert/strict';
import {createLedger, horizons, step, grace} from './live/ledger.mjs';
import {enrolled, offsets, point, pointKey, readPoint, fromPage, reviewTiming} from './live/timing.mjs';
import {createTimingStore} from './live/timing-store.mjs';
import {createTimingQueue} from './live/timing-queue.mjs';
import {createTimingDesk} from './live/timing-desk.mjs';

const bar=1798528200000, min=60000;
const db=new Map(), storage={get length(){return db.size;},getItem:k=>db.get(k)??null,
  key:i=>[...db.keys()][i],setItem:(k,v)=>db.set(k,v)};
const ledger=createLedger(storage);
function make(i,shown=[1,-1,1],{venue='okx',version=1,seen=6000}={}) {
  const t=bar+i*step;
  const guard={version:'V23-G2', shown, limitBp:15, reasons:shown.map(n=>n?'agree':'split'),
    d6:{version:'V23-D6',venue,t,scores:[.3,-.1,.4],cuts:[.1,.1,.1]},
    local:{version:'V23-L1',venue,t,scores:shown.map(n=>n*.2)}};
  const p={t,venue,version:'V23-D1',hourSide:-1,horizons,guard,
    directions:[1,-1,1],agreement:[true,true,true],timingVersion:version};
  return ledger.issue(p,{venue,t:t+seen-110,receivedAt:t+seen-100,price:50000,trade_id:200},t+seen);
}
const origin=make(0), old=make(-1,undefined,{version:0}), other=make(0,undefined,{venue:'bn'});
const start=origin.firstVisibleAt, last=start+68*min;
const targets=[2,5,10,15,20,25,32,35,40,47,50,55,62,65];
assert.equal(enrolled(old,'okx'),false);
assert.equal(enrolled(origin,'okx'),true);
assert.equal(enrolled(origin,'bn'),false);
assert.equal(enrolled({...origin,guard:{...origin.guard,version:'V23-G1'}},'okx'),false);
assert.equal(enrolled({...origin,firstVisibleAt:start+1},'okx'),false);
assert.equal(enrolled({...origin,quote:{...origin.quote,t:start-5001}},'okx'),false);
assert.equal(ledger.find('okx',bar).timingVersion,1);
assert.equal('timingVersion' in ledger.find('okx',bar-step),false);
assert.deepEqual(offsets(origin),targets);
assert.deepEqual(offsets(make(1,[0,0,0])),[]);
assert.deepEqual(offsets(make(2,[1,0,0])),[2,5,10,15,20,25,32,35]);
assert.deepEqual(offsets(make(3,[0,-1,0])),[2,5,10,15,20,25,35,40,47,50]);
assert.notEqual(pointKey(origin,2),pointKey(other,2));
assert.notEqual(pointKey(origin,2),pointKey({...origin,firstVisibleAt:start+1},2));

const moves={2:10,5:-25,10:200,15:100,20:-50,25:25,30:30,32:10,35:-50,
  40:10,45:-20,47:-20,50:0,55:0,60:0,62:12,65:50};
function trade(offset,patch={},issue=origin) {
  const at=issue.firstVisibleAt+offset*min, id=1000+10*offset;
  return {venue:issue.venue,t:at+1,price:50000+(moves[offset]??0),trade_id:id,
    previous_trade_id:id-1,previous_t:at-1,receivedAt:at+40,...patch};
}
function proof(k,patch={},issue=origin) {
  return point(issue,k,trade(k,patch,issue),issue.firstVisibleAt+k*min+100,'query');
}
const p=proof(2), target=start+2*min;
assert.deepEqual(readPoint(origin,2,p),p);
assert.throws(()=>readPoint(origin,5,p));
assert.throws(()=>readPoint(other,2,p));
assert.throws(()=>readPoint(origin,2,{...p,due:p.due-1}));
assert.throws(()=>readPoint(origin,2,{...p,checkedAt:target+10}));
assert.throws(()=>readPoint(old,2,p));
assert.throws(()=>proof(30));
for(const wrong of [{venue:'bn'},{t:target-1},{previous_t:target},
    {previous_trade_id:1018},{trade_id:199,previous_trade_id:198},{receivedAt:target},
    {price:0},{trade_id:'1020'},{t:target+grace+1,receivedAt:target+grace+1}]) {
  assert.throws(()=>point(origin,2,trade(2,wrong),target+grace+1,'query'));
}
for(const t of [target,target+grace]) {
  assert.equal(point(origin,2,trade(2,{t,receivedAt:t}),t,'query').trade.t,t);
}
const tick=(id,t,venue='okx')=>({trade_id:id,t,receivedAt:target+50,price:50010,venue});
const a=tick(1019,target-1), b=tick(1020,target+1), c=tick(1021,target+1);
const found=fromPage(origin,2,[a,b,c],target+60);
assert.equal(found.trade.trade_id,1020);
assert.equal(found.trade.previous_t,target-1);
assert.equal(found.source,'recent');
for(const before of [[b,c],[a,c],[c,b,a],[a,b,b],[a,{...b,venue:'bn'}],[a,{...b,price:NaN}]]) {
  assert.equal(fromPage(origin,2,before,target+60),null);
}
assert.equal(fromPage(origin,2,[a,b],target+5000),null);
assert.equal(fromPage(origin,2,[a,b],target+10),null);
console.log('PASS tagged future receipts only, aligned milliseconds, consecutive real trade IDs, venue, outage, ties');

const memory=()=>createTimingStore({factory:()=>{throw Error('disabled');}});
const store=memory();
assert.equal((await store.ready).state,'memory');
const report=(now=last,more=[],get=store.get,detail=false)=>
  reviewTiming([old,other,origin,...more,origin].reverse(),'okx',ledger.answer,get,now,detail);
const before=report(start-1);
assert.equal(before.enrolled,0);
assert.equal(report(start).expires,target+grace+1);
assert.equal(report(target+grace).all[0].clocks[1].pending,1);
assert.equal(report(target+grace+1).all[0].clocks[1].missing,1);
assert.equal(report().all[0].clocks[0].missing,1);
for(const call of origin.calls) {
  ledger.settle(origin,call,trade(call.minutes),call.due+100);
}
ledger.withdrawCall(origin,origin.calls[1],start+500,'撤回',
  {venue:'okx',trade_id:222,t:start+300,receivedAt:start+400,price:50100});
ledger.withdraw(origin,start+1000,'观察中断');
assert.equal(report().all[0].clocks[0].correct,1);
assert.equal(report().all[1].clocks[0].correct,1); // prior call withdrawal retained
assert.equal(report().all[0].matched,0);
assert.equal(report().all[0].clocks[0].matchedCorrect,0);
assert.equal(report().all[0].fixedCount,0);
for(const k of targets) assert.equal(store.add(origin,proof(k)),true);
assert.equal(store.add(origin,proof(2)),false);
assert.equal(report(target-1).all[0].clocks[1].pending,1);
assert.equal(report(start+35*min+99).all[0].matched,0);
assert.equal(report(start+35*min+100).all[0].matched,1);
const r=report(last,[],store.get,true);
assert.equal(r.enrolled,1);
assert.equal(r.records.length,1);
assert.deepEqual(r.records[0].proofs.map(p=>p.offset).sort((a,b)=>a-b),targets);
assert.deepEqual(r.all,r.separate);
assert.deepEqual(r.all.map(h=>h.clocks.map(c=>c.correct)),[[1,0,0],[1,1,0],[0,1,1]]);
assert.deepEqual(r.all.map(h=>h.clocks.map(c=>c.matchedUp)),[[1,0,0],[0,0,1],[0,1,1]]);
assert.deepEqual(r.all.map(h=>h.clocks.map(c=>c.matchedDown)),[[0,0,1],[1,1,0],[0,0,0]]);
assert.equal(r.all[2].matched,1);
assert.equal(r.all[2].paths,1);
assert.equal(r.all[0].fixedCount,1);
for(const [a,b] of [[r.all[0].bestBp,40],[r.all[0].worstBp,10],[r.all[1].bestBp,10],
    [r.all[1].worstBp,40],[r.all[0].net14Bp,6],[r.all[0].net30Bp,-10],[r.all[1].net14Bp,-34]]) {
  assert.ok(Math.abs(a-b)<1e-8);
}
const gap=report(last,[],(i,k)=>k===25?null:store.get(i,k));
assert.equal(gap.all[0].matched,1);
assert.equal(gap.all[0].fixedCount,1);
assert.equal(gap.all[0].paths,0);
assert.equal(gap.all[0].bestBp,null);
const absent=report(last,[],(i,k)=>k===5?null:store.get(i,k));
assert.equal(absent.all[0].matched,0);
assert.equal(absent.all[0].clocks[2].missing,1);
assert.equal(absent.all[0].clocks[0].correct,1);
assert.equal(absent.all[0].clocks[0].matchedCorrect,0);
assert.equal(absent.all[0].fixedCount,1);
const early=make(7,[1,0,0],{seen:21109}), exact=make(8);
assert.equal(report(last,[early]).separate[0].issued,1);
assert.equal(report(last,[early,exact]).separate[0].issued,2);
const watch=make(9,[0,0,0]), after=make(10);
const subset=reviewTiming([after,watch],'okx',ledger.answer,store.get,last);
assert.equal(subset.all[0].issued,1);
assert.equal(subset.separate[0].issued,0);
assert.equal(store.add(origin,proof(2,{price:59999})),false);
assert.equal(store.get(origin,2),null);
assert.equal(store.status().invalid,1);
console.log('PASS delayed denominators, verified vs pending vs missing, adverse and favorable paths, same rows, spacing, conflicts');

const current=()=>ledger.find('okx',bar);
let available=true, active=true, now=target+2000, calls=0;
const priceStore=memory();
const opts={store:priceStore,active:()=>active,clock:()=>now,find:()=>available?current():null,
  settlement:async()=>{calls++;return trade(2);}};
const queue=createTimingQueue(opts);
queue.bind('okx',[origin],start);
await queue.pulse('bn',true);
await queue.pulse('okx',false);
active=false;
await queue.pulse('okx',true);
queue.consume('okx',[a,b],now);
assert.equal(priceStore.has(origin,2),false);
active=true;
queue.consume('okx',[a,b],now);
await queue.pulse('okx',true);
assert.equal(calls,0);
assert.equal(priceStore.get(origin,2).source,'recent');
const requests=memory();
let release;
const one=createTimingQueue({...opts,store:requests,settlement:async()=>{
  calls++;
  return new Promise(resolve=>{release=resolve;});
}});
one.bind('okx',[origin],start);
const pending=one.pulse('okx',true);
await one.pulse('okx',true);
assert.equal(calls,1);
available=false;
release(trade(2));
await pending;
assert.equal(requests.has(origin,2),false);
available=true;
now=target+6000;
const complete=one.pulse('okx',true);
release(trade(2));
await complete;
assert.equal(requests.get(origin,2).source,'query');
const retry=createTimingQueue({...opts,store:memory(),settlement:async()=>{calls++;return null;}});
retry.bind('okx',[origin],start);
await retry.pulse('okx',true);
assert.equal(calls,3);
retry.suspend();
retry.bind('bn',[other],now);
retry.bind('okx',[origin],now);
await retry.pulse('okx',true);
assert.equal(calls,3);
const temporary=memory(), missing=createTimingQueue({...opts,store:temporary,
  settlement:async()=>{calls++;throw Error('行情接口 HTTP 429');}});
missing.bind('okx',[origin],now);
await missing.pulse('okx',true);
now+=60000;
await missing.pulse('okx',true);
assert.equal(calls,4);
const stale=createTimingQueue({...opts,store:temporary,find:()=>other});
stale.bind('bn',[other],now);
await stale.pulse('bn',true);
assert.equal(calls,4);
console.log('PASS no lookup for captured ticks, inactive pages, expired raw pages or deleted receipts, one job, rate limits');

const elements=new Map();
function byId(id) {
  if(!elements.has(id)) elements.set(id,{textContent:'',hidden:false,setAttribute(k,v){this[k]=v;}});
  return elements.get(id);
}
byId('timing-panel').open=true;
const desk=createTimingDesk({...opts,byId,factory:()=>null});
const source={issues:[origin],answer:ledger.answer};
desk.bind('okx',source,'all',start);
assert.match(byId('timing-storage').textContent,/本页/);
desk.receive('okx',[a,b],target+100);
desk.pulse('okx',last,false);
assert.equal(desk.exportTiming('okx',[origin],ledger.answer,last).asOf,last);
assert.equal(desk.exportTiming('okx',[origin],ledger.answer,last).records[0].proofs.length,1);
assert.equal(byId('timing-2-missing').textContent,'1');
assert.equal(byId('timing-1-verified').textContent,'0');
byId('timing-45').onclick();
assert.match(byId('timing-count').textContent,/45 分钟/);
desk.bind('bn',{issues:[],answer:ledger.answer},'separate',last);
assert.equal(byId('timing-2-missing').textContent,'0');
assert.match(byId('timing-scope').textContent,/币安.*不重叠/);
assert.equal(desk.exportTiming('bn',[other],ledger.answer,last).records[0].proofs.length,0);
let reads=0;
const limited={issues:[origin],answer:(...args)=>{reads++;return ledger.answer(...args);}};
byId('timing-panel').open=false;
desk.bind('okx',limited,'all',last);
desk.pulse('okx',last+100,false);
assert.equal(reads,0);
assert.match(byId('timing-count').textContent,/仅本页/);
byId('timing-panel').open=true;
now=last+101;
byId('timing-panel').ontoggle();
assert.equal(reads,3);
assert.equal(byId('timing-0-hits').textContent,'—');
desk.pulse('okx',null,false);
assert.match(byId('timing-storage').textContent,/校准/);
desk.pulse('okx',now,false);
assert.equal(reads,6);
console.log('PASS memory-only notice, exports per market, time and scope toggles');

if(process.env.V23_TEST_IDB) {
  // Optional external test shim. Production uses the browser's built-in IndexedDB.
  const {indexedDB}=await import(process.env.V23_TEST_IDB);
  function open(){return createTimingStore({factory:()=>indexedDB,broadcast:()=>null});}
  async function finish(x) {
    for(let j=0;j<100 && x.status().pending;j++) await new Promise(r=>setImmediate(r));
    assert.equal(x.status().pending,0);
  }
  const left=open(), right=open();
  for(const db of [left,right]) assert.equal((await db.ready).state,'indexedDB');
  assert.ok(left.add(origin,proof(2)));
  assert.ok(right.add(origin,proof(2,{price:55555})));
  assert.ok(right.add(origin,proof(5)));
  await Promise.all([finish(left),finish(right)]);
  assert.equal(left.status().invalid+right.status().invalid,1);
  left.close();
  right.close();
  const fresh=open();
  assert.equal((await fresh.ready).state,'indexedDB');
  assert.deepEqual(fresh.get(origin,2),proof(2));
  assert.deepEqual(fresh.get(origin,5),proof(5));
  assert.equal(fresh.get(other,5),null);
  fresh.close();
  console.log('PASS IndexedDB concurrent tabs, conflicting write, subsequent reload, same-exchange scoping');
}
