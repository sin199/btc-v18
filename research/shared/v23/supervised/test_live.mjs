import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import {createLedger, directionGroup, summarize, verifyEnd, horizons, step} from './live/ledger.mjs';

const bar = 1798528200000;
const before = bar + 6000;
const original = {venue:'okx',version:'V23-D1',t:bar,valid_before:bar+step,
  horizons,directions:[1,-1,1],agreement:[true,false,true],hourSide:1};
const sameVenue = {venue:'okx',t:before-20,price:49000,trade_id:120,receivedAt:before-10};
const waitingPlan = {side:1,reference:49000,stop:48800,t:bar,wait_start:bar,entry_open_ms:bar+step,
  deadline_ms:bar+12*step,target_move_bp:45,lower:48926.5,upper:49073.5};
const entry = {venue:'okx',t:bar,valid_before:bar+step,observed_ms:before-100,side:1,
  reason:'sent',plan:waitingPlan,scores:{long:{joint:.18,cut:.17},short:{joint:.12,cut:.19}}};
const memory = () => {
  const m = new Map();
  return {get length(){return m.size;},getItem:k=>m.get(k)??null,key:i=>[...m.keys()][i]??null,
    setItem:(k,v)=>m.set(k,String(v))};
};

const storage = memory(), ledger = createLedger(storage);
ledger.seenVenue('okx',before);
assert.throws(()=>directionGroup(original,{...sameVenue,venue:'bn'},before),/成交/);
assert.throws(()=>directionGroup(original,{...sameVenue,t:before+1},before),/成交/);
assert.throws(()=>directionGroup(original,sameVenue,bar+90000),/首显超时/);
const issue = ledger.issue(original,sameVenue,before);
const override = {...original,directions:[-1,-1,-1]};
assert.deepEqual(ledger.issue(override,sameVenue,before+1),issue);
assert.equal(issue.calls[0].due,before+30*60000);
ledger.withdraw(issue,before+30000,'报价过期');
const first = issue.calls[0], time = first.due;
const outcome = {venue:'okx',t:time+6,price:49100,trade_id:1001,previous_trade_id:1000,
  previous_t:time-3,receivedAt:time+5000};
assert.throws(()=>verifyEnd(issue,first,{...outcome,venue:'bn'},time+5000),/同所/);
assert.throws(()=>verifyEnd(issue,first,{...outcome,previous_trade_id:997},time+5000),/相邻/);
assert.throws(()=>verifyEnd(issue,first,{...outcome,previous_t:time},time+5000),/相邻/);
assert.throws(()=>verifyEnd(issue,first,{...outcome,t:time+15001,receivedAt:time+16000},time+16000),/到期/);
assert.equal(verifyEnd(issue,first,{...outcome,price:sameVenue.price},time+5000).correct,false);
assert.equal(summarize(ledger,'okx',time+15001)[0].missing,1);
assert.equal(summarize(ledger,'okx',time+15001)[0].pending,0);
assert.equal(summarize(ledger,'okx',time+15001)[1].pending,1);
assert.equal(ledger.settle(issue,first,outcome,time+70000).correct,true);
assert.equal(summarize(ledger,'okx',time+70000)[0].verified,1);
assert.deepEqual(summarize(ledger,'okx',time+70000)[0].baseline,{n:1,up:1,down:0,trend:1,fade:0,model:1});
assert.equal(summarize(ledger,'okx',time+70000)[0].withdrawn,1);
assert.equal(summarize(ledger,'okx',time+70000)[0].missed,5);
assert.equal(summarize(ledger,'bn',time+70000)[0].missed,0);
assert.equal(createLedger(storage).find('okx',bar).firstVisibleAt,before);
console.log('PASS immutable starts, exact due and adjacent trades, late verification, abstention counts');

