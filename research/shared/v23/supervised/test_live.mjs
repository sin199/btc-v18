import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import {createLedger, directionGroup, summarize, verifyEnd, horizons, step} from './live/ledger.mjs';
import * as d5 from './live/d5.mjs';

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
async function flushFrames() {
  for (let i=0; i<6; i++) await new Promise(resolve=>setImmediate(resolve));
}
async function simulate({visible=true, dockFits=true, storage=memory(), tapNow=before, quoteFails=false, alternate,
  cannotReadDirection=false, fullFails=false, fastFails=false, startStop=false, entryAtPaint=false}={}) {
  let releaseEntry, queued=0, entryDuringPaint=false, entryCalls=0;
  const frameStarted=new Promise(resolve=>{releaseEntry=resolve;});
  let now=tapNow, view=visible, servedQuote=sameVenue, failure=quoteFails, stopTouched=startStop;
  let shortFailure=fastFails, directionFetches=0;
  let currentEntry=entry, currentDirection=original;
  const handlers = new Map();
  const elements = new Map(ids.map(id=>[id,{textContent:'',hidden:false,style:{},
    getBoundingClientRect:()=>id==='directions' && view ?
      {left:12,right:310,top:80,bottom:160,width:298,height:80} :
      id==='direction-dock' && dockFits ?
        {left:0,right:320,top:624,bottom:680,width:320,height:56} : {width:0,height:0}}]));
  const venues = [{dataset:{venue:'okx'},setAttribute(){}},{dataset:{venue:'bn'},setAttribute(){}}];
  let exportBlob, exportName;
  class TestURL extends URL {
    static createObjectURL(blob) {exportBlob=blob;return 'blob:test';}
    static revokeObjectURL() {}
  }
  const doc = {visibilityState:'visible',getElementById:id=>elements.get(id),
    createElement:tag=>{assert.equal(tag,'a'); return {click(){exportName=this.download;}};},
    addEventListener:(k,v)=>handlers.set(k,v),querySelectorAll:q=>q==='[data-venue]'?venues:[]};
  class Time extends Date {static now(){return now;}}
  const context = vm.createContext({document:doc,window:{innerWidth:320,innerHeight:680,addEventListener(){}},
    localStorage:storage,navigator:{},Date:Time,Intl,URL:TestURL,Blob,AbortSignal,TextDecoder,Uint8Array,
    crypto:{subtle:{digest:async()=>{
      if (entryAtPaint) await frameStarted;
      return Buffer.from('e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3','hex');
    }}},
    fetch:async()=>({ok:true,arrayBuffer:async()=>new TextEncoder().encode('{}').buffer}),
    requestAnimationFrame:callback=>{
      queued++;
      releaseEntry();
      setImmediate(()=>{queued--; callback();});
    },setInterval(){},setTimeout,clearTimeout});
  const snapshot = venue=>({venue,bars:Array.from({length:13},(_,i)=>({
    t:Math.floor(now/step)*step-(12-i)*step,close:48998+i,
  })),asOf:now});
  const moduleExports = {
    './market.mjs':{
      market:async venue=>{if (fullFails) throw Error("历史分页 HTTP 503"); return snapshot(venue);},
      directionMarket:async venue=>{
        directionFetches++;
        if (shortFailure) throw Error("最新收盘暂缺");
        return snapshot(venue);
      },
      quote:async venue=>{if (failure) throw Error("测试报价中断"); return {...servedQuote,venue};},
      planPath:async()=>({...servedQuote,stopTouched}),
      opening:async()=>({status:'entry_confirmed',open_trade:{price:49000,trade_id:900}}),
      settlement:async(venue,due)=>({venue,t:due+1,price:49100,trade_id:2000,
        previous_trade_id:1999,previous_t:due-1,receivedAt:now}),
    },
    './model.mjs':{latest:()=>{
      entryCalls++;
      entryDuringPaint ||= queued>0;
      return currentEntry;
    }},
    './direction.mjs':{loadDirection:async()=>{if (cannotReadDirection) throw Error('测试方向权重缺失'); return {};},
      direction:venue=>({...currentDirection,venue})},
    './d5.mjs':{...d5, loadD5:async()=>{if (!alternate) throw Error('模拟 D5 不可用'); return {};},
      predictD5:venue=>typeof alternate==='function'?alternate(venue):alternate},
    './ledger.mjs':await import('./live/ledger.mjs'),
  };
  const src = new vm.SourceTextModule(app+'\nexport {tick,refresh,pollDirection,pollQuote,pollPlans,pollAnswers};',
    {context,initializeImportMeta(meta){meta.url='https://test.invalid/app.mjs';}});
  await src.link(name=>{
    const values=moduleExports[name];
    assert.ok(values,name);
    return new vm.SyntheticModule(Object.keys(values),function(){
      for (const [key,value] of Object.entries(values)) this.setExport(key,value);
    },{context});
  });
  await src.evaluate();
  await flushFrames();
  return {api:src.namespace,db:createLedger(storage),text:id=>elements.get(id).textContent,
    entryTiming:()=>({entryCalls,entryDuringPaint}),
    hidden:id=>elements.get(id).hidden,fail:()=>{failure=true;},recover:()=>{failure=false;},
    recoverDirection:()=>{shortFailure=false;},directionFetches:()=>directionFetches,stop:()=>{stopTouched=true;},
    now:t=>{now=t;servedQuote={...servedQuote,t:t-10,receivedAt:t-5,trade_id:servedQuote.trade_id+1};},
    view:v=>{view=v;},setDirection:d=>{currentDirection=d;},setEntry:s=>{currentEntry=s;},
    hide:()=>{doc.visibilityState='hidden';handlers.get('visibilitychange')();},
    show:()=>{doc.visibilityState='visible';handlers.get('visibilitychange')();},
    download:async()=>{
      elements.get('export').onclick();
      assert.match(exportName,/^V23-forward-\d{4}-\d\d-\d\d\.json$/);
      return JSON.parse(await exportBlob.text());
    },
    switchVenue:(index=1)=>venues[index].onclick()};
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
top.now(before+6000);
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

const below = await simulate({visible:false,dockFits:false});
assert.equal(below.db.find('okx',bar),null);
below.view(true);
below.now(bar+91000);
await below.api.refresh();
assert.equal(below.db.find('okx',bar),null);
assert.equal(below.text('missed-30'),1);
const firstOpenedLate = await simulate({tapNow:bar+92000});
assert.equal(firstOpenedLate.text('missed-30'),0);
assert.equal(firstOpenedLate.directionFetches(),0);

const dock = await simulate({visible:false,fullFails:true});
assert.ok(dock.db.find('okx',bar),'independent direction and dock still issue');
assert.equal(dock.hidden('direction-dock'),false);
assert.equal(dock.text('dock-45'),'看跌');
assert.equal(dock.text('action'),'等待条件评估');
assert.match(dock.text('feed'),/历史分页 HTTP 503/);

const recoveredFeed = await simulate({fastFails:true});
assert.equal(recoveredFeed.db.find('okx',bar),null);
recoveredFeed.recoverDirection();
recoveredFeed.now(bar+12000);
recoveredFeed.api.tick();
await flushFrames();
assert.equal(recoveredFeed.directionFetches(),2);
assert.equal(recoveredFeed.db.find('okx',bar).firstVisibleAt,bar+12000);

const recoveredQuote = await simulate({tapNow:bar+84000,quoteFails:true,fullFails:true});
assert.equal(recoveredQuote.db.find('okx',bar),null);
recoveredQuote.recover();
recoveredQuote.now(bar+88500);
await recoveredQuote.api.pollQuote();
await flushFrames();
assert.equal(recoveredQuote.db.find('okx',bar).firstVisibleAt,bar+88500);
recoveredQuote.now(bar+89500);
await recoveredQuote.api.pollQuote();
assert.equal(recoveredQuote.db.issues('okx').length,1);

const hiddenUntilLate = await simulate({quoteFails:true,fullFails:true});
hiddenUntilLate.hide();
hiddenUntilLate.recover();
hiddenUntilLate.now(bar+92000);
hiddenUntilLate.show();
await flushFrames();
assert.equal(hiddenUntilLate.db.find('okx',bar),null);
assert.equal(hiddenUntilLate.text('missed-30'),1);

const absentModel = await simulate({cannotReadDirection:true});
assert.equal(absentModel.text('dir-60'),'待核验');
assert.equal(absentModel.text('action'),'条件多');

const restartStorage=memory();
const restarted = await simulate({storage:restartStorage});
const revived = await simulate({storage:restartStorage});
await revived.api.pollDirection();
revived.api.tick();
await flushFrames();
assert.equal(revived.text('dir-30'),'看涨');
assert.equal(revived.db.withdrawal(revived.db.find('okx',bar)),null);
restarted.hide();
const later=await simulate({storage:restartStorage,tapNow:bar+step+16000,
  cannotReadDirection:true,quoteFails:true});
await later.api.pollPlans();
assert.match(later.text('previous-result'),/错过开盘核验窗口/);
assert.equal(later.db.find('okx',bar).firstVisibleAt,before);
console.log('PASS independent close, dock visibility, recovery within 90 seconds, no late backfill, withdrawal, reload and accuracy');

const cuts = JSON.parse(await readFile(new URL('../d5/weights/okx.json',import.meta.url),'utf8')).cuts;
const alternate = {version:'V23-D5',venue:'okx',t:bar,cuts,scores:[cuts[0],.1,.11],
  directions:[1,1,1],strong:[true,true,true]};
const both = {...original,d5:alternate};
for (const changes of [{t:bar+step},{venue:'bn'},{version:'V23-D4'},{cuts:[.1,.1,.1]},
                       {scores:[0,NaN,0]},{strong:[false,true,true]},{directions:[1,-1,1]}]) {
  assert.throws(()=>directionGroup({...both,d5:{...alternate,...changes}},sameVenue,before),/D5/);
}
const pairedStorage=memory();
// Release the entry model exactly when the first direction paint is requested.
// Its synchronous history scan must not occupy either frame of the receipt.
const paintPriority=await simulate({entryAtPaint:true, alternate});
assert.deepEqual(paintPriority.entryTiming(),{entryCalls:1,entryDuringPaint:false});
assert.equal(paintPriority.db.find('okx',bar).firstVisibleAt,before);
const compared = await simulate({storage:pairedStorage,alternate,visible:false});
assert.equal(compared.text('forecast-tag'),'D5 主判 · D1 对照');
assert.match(compared.text('study-note'),/OKX.*137\/240.*132\/240/);
assert.equal(compared.text('dir-45'),'看涨');
assert.equal(compared.text('dock-45'),'看涨');
assert.equal(compared.text('quality-45'),'D1 看跌');
assert.equal(compared.text('dock-quality-30'),'精选 · 同向');
assert.equal(compared.text('quality-60'),'同向'); // Ineligible despite an above-cut agreement.
assert.equal(compared.text('focus-count-60'),'不筛选');
const originalIssue = compared.db.find('okx',bar);
assert.equal(originalIssue.version,'V23-D1');
assert.equal(originalIssue.calls[1].direction,-1);
assert.equal(originalIssue.calls[1].shown.direction,1);
assert.deepEqual(compared.db.issue(original,sameVenue,before+1),originalIssue);
const restored = await simulate({storage:pairedStorage});
restored.now(before+650);
restored.api.tick();
await flushFrames();
assert.equal(restored.text('dir-45'),'看涨');
restored.fail();
restored.now(before+7000);
await restored.api.pollQuote();
assert.equal(restored.text('quality-30'),'—');
assert.equal(restored.text('dock-45'),'待核验');
restored.now(time+1805000);
await restored.api.pollAnswers();
assert.equal(restored.text('d5-count-45'),'1/1');
assert.equal(restored.text('d1-count-45'),'0/1');
assert.equal(restored.text('coverage-30'),'100.0%');
assert.equal(restored.text('coverage-45'),'0.0%');
assert.equal(restored.text('coverage-60'),'—');
assert.match(restored.text('pair-audit-45'),/撤回 1.*改对 1.*改错 0/);
const pairedStats = summarize(restored.db,'okx',time+1805000);
assert.equal(pairedStats[0].paired.highlight.correct,1);
assert.equal(pairedStats[1].paired.fixed,1);
assert.equal(pairedStats[1].paired.verified,1);
assert.equal(pairedStats[2].paired.highlight.issued,0);
assert.equal(pairedStats[1].paired.missed,11);
assert.match(restored.text('paired-baseline-45'),/D5 1 · D1 0 · 固定涨 1/);
const exported=await restored.download();
assert.equal(exported.schema,2);
assert.equal(exported.markets[0].comparisonFrom,bar);
assert.deepEqual(exported.markets[0].stats,pairedStats);
assert.equal(exported.markets[0].issues[0].outcomes[1].correct,false);
assert.equal(exported.markets[0].issues[0].outcomes[1].shownCorrect,true);
assert.equal(exported.markets[0].issues[0].outcomes[1].d5Correct,true);
assert.equal(exported.markets[1].issues.length,0);
const fallback = await simulate({storage:restartStorage,alternate});
fallback.now(before+650);
fallback.api.tick();
await flushFrames();
assert.equal(fallback.text('forecast-tag'),'仅 D1');
assert.equal(fallback.text('dir-45'),'看跌');
assert.equal(fallback.text('d5-count-30'),'0/0');
assert.equal(fallback.db.find('okx',bar).d5,undefined);
assert.equal(summarize(fallback.db,'okx',before)[0].paired.d1Only,1);
const flat = verifyEnd(originalIssue,originalIssue.calls[0],{...outcome,price:sameVenue.price},time+5000);
assert.equal(flat.d5Correct,false);
assert.equal(flat.shownCorrect,false);
const bnCuts = JSON.parse(await readFile(new URL('../d5/weights/bn.json',import.meta.url),'utf8')).cuts;
const bnGroup=directionGroup({...both,venue:'bn',d5:{...alternate,venue:'bn',cuts:bnCuts}},
  {...sameVenue,venue:'bn'},before);
assert.equal(bnGroup.calls[1].shown.model,'D1');
assert.equal(bnGroup.calls[1].shown.direction,-1);
assert.equal(bnGroup.calls[2].shown.highlight,true);
assert.equal(summarize(restored.db,'bn',time)[0].paired.issued,0);
const switching=await simulate({alternate:key=>key==='okx'?alternate:{...alternate,venue:key,cuts:bnCuts}});
assert.equal(switching.text('dir-45'),'看涨');
switching.switchVenue();
await flushFrames();
assert.equal(switching.text('dir-45'),'看跌');
assert.equal(switching.text('quality-45'),'D5 看涨');
assert.equal(switching.text('quality-60'),'精选 · 同向');
assert.match(switching.text('forecast-tag'),/^D1 主判/);
assert.match(switching.text('study-note'),/币安 180 日/);
assert.doesNotMatch(switching.text('study-note'),/137\/240/);
assert.equal(switching.db.find('bn',bar).quote.venue,'bn');
assert.equal(switching.db.find('okx',bar).quote.venue,'okx');
switching.switchVenue(0);
await flushFrames();
switching.now(before+700);
switching.api.tick();
await flushFrames();
assert.equal(switching.text('quality-60'),'同向');
assert.equal(switching.text('dir-45'),'看涨');
assert.equal(switching.db.issues('okx').length,1);
const verifiedKey='v23-forward-v1/end/'+originalIssue.id+'/45';
const validEnd=pairedStorage.getItem(verifiedKey);
const corruptedEnd={...JSON.parse(validEnd),shownCorrect:false};
pairedStorage.setItem(verifiedKey,JSON.stringify(corruptedEnd));
assert.equal(restored.db.answer(originalIssue,originalIssue.calls[1]),null);
assert.throws(()=>restored.db.settle(originalIssue,originalIssue.calls[1],corruptedEnd.trade,corruptedEnd.checkedAt),/损坏/);
assert.equal(pairedStorage.getItem(verifiedKey),JSON.stringify(corruptedEnd));
pairedStorage.setItem(verifiedKey,validEnd);
const index = 'v23-forward-v1/issue/'+originalIssue.id;
originalIssue.calls[2].shown.highlight=true;
pairedStorage.setItem(index,JSON.stringify(originalIssue));
assert.equal(restored.db.find('okx',bar),null);
assert.throws(()=>restored.db.issue(both,sameVenue,before),/损坏/);
assert.equal(pairedStorage.getItem(index),JSON.stringify(originalIssue));
console.log('PASS two-venue switching, selected coverage, D1 fallback counts, schema-2 JSON export and immutable invalid records');
console.log('PASS verified D5 thresholds, dual issue, highlights, fallbacks, corruption, per-market defaults and paired outcomes');