const app = await readFile(new URL('./live/app.mjs',import.meta.url),'utf8');
const html = await readFile(new URL('./live/index.html',import.meta.url),'utf8');
const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
assert.equal(new Set(ids).size,ids.length);
async function simulate({visible=true, storage=memory(), tapNow=before, quoteFails=false,
  cannotReadDirection=false, startStop=false}={}) {
  let now=tapNow, view=visible, servedQuote=sameVenue, failure=quoteFails, stopTouched=startStop;
  let currentEntry=entry, currentDirection=original;
  const handlers = new Map();
  const elements = new Map(ids.map(id=>[id,{textContent:'',hidden:false,style:{},
    getBoundingClientRect:()=>id==='directions' && view ?
      {left:12,right:310,top:80,bottom:160,width:298,height:80} : {width:0,height:0}}]));
  const venues = [{dataset:{venue:'okx'},setAttribute(){}},{dataset:{venue:'bn'},setAttribute(){}}];
  const doc = {visibilityState:'visible',getElementById:id=>elements.get(id),
    addEventListener:(k,v)=>handlers.set(k,v),querySelectorAll:q=>q==='[data-venue]'?venues:[]};
  class Time extends Date {static now(){return now;}}
  const context = vm.createContext({document:doc,window:{innerWidth:320,innerHeight:680,addEventListener(){}},
    localStorage:storage,navigator:{},Date:Time,Intl,URL,AbortSignal,TextDecoder,Uint8Array,
    crypto:{subtle:{digest:async()=>Buffer.from('e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3','hex')}},
    fetch:async()=>({ok:true,arrayBuffer:async()=>new TextEncoder().encode('{}').buffer}),
    requestAnimationFrame:callback=>setImmediate(callback),setInterval(){},setTimeout,clearTimeout});
  const moduleExports = {
    './market.mjs':{
      market:async venue=>({venue,bars:Array.from({length:13},(_,i)=>({
        t:Math.floor(now/step)*step-(12-i)*step,close:48998+i,
      })),asOf:now}),
      quote:async venue=>{if (failure) throw Error("测试报价中断"); return {...servedQuote,venue};},
      planPath:async()=>({...servedQuote,stopTouched}),
      opening:async()=>({status:'entry_confirmed',open_trade:{price:49000,trade_id:900}}),
      settlement:async(venue,due)=>({venue,t:due+1,price:49100,trade_id:2000,
        previous_trade_id:1999,previous_t:due-1,receivedAt:now}),
    },
    './model.mjs':{latest:()=>currentEntry},
    './direction.mjs':{loadDirection:async()=>{if (cannotReadDirection) throw Error('测试方向权重缺失'); return {};},
      direction:()=>({...currentDirection})},
    './ledger.mjs':await import('./live/ledger.mjs'),
  };
  const src = new vm.SourceTextModule(app+'\nexport {tick,refresh,pollQuote,pollPlans,pollAnswers};',
    {context,initializeImportMeta(meta){meta.url='https://test.invalid/app.mjs';}});
  await src.link(name=>{
    const values=moduleExports[name];
    assert.ok(values,name);
    return new vm.SyntheticModule(Object.keys(values),function(){
      for (const [key,value] of Object.entries(values)) this.setExport(key,value);
    },{context});
  });
  await src.evaluate();
  for (let i=0; i<5; i++) await new Promise(resolve=>setImmediate(resolve));
  return {api:src.namespace,db:createLedger(storage),text:id=>elements.get(id).textContent,
    hidden:id=>elements.get(id).hidden,fail:()=>{failure=true;},stop:()=>{stopTouched=true;},
    now:t=>{now=t;servedQuote={...servedQuote,t:t-10,receivedAt:t-5,trade_id:servedQuote.trade_id+1};},
    view:v=>{view=v;},setDirection:d=>{currentDirection=d;},setEntry:s=>{currentEntry=s;},
    hide:()=>{doc.visibilityState='hidden';handlers.get('visibilitychange')();},
    show:()=>{doc.visibilityState='visible';handlers.get('visibilitychange')();},
    switchVenue:()=>venues[1].onclick()};
}

const top = await simulate();
assert.equal(top.text('trade'),'49,000.0');
assert.equal(top.text('price'),'49,010.0');
assert.equal(top.text('dir-30'),'看涨');
assert.equal(top.text('dir-45'),'看跌');
assert.equal(top.text('dir-60'),'看涨');
assert.equal(top.text('pending-45'),1);
assert.equal(top.text('action'),'条件多');
top.stop();
await top.api.pollPlans();
assert.equal(top.text('action'),'条件已撤回');
assert.equal(top.text('dir-30'),'看涨');
assert.equal(top.hidden('plan'),true);
top.fail();
await top.api.pollQuote();
assert.equal(top.text('trade'),'—');
assert.equal(top.text('price'),'49,010.0');
assert.equal(top.text('dir-30'),'待核验');
assert.equal(top.db.withdrawal(top.db.find('okx',bar)).reason,'测试报价中断');
top.now(time+4000);
await top.api.pollAnswers();
assert.equal(top.text('verified-30'),1);
assert.equal(top.text('rate-30'),'100.00%');
assert.match(top.text('baseline-30'),/固定涨 1.*顺上小时 1/);
assert.equal(top.text('pending-45'),1);

const below = await simulate({visible:false});
assert.equal(below.db.find('okx',bar),null);
below.view(true);
below.now(bar+91000);
await below.api.refresh();
assert.equal(below.db.find('okx',bar),null);
assert.equal(below.text('missed-30'),1);
const firstOpenedLate = await simulate({tapNow:bar+92000});
assert.equal(firstOpenedLate.text('missed-30'),0);

const absentModel = await simulate({cannotReadDirection:true});
assert.equal(absentModel.text('dir-60'),'待核验');
assert.equal(absentModel.text('action'),'条件多');

const restartStorage=memory();
const restarted = await simulate({storage:restartStorage});
restarted.hide();
const later=await simulate({storage:restartStorage,tapNow:bar+step+16000,
  cannotReadDirection:true,quoteFails:true});
await later.api.pollPlans();
assert.match(later.text('previous-result'),/错过开盘核验窗口/);
assert.equal(later.db.find('okx',bar).firstVisibleAt,before);
console.log('PASS foreground first display, offscreen exclusion, quote error, independent withdrawal, reload and displayed accuracy');
