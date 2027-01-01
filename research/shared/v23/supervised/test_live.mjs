import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import {gunzipSync} from 'node:zlib';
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
    removeItem:k=>m.delete(k),setItem:(k,v)=>m.set(k,String(v))};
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
async function simulate({visible=true, dockFits=true, storage=memory(), tapNow=before, clockOffset=0, quoteFails=false, firstQuote=sameVenue, tab=memory(),
  cannotReadDirection=false, fullFails=false, fastFails=false, startStop=false,
  cannotReadD6=false, independent=[.1,-.1,.1], local=[.1,-.1,.1], slope=1,
  initialEntry=entry, lastClose=49010, barWidth=2, customSettlement, tapeByVenue}={}) {
  let now=tapNow, view=visible, servedQuote=firstQuote, failure=quoteFails, stopTouched=startStop;
  let shortFailure=fastFails, directionFetches=0, extra=[];
  const pageDepths=[];
  let currentEntry=initialEntry, currentDirection=original;
  const handlers = new Map();
  let downloaded;
  class TempURL extends URL {
    static createObjectURL(blob){downloaded=blob;return 'blob:offline';}
    static revokeObjectURL(){}
  }
  const elements = new Map(ids.map(id=>[id,{textContent:'',value:'',hidden:false,open:true,style:{},classList:{toggle(){}},
    replaceChildren(){},setAttribute(k,v){this[k]=String(v);},
    getBoundingClientRect:()=>id==='directions' && view ?
      {left:12,right:310,top:80,bottom:160,width:298,height:80} :
      id==='direction-dock' && dockFits ?
        {left:0,right:320,top:624,bottom:680,width:320,height:56} : {width:0,height:0}}]));
  const venues = [{dataset:{venue:'okx'},setAttribute(){}},{dataset:{venue:'bn'},setAttribute(){}}];
  const doc = {visibilityState:'visible',getElementById:id=>elements.get(id),createElement:()=>({click(){}}),
    addEventListener:(k,v)=>handlers.set(k,v),querySelectorAll:q=>q==='[data-venue]'?venues:[]};
  class Time extends Date {static now(){return now;}}
  const context = vm.createContext({document:doc,window:{innerWidth:320,innerHeight:680,addEventListener:(k,v)=>handlers.set(k,v)},
    localStorage:storage,sessionStorage:tab,navigator:{},Date:Time,Intl,Blob,URL:TempURL,AbortSignal,TextDecoder,Uint8Array,
    crypto:{subtle:{digest:async()=>Buffer.from('e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3','hex')}},
    fetch:async()=>({ok:true,arrayBuffer:async()=>new TextEncoder().encode('{}').buffer}),
    requestAnimationFrame:callback=>setImmediate(callback),setInterval(){},setTimeout,clearTimeout});
  const snapshot = venue=>({venue,bars:tapeByVenue?.[venue] ?? Array.from({length:13},(_,i)=>({
    t:Math.floor((now+clockOffset)/step)*step-(12-i)*step,close:lastClose+(i-12)*slope,
    high:lastClose+barWidth/2+(i-12)*slope,low:lastClose-barWidth/2+(i-12)*slope,volume:1,
  })),asOf:now+clockOffset});
  const moduleExports = {
    './paper-desk.mjs?v=risk1':await import('./live/paper-desk.mjs'),
    './market.mjs?v=watch1':{
      exchangeTime:()=>now+clockOffset,
      priorQuotes:()=>extra,
      market:async venue=>{if (fullFails) throw Error("历史分页 HTTP 503"); return snapshot(venue);},
      directionMarket:async venue=>{
        directionFetches++;
        if (shortFailure) throw Error("最新收盘暂缺");
        return snapshot(venue);
      },
      quote:async (venue,fetcher,depth)=>{
        pageDepths.push(depth);
        if (failure) throw Error(typeof failure==='string'?failure:"测试报价中断");
        return {...servedQuote,venue};
      },
      planPath:async()=>({...servedQuote,stopTouched}),
      opening:async()=>({status:'entry_confirmed',open_trade:{price:49000,trade_id:900}}),
      settlement:customSettlement??(async(venue,due)=>({venue,t:due+1,price:49100,trade_id:2000,
        previous_trade_id:1999,previous_t:due-1,receivedAt:now+clockOffset})),
    },
    './model.mjs':{latest:()=>currentEntry},
    './direction.mjs':{loadDirection:async()=>{if (cannotReadDirection) throw Error('测试方向权重缺失'); return {};},
      direction:()=>({...currentDirection})},
    './confidence-data.mjs?v=c1':await import('../confidence/results/confidence-data.mjs'),
    './trend.mjs?v=t9':await import('../t9/trend.mjs'),
    './guard.mjs':await import('./live/guard.mjs'),
    './local.mjs':{loadLocal:async()=>({}),
      predictLocal:(venue,bars)=>({version:'V23-L1',venue,t:bars.at(-1).t,scores:local})},
    './d6.mjs':{loadD6:async()=>{if(cannotReadD6)throw Error('D6 权重缺失');return {};},
      predictD6:(venue,bars)=>({version:'V23-D6',venue,t:bars.at(-1).t,scores:independent,cuts:[.04,.04,.04]})},
    './timing-desk.mjs?v=timing1':await import('./live/timing-desk.mjs'),
    './answers.mjs':await import('./live/answers.mjs'),
    './storage.mjs':await import('./live/storage.mjs'),
    './review.mjs?v=timing1':await import('./live/review.mjs'),
    './ledger.mjs?v=risk1':await import('./live/ledger.mjs'),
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
    exportData:async()=>{elements.get("export").onclick();return JSON.parse(await downloaded.text());},
    pageDepths,css:id=>elements.get(id).className,hidden:id=>elements.get(id).hidden,fail:(why=true)=>{failure=why;},recover:()=>{failure=false;},failFull:()=>{fullFails=true;},
    recoverDirection:()=>{shortFailure=false;},directionFetches:()=>directionFetches,stop:()=>{stopTouched=true;},
    now:t=>{now=t;servedQuote={...servedQuote,t:t+clockOffset-10,receivedAt:t+clockOffset-5,trade_id:servedQuote.trade_id+1};},
    id:trade_id=>{servedQuote={...servedQuote,trade_id};},
    prior:quotes=>{extra=quotes;},
    price:p=>{servedQuote={...servedQuote,price:p};},
    independent:s=>{independent=s;},local:s=>{local=s;},
    view:v=>{view=v;},setDirection:d=>{currentDirection=d;},setEntry:s=>{currentEntry=s;},
    hide:()=>{doc.visibilityState='hidden';handlers.get('visibilitychange')();},
    show:()=>{doc.visibilityState='visible';handlers.get('visibilitychange')();},
    click:id=>elements.get(id).onclick(),disabled:id=>elements.get(id).disabled,
    event:type=>handlers.get(type)(), switchVenue:(n=1)=>venues[n].onclick()};
}

const top = await simulate();
assert.equal(top.text('trade'),'49,000.0');
assert.equal(top.text('price'),'49,010.0');
assert.equal(top.text('dir-30'),'看涨');
assert.equal(top.text('dir-45'),'看跌');
assert.equal(top.text('dir-60'),'看涨');
assert.equal(top.text('pending-45'),1);
assert.equal(top.text('side-long-all-states'),'1 / 0 / 0');
assert.equal(top.text('side-short-all-states'),'0 / 0 / 0');
top.click('side-45');
assert.equal(top.text('side-short-spaced-states'),'1 / 0 / 0');
assert.equal(top.text('side-short-spaced'),'—');
top.click('side-30');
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
assert.equal(top.text('dir-30'),'已暂停');
assert.match(top.text('dir-note'),/测试报价中断/);
assert.equal(top.db.withdrawal(top.db.find('okx',bar)),null);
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
assert.equal(absentModel.text('dir-60'),'重试中');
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

const absentCandidate = await simulate({cannotReadD6:true});
assert.equal(absentCandidate.db.find('okx',bar),null);
assert.match(absentCandidate.text('dir-note'),/权重缺失/);
const noVote = await simulate({local:[-1,1,0]});
assert.equal(noVote.text('dir-30'),'观望');
assert.equal(noVote.text('skipped-30'),1);
assert.equal(noVote.text('missed-30'),0);
assert.equal(noVote.text('pending-30'),0);
assert.equal(noVote.text('why-45'),'模型分歧');
noVote.now(time+4000);
await noVote.api.pollAnswers();
assert.equal(noVote.text('verified-30'),0);
assert.match(noVote.text('all-30'),/放弃 1 次正确判断/);

const rally = await simulate({slope:35});
assert.equal(rally.text('dir-45'),'观望');
assert.equal(rally.text('why-45'),'走势冲突');
assert.equal(rally.text('dir-30'),'看涨');
const change = await simulate({local:[.1,.1,-.1],independent:[-.2,.2,.2]});
assert.equal(change.text('dir-30'),'看涨');
assert.equal(change.text('dir-45'),'看涨');
assert.equal(change.text('why-45'),'局部 + D6');
assert.equal(change.text('dir-60'),'观望');
change.now(before+45*60000+2000);
await change.api.pollAnswers();
assert.equal(change.text('delta-45'),'45 分 +1 次');
assert.match(change.text('baseline-45'),/G2 对 1 .* D1 对 0/);
assert.equal(change.db.find('okx',bar).guard.context.close,49010);
const exported=await change.exportData();
assert.equal(exported.schema,2);
const logged=exported.markets[0].issues[0];
assert.equal(logged.timingVersion,1);
assert.equal(exported.markets[0].timing.enrolled,1);
assert.equal(exported.markets[1].timing.enrolled,0);
assert.equal(exported.markets[0].timing.all[1].clocks[0].correct,1);
assert.equal(exported.markets[0].timing.all[1].clocks[1].missing,1);
assert.equal(exported.markets[0].timing.all[1].matched,0);
assert.equal(exported.markets[0].timing.all[2].issued,0);
assert.equal(exported.markets[0].timing.records[0].firstVisibleAt,before);
assert.equal(change.text('timing-0-verified'),'1');
change.click('timing-45');
assert.match(change.text('timing-count'),/45 分钟 · 同批 0 组/);
assert.equal(change.text('timing-1-missing'),'1');
assert.equal(change.text('timing-1-rate'),'—');
assert.equal(logged.calls[1].direction,-1);
assert.equal(logged.calls[1].shown,1);
assert.equal(logged.outcomes[1].d1Correct,false);
assert.equal(logged.outcomes[1].shownCorrect,true);
assert.equal(logged.outcomes[1].localCorrect,true);
assert.equal(logged.outcomes[1].d6Correct,true);
const sticky=memory();
const tested=await simulate({storage:sticky});
tested.now(before+1200);
tested.price(49100);
await tested.api.pollQuote();
assert.equal(tested.text('dir-30'),'看涨');
assert.equal(tested.text('dir-45'),'已撤回');
assert.equal(tested.text('dock-45'),'已撤回');
const stored=tested.db.find('okx',bar);
assert.equal(tested.db.callWithdrawal(stored,stored.calls[1]).trade.price,49100);
tested.now(before+3600);
tested.price(49000);
await tested.api.pollQuote();
assert.equal(tested.text('dir-45'),'已撤回','no resurrection when price returns');
const restore=await simulate({storage:sticky});
await restore.api.pollDirection();
restore.api.tick();
assert.equal(restore.text('dir-45'),'已撤回','no resurrection after reload');
tested.now(bar+step+6000);
tested.api.tick();
await flushFrames();
assert.equal(tested.text('dir-45'),'重试中','new close cannot reuse an old model');
tested.now(bar+step+12000);
tested.setDirection({...original,t:bar+step,directions:[1,1,1]});
tested.independent([1,1,1]);
tested.local([1,1,1]);
tested.api.tick();
await flushFrames();
assert.equal(tested.text('dir-45'),'看涨','independent confirmation on new close');
assert.equal(tested.db.issues('okx').length,2);
tested.now(before+45*60000+2000);
await tested.api.pollAnswers();
assert.equal(tested.text('verified-45'),1);
assert.equal(tested.text('correct-45'),0);
assert.equal(tested.text('withdrawn-45'),1);
const stoppedExport=(await tested.exportData()).markets[0].issues[0];
assert.equal(stoppedExport.callWithdrawals[1].trade.price,49100);
assert.equal(stoppedExport.outcomes[1].shownCorrect,false);
const resume = await simulate();
resume.hide();
resume.now(before+10000);
resume.show();
await flushFrames();
assert.equal(resume.db.withdrawal(resume.db.find('okx',bar)),null,'wait for quote on return');
assert.equal(resume.text('dir-30'),'看涨');
const fullStorage=memory();
const goodSet=fullStorage.setItem;
fullStorage.setItem=(k,v)=>{if(k.includes('/end/'))throw Error('storage full');goodSet(k,v);};
const errorOnWrite=await simulate({storage:fullStorage});
errorOnWrite.now(time+5000);
await errorOnWrite.api.pollAnswers();
assert.match(errorOnWrite.text('audit-note'),/本机保存失败/);
console.log('PASS local confirmation, trend and disagreement, withdrawal survives rebound & reload, fresh reversal, withdrawal still scored, storage fault');

// Same market data can arrive twice before the next UI tick (e.g. via the entry path).
const reloadedDB = memory();
const firstPage = await simulate({storage:reloadedDB});
const high = {...sameVenue,t:before+79,receivedAt:before+80,price:49100,trade_id:121};
const returnPage = await simulate({storage:reloadedDB,tapNow:before+120,firstQuote:high});
assert.equal(returnPage.text('dir-45'),'已撤回','first post-reload trade must trigger independently');
returnPage.price(49000);
returnPage.now(before+300);
await returnPage.api.pollQuote();
assert.equal(returnPage.text('dir-45'),'已撤回');
const reread=await returnPage.exportData();
assert.equal(reread.markets[0].issues[0].callWithdrawals[1].trade.trade_id,121);
firstPage.event('storage');
assert.equal(firstPage.text('dir-45'),'已撤回');
firstPage.api.tick();
assert.match(firstPage.text('revocation-45'),/逆向触线.*49,100.*#121/);
assert.match(firstPage.text('dock-status'),/首显.*49,000/);
assert.match(firstPage.text('limit-30'),/≤ 48,926.5/);

// When the page returns after a new close the foreground storage event can be late.
firstPage.hide();
const nextBar = bar+step, nextTime = nextBar+7000;
const keep = firstPage.db.find('okx',bar);
const g = keep.guard;
const nextGuard = {...g,d6:{...g.d6,t:nextBar},local:{...g.local,t:nextBar},context:{...g.context,t:nextBar}};
firstPage.db.issue({...original,guard:nextGuard,t:nextBar},
  {...sameVenue,trade_id:126,t:nextTime-30,receivedAt:nextTime-20},nextTime);
firstPage.now(nextTime+1000);
firstPage.id(127);
firstPage.show();
await flushFrames();
assert.equal(firstPage.text('dir-45'),'看跌');
assert.equal(firstPage.text('pending-30'),2,'resume syncs missing storage event');
assert.match(firstPage.text('bias-45'),/跌 2/);
assert.equal(firstPage.text('position'),'1 / 2');
firstPage.click('sample-separate');
assert.equal(firstPage.text('pending-30'),1);
assert.equal(firstPage.text('side-long-all-states'),'2 / 0 / 0');
assert.equal(firstPage.text('side-long-spaced-states'),'1 / 0 / 0');
firstPage.click('side-45');
assert.equal(firstPage.text('side-short-all-states'),'2 / 0 / 1');
assert.equal(firstPage.text('side-short-spaced-states'),'1 / 0 / 1');
assert.equal(firstPage.text('withdrawn-45'),1);
assert.match(firstPage.text('audit-note'),/不重叠/);
firstPage.click('older');
assert.equal(firstPage.text('position'),'2 / 2');
assert.equal(firstPage.disabled('older'),true);
assert.match(firstPage.text('receipt-source'),/#120/);
firstPage.click('newer');
assert.equal(firstPage.text('position'),'1 / 2');
assert.match(firstPage.text('receipt-source'),/#126/);
firstPage.click('sample-all');
assert.equal(firstPage.text('pending-30'),2);
firstPage.switchVenue();
await flushFrames();
assert.equal(firstPage.hidden('receipt-body'),true);
assert.equal(firstPage.text('pending-30'),0);
assert.equal(firstPage.text('side-short-all-states'),'0 / 0 / 0');
assert.match(firstPage.text('side-caption'),/^币安 · 45 分钟/);
assert.equal(firstPage.disabled('older'),true);
assert.equal(firstPage.disabled('newer'),true);
assert.equal(change.text('verdict-45'),'正确');
assert.match(change.text('pair-45'),/#1999 .*#2000/);
assert.equal(change.text('given-45'),'看涨');
assert.equal(change.text('given-60'),'观望');
assert.equal(noVote.text('verdict-30'),'不计分');
assert.equal(exported.markets[0].g2[1].separate.sameD1,0);
assert.equal(exported.markets[0].g2[1].all.correct,1);
assert.match(errorOnWrite.text('pair-30'),/#1999 .*#2000/);
assert.equal((await errorOnWrite.exportData()).storage.degraded[0].location,'local-backup');

// A write failure must not cause another flash, a different start, or a lost withdrawal.
const veryFull=memory(), tab=memory(), put=veryFull.setItem;
veryFull.setItem=(k,v)=>{
  if (/\/(issue|withdraw|~b)\//.test(k)) throw Error('quota');
  put(k,v);
};
const degraded = await simulate({storage:veryFull,tab});
for (let i=1; i<9; i++) {
  degraded.now(before+i*650);
  degraded.api.tick();
  await flushFrames();
  assert.equal(degraded.text('dir-45'),'看跌');
}
assert.match(degraded.text('dock-status'),/本机保存失败.*标签页/);
degraded.now(before+6000);
degraded.price(49100);
await degraded.api.pollQuote();
const backup = await degraded.exportData();
assert.equal(backup.markets[0].issues.length,1);
assert.equal(backup.markets[0].issues[0].firstVisibleAt,before);
assert.equal(backup.markets[0].issues[0].callWithdrawals[1].trade.price,49100);
assert.equal(backup.markets[0].g2[1].all.withdrawn,1);
assert.equal(backup.markets[0].stats[1].guard.withdrawn,1);
assert.deepEqual(backup.storage.degraded.map(d=>d.location),['session','session']);
const afterQuota = await simulate({storage:veryFull,tab});
assert.equal(afterQuota.text('dir-45'),'已撤回');
assert.match(afterQuota.text('dir-note'),/标签页/);
console.log('PASS first returned trade, multi-tab reload, sample toggle, evidence paging, exact starts and backup export');

const broken = memory();
broken.setItem('v23-forward-v1/issue/okx/'+bar,'{');
const stopped = await simulate({storage:broken});
assert.equal(stopped.text('dir-30'),'未登记');
assert.equal(stopped.directionFetches(),0);
assert.equal(broken.getItem('v23-forward-v1/issue/okx/'+bar),'{');
console.log('PASS unreadable issue cannot trigger a second display');

// A watch is a registered outcome, not an active directional call. Reproduce
// the screenshot with 4.3s of age, a >5s outage, and recovery after +90s.
const watchStorage=memory();
const watches=await simulate({storage:watchStorage,local:[-1,1,-1]});
const watchOrigin=watches.db.find('okx',bar);
for (const h of horizons) assert.equal(watches.text('dir-'+h),'观望');
watches.fail();
watches.now(bar+109000);
await watches.api.pollQuote();
assert.equal(watches.text('dir-60'),'观望');
assert.equal(watches.text('dock-60'),'观望');
assert.equal(watches.db.withdrawal(watchOrigin),null);
watches.recover();
watches.now(bar+117000);
await watches.api.pollQuote();
for (const h of horizons) assert.equal(watches.text('dir-'+h),'观望');
assert.equal(watches.db.issues('okx').length,1);
assert.match(watches.text('dir-next'),/3:03$/);
assert.match(watches.text('dir-base'),/#120/);
assert.doesNotMatch(watches.text('dir-note'),/已撤回|待核验/);

// Previous clients may have withdrawn the whole group, including watches.
// Never reactivate a withdrawn call, and preserve its actual first display.
watches.db.withdraw(watchOrigin,bar+117100,'成交超过五秒');
const reOpen=await simulate({storage:watchStorage,tapNow:bar+117200,
  firstQuote:{...sameVenue,t:bar+112900,receivedAt:bar+117200,trade_id:1001}});
assert.equal(reOpen.text('trade-age'),'价龄 4.3 秒');
assert.equal(reOpen.text('dir-30'),'观望');
assert.equal(reOpen.text('why-45'),'模型分歧');
assert.match(reOpen.text('dir-time'),/首次可见/);
assert.match(reOpen.text('dir-base'),/#120/);
assert.equal(reOpen.db.find('okx',bar).firstVisibleAt,before);

const outage=await simulate();
const start=outage.db.find('okx',bar);
const initialTime=outage.text('dir-time');
for (let n=1;n<=3;n++) {
  outage.fail();
  outage.now(before+n*40000);
  await outage.api.pollQuote();
  assert.equal(outage.text('dir-45'),'已暂停');
  assert.equal(outage.text('dock-30'),'已暂停');
  assert.equal(outage.text('dir-time'),initialTime);
  assert.equal(outage.text('trade'),'—');
  outage.recover();
  outage.now(before+n*40000+1200);
  await outage.api.pollQuote();
  assert.equal(outage.text('dir-30'),'看涨');
  assert.equal(outage.text('dir-45'),'看跌');
  assert.equal(outage.text('dir-time'),initialTime);
  assert.match(outage.text('dir-note'),/已用新成交复核/);
  assert.deepEqual(outage.db.find('okx',bar),start);
  assert.equal(outage.db.withdrawal(start),null);
  assert.equal(outage.db.issues('okx').length,1);
}
outage.fail();
outage.now(bar+151000);
await outage.api.pollQuote();
outage.recover();
outage.now(bar+152000);
outage.price(49100);
await outage.api.pollQuote();
assert.equal(outage.text('dir-45'),'已撤回');
assert.equal(outage.text('dir-30'),'看涨');
outage.now(bar+155000);
outage.price(49000);
await outage.api.pollQuote();
assert.equal(outage.text('dir-45'),'已撤回');
assert.equal(outage.db.callWithdrawal(start,start.calls[1]).trade.price,49100);

const touch=await simulate();
touch.now(before+10000);
touch.id(130);
touch.prior([{...sameVenue,t:before+5700,receivedAt:before+9900,trade_id:129,price:49100}]);
await touch.api.pollQuote();
assert.equal(touch.text('trade'),'49,000.0');
assert.equal(touch.text('dir-45'),'已撤回');
assert.equal(touch.db.callWithdrawal(touch.db.find('okx',bar),start.calls[1]).trade.trade_id,129);

const oldStopDB=memory();
const oldStop=await simulate({storage:oldStopDB,local:[1,-1,-1]});
oldStop.db.withdraw(oldStop.db.find('okx',bar),before+5100,'成交超过五秒');
const migrated=await simulate({storage:oldStopDB,tapNow:bar+117200,
  firstQuote:{...sameVenue,t:bar+112900,receivedAt:bar+117200,trade_id:1001}});
assert.equal(migrated.text('dir-30'),'已撤回');
assert.equal(migrated.text('dir-60'),'观望');
assert.equal(migrated.text('dock-45'),'已撤回');
assert.match(migrated.text('dir-note'),/成交超过五秒/);
assert.equal(migrated.db.issues('okx').length,1);
assert.equal(firstOpenedLate.text('dir-45'),'本根未发');
firstOpenedLate.setDirection({...original,t:bar+step});
firstOpenedLate.now(bar+step+6000);
firstOpenedLate.api.tick();
await flushFrames();
assert.equal(firstOpenedLate.text('dir-45'),'看跌');
assert.equal(firstOpenedLate.db.issues('okx').length,1);
assert.equal(firstOpenedLate.db.find('okx',bar),null);
console.log('PASS 4.3s screenshot, three outages, original due preserved, stop on reconnect, retained touch, next eligible close');

change.click('side-45');
assert.equal(change.text('side-long-all'),'100.0%');
assert.equal(change.text('side-long-spaced-n'),'1 / 1');
assert.equal(change.text('side-long-all-d1'),'0 / 1');
assert.equal(change.text('side-long-all-range'),'—');
assert.ok(!('receipts' in exported.markets[0].g2[1]));
change.click('side-60');
assert.equal(change.text('side-long-all-n'),'0 / 0');
assert.equal(change.text('side-short-all-n'),'0 / 0');
const expiredSide = await simulate();
expiredSide.now(before+30*60000+15000);
expiredSide.click('side-30');
assert.equal(expiredSide.text('side-long-all-states'),'1 / 0 / 0');
expiredSide.now(before+30*60000+15001);
expiredSide.click('side-30');
assert.equal(expiredSide.text('side-long-all-states'),'0 / 1 / 0');
assert.equal(expiredSide.text('side-long-all'),'—');
assert.equal(expiredSide.text('side-long-all-range'),'0.0%–100.0%');
assert.equal(expiredSide.text('side-short-all-range'),'—');
console.log('PASS by-side display, matched D1, spacing, missing bounds, withdrawal, venue and compatible export');

// The browser's wall clock is behind Binance by 1.4 s. The raw trade is
// ahead of that clock, but is fresh on the market clock. The displayed
// origin and actual paint time must drive all three due times.
const clockOffset=1400, deviceAt=before-clockOffset;
const skewed=await simulate({tapNow:deviceAt,clockOffset});
skewed.setDirection({...original,venue:'bn'});
skewed.setEntry({...entry,venue:'bn'});
skewed.switchVenue();
await flushFrames();
assert.ok(sameVenue.t>deviceAt);
assert.equal(skewed.text('trade'),'49,000.0');
assert.match(skewed.text('trade-age'),/价龄 0.0 秒/);
assert.equal(skewed.text('dir-30'),'看涨');
const bn=skewed.db.find('bn',bar);
assert.equal(bn.quote.t,sameVenue.t);
assert.equal(bn.quote.venue,'bn');
assert.equal(bn.firstVisibleAt,before);
for (const call of bn.calls) assert.equal(call.due,bn.firstVisibleAt+call.minutes*60000);
skewed.now(bn.calls[0].due+1500-clockOffset);
await skewed.api.pollAnswers();
assert.equal(skewed.db.answer(bn,bn.calls[0]).checkedAt,bn.calls[0].due+1500);
assert.equal(skewed.text('verified-30'),1);
console.log('PASS Binance quote, first paint and expiry with device clock behind the exchange');

// Reproduce the observed prices with a synthetic G2 receipt, independent of
// the entry model. Use the actual paper card, including its export path.
const idleEntry={...entry,side:0,plan:null,reason:'below_or_tie',
  scores:{long:{joint:.14,cut:.17},short:{joint:.12,cut:.19}}};
const priceCase={initialEntry:idleEntry,independent:[1,1,1],local:[1,1,1],slope:0,
  firstQuote:{...sameVenue,price:51095.9},lastClose:51095.9,barWidth:106.3};
const savedWatch=memory();
const bullish=await simulate({...priceCase,storage:savedWatch});
for (const h of horizons) assert.equal(bullish.text('dir-'+h),'看涨');
assert.equal(bullish.text('action'),'观望');
assert.equal(bullish.text('paper-action'),'看涨预案');
assert.equal(bullish.text('paper-gate'),'入场未触发');
assert.equal(bullish.hidden('paper-levels'),true);
assert.match(bullish.text('paper-note'),/30 \/ 45 \/ 60 分钟看涨.*做多评分 0.1400 .*0.1700/);
bullish.now(before+12000);
bullish.price(51120);
await bullish.api.pollQuote();
assert.equal(bullish.text('paper-market-price'),'51,120.0 USDT');
assert.equal(bullish.text('paper-entry'),'51,095.9 USDT');
assert.equal(bullish.text('limit-30'),'≤ 50,989.6');
assert.equal(bullish.text('paper-stop'),'50,989.6 USDT');
assert.equal(bullish.text('paper-tp1'),'51,202.2 USDT');
assert.equal(bullish.text('paper-tp2'),'51,308.5 USDT');
assert.match(bullish.text('paper-model-note'),/\+24.1 USDT.*收盘重评.*不计入模拟账本/);
const watchExport=(await bullish.exportData()).markets[0];
assert.equal(watchExport.plans.length,0);
assert.equal(watchExport.paper.records.length,0);
assert.equal(watchExport.issues.length,1);
const reloadedWatch=await simulate({...priceCase,storage:savedWatch,tapNow:before+13000,
  firstQuote:{...sameVenue,t:before+12900,receivedAt:before+12950,price:51120,trade_id:130}});
assert.equal(reloadedWatch.text('paper-entry'),'51,095.9 USDT');
for (const [r,price] of [[1,51202.2],[2,51308.5]]) {
  reloadedWatch.now(before+13000+r*1000);
  reloadedWatch.price(price);
  await reloadedWatch.api.pollQuote();
  assert.ok(reloadedWatch.text('paper-model-note').includes('现价已达 '+r+'R'));
}
reloadedWatch.switchVenue();
await flushFrames();
assert.equal(reloadedWatch.text('paper-entry'),'—');
bullish.fail();
bullish.now(before+18000);
await bullish.api.pollQuote();
assert.equal(bullish.text('paper-action'),'预案暂停');
assert.equal(bullish.text('paper-stop'),'—');
bullish.recover();
bullish.now(before+21000);
await bullish.api.pollQuote();
assert.equal(bullish.text('paper-entry'),'51,095.9 USDT');
bullish.price(50989.6);
bullish.now(before+24000);
await bullish.api.pollQuote();
assert.equal(bullish.text('paper-action'),'方向已撤回');
bullish.price(51120);
bullish.now(before+27000);
await bullish.api.pollQuote();
assert.equal(bullish.text('paper-entry'),'—');
assert.equal(bullish.text('paper-tp2'),'—');
const bearish=await simulate({...priceCase,independent:[-1,-1,-1],local:[-1,-1,-1]});
assert.equal(bearish.text('paper-action'),'看跌预案');
assert.equal(bearish.text('paper-stop'),'51,202.2 USDT');
assert.equal(bearish.text('paper-tp1'),'50,989.6 USDT');
assert.equal(bearish.text('paper-tp2'),'50,883.3 USDT');
assert.match(bearish.text('paper-note'),/做空评分/);
bearish.now(bar+step);
bearish.api.tick();
assert.equal(bearish.text('paper-stop'),'—');
const mixed=await simulate({initialEntry:idleEntry});
assert.equal(mixed.text('paper-action'),'多空分歧');
assert.equal(mixed.text('paper-tp1'),'—');
const one=await simulate({...priceCase,local:[0,1,0],fullFails:true});
assert.equal(one.text('paper-action'),'看涨预案');
assert.equal(one.text('paper-gate'),'入场待核验');
assert.match(one.text('paper-note'),/45 分钟看涨/);
assert.equal(top.text('paper-action'),'条件已撤回');
assert.equal(absentModel.text('paper-action'),'条件多 · 等待开盘');
const priority=await simulate({local:[1,1,1],independent:[1,1,1]});
assert.equal(priority.text('paper-action'),'条件多 · 等待开盘');
priority.failFull();
await priority.api.refresh();
assert.equal(priority.text('paper-action'),'等待条件核验');
priority.stop();
await priority.api.pollPlans();
assert.equal(priority.text('paper-action'),'条件已撤回');
assert.equal(priority.text('paper-entry'),'—');
console.log('PASS G2 watch prices, fixed origin, no fill, reload, same venue, pause, withdrawal, short, expiry, split, entry priority');


// A green candle check is not a successful trade. No invented ticker price
// or cross-venue stale record is allowed in the unavailable state.
const dormant=await simulate({quoteFails:'行情接口 HTTP 451',initialEntry:{...entry,side:0}});
assert.equal(dormant.text('trade-status'),'访问受限');
assert.equal(dormant.hidden('trade-price'),true);
assert.equal(dormant.hidden('trade-last'),true);
assert.equal(dormant.css('dot'),'error');
assert.match(dormant.text('trade-age'),/451/);
assert.equal(dormant.disabled('refresh'),true);
assert.deepEqual(dormant.pageDepths,[20]);
const p0=dormant.pageDepths.length;
await dormant.api.pollQuote();
assert.equal(dormant.pageDepths.length,p0);
dormant.recover();
dormant.switchVenue();
await flushFrames();
assert.equal(dormant.hidden('trade-price'),false);
assert.match(dormant.text('trade-id'),/币安永续/);
assert.doesNotMatch(dormant.text('trade-age'),/451/);
dormant.switchVenue(0);
await flushFrames();
assert.match(dormant.text('trade-age'),/451/);
assert.equal(dormant.hidden('trade-last'),true);
assert.doesNotMatch(dormant.text('trade-id'),/币安|#120/);
dormant.now(before+120100);
await dormant.api.pollQuote();
assert.equal(dormant.hidden('trade-price'),false);
assert.equal(dormant.text('dir-30'),'本根未发');
assert.equal(dormant.db.issues('okx').length,0);

const monitored=await simulate({initialEntry:{...entry,side:0}});
assert.equal(monitored.pageDepths[0],20);
assert.match(monitored.text('trade-id'),/OKX永续 · 成交 #120/);
assert.match(monitored.text('trade-received'),/接收/);
assert.equal(monitored.hidden('trade-price'),false);
monitored.now(before+2900);
monitored.id(141);
monitored.prior([{...sameVenue,trade_id:140,price:49100,t:before+2500,receivedAt:before+2899}]);
await monitored.api.pollQuote();
assert.equal(monitored.pageDepths.at(-1),100);
assert.equal(monitored.text('dir-45'),'已撤回');
assert.match(monitored.text('trade-page'),/核对 2 笔.*19 个编号未覆盖/);
monitored.fail('行情接口 HTTP 503');
monitored.now(before+9000);
await monitored.api.pollQuote();
assert.equal(monitored.text('trade'),'—');
assert.equal(monitored.hidden('trade-price'),true);
assert.equal(monitored.hidden('trade-last'),false);
assert.match(monitored.text('trade-last'),/上次核验 49,000.0 USDT.*已停用/);
assert.equal(monitored.text('dir-30'),'已暂停');
assert.equal(monitored.css('dot'),'error');
monitored.recover();
monitored.now(before+9400);
await monitored.api.pollQuote();
assert.equal(monitored.hidden('trade-last'),true);
assert.equal(monitored.text('dir-30'),'看涨');
assert.equal(monitored.text('dir-45'),'已撤回');
assert.equal(monitored.db.issues('okx').length,1);
assert.equal(monitored.db.find('okx',bar).firstVisibleAt,before);
console.log('PASS active quote depth, stale price separation, coverage gap, API access, market switch and unchanged receipt');

// One original issue, no subsequent direction poll. Prove all three clocks
// through the real foreground quote path and the primary answer ledger.
const syntheticEnd=async(venue,due)=>{
  const h=(due-before)/60000;
  assert.ok(horizons.includes(h));
  return {venue,t:due+10,previous_t:due-5,trade_id:3000+10*h,previous_trade_id:2999+10*h,
    price:h===45?48991:49003,receivedAt:due+50};
};
const timed=await simulate({customSettlement:syntheticEnd});
assert.match(timed.text('timing-due'),/最后一档到期/);
for(const h of [2,5,10,15,20,25,30,32,35,40,45,47,50,55,60,62,65]) {
  const target=before+h*60000, id=3000+10*h;
  timed.now(target+2000);
  timed.price(h===2 || h===5 ? 49000 : [45,47,50].includes(h) ? 48991 : 49003);
  timed.id(id);
  timed.prior([{venue:'okx',t:target-5,trade_id:id-1,receivedAt:target+1995,price:49000}]);
  await timed.api.pollQuote();
  if(horizons.includes(h)) await timed.api.pollAnswers();
}
const timedData=(await timed.exportData()).markets[0];
assert.equal(timedData.issues.length,1);
assert.equal(timedData.issues[0].firstVisibleAt,before);
assert.equal(timedData.timing.enrolled,1);
assert.equal(timedData.timing.records[0].proofs.length,14);
for(const p of timedData.timing.records[0].proofs) {
  assert.equal(p.source,'recent');
  assert.equal(p.trade.previous_trade_id,p.trade.trade_id-1);
  assert.equal(p.due,before+p.offset*60000);
}
for(const h of timedData.timing.all) {
  assert.equal(h.paths,1);
  assert.equal(h.matched,1);
  assert.deepEqual(h.clocks.map(c=>c.matchedCorrect),[1,1,1]);
}
timed.click('sample-separate');
timed.click('timing-60');
assert.equal(timed.text('timing-2-hits'),'1/1');
assert.equal(timed.text('timing-2-rate'),'100.0%');
assert.match(timed.text('timing-path'),/完整路径 1 组/);
assert.match(timed.text('timing-fixed'),/固定退出 1 组/);
assert.equal(timed.hidden('timing-due'),true);
console.log('PASS original visible frame, all 17 raw boundaries, unchanged receipt, matched clocks, path and export');

async function incidentTape(venue, signalTime=1798706100000) {
  const text = gunzipSync(await readFile(new URL(
    '../d8/flow/inputs/'+venue+'.csv.gz',import.meta.url))).toString();
  return text.trimEnd().split('\n').slice(1).map(line=>{
    const [t,open,high,low,close,volume]=line.split(',').slice(0,6).map(Number);
    return {t,open,high,low,close,volume};
  }).filter(b=>b.t<=signalTime).slice(-289).map(b=>({...b,t:b.t-signalTime+bar}));
}

const tapeByVenue={okx:await incidentTape('okx'),bn:await incidentTape('bn')};
const savedRisk=memory();
const riskOptions={...priceCase,storage:savedRisk,tapeByVenue,initialEntry:entry};
const risk=await simulate(riskOptions);
const receipt=risk.db.find('okx',bar);
assert.deepEqual(receipt.guard.protection.original,[1,1,1]);
assert.equal(receipt.guard.protection.pivot,51202.8);
assert.deepEqual(receipt.guard.shown,[0,0,0]);
assert.equal(receipt.firstVisibleAt,before);
for (const h of horizons) {
  assert.equal(risk.text('dir-'+h),'暂缓');
  assert.equal(risk.text('dock-'+h),'暂缓');
  assert.equal(risk.text('why-'+h),'原判看涨');
}
assert.match(risk.text('dir-note'),/51,202.8.*USDT/);
assert.equal(risk.text('paper-action'),'方向冲突 · 暂缓');
assert.equal(risk.text('paper-entry'),'—');
assert.equal(risk.text('paper-stop'),'—');
const riskExport=(await risk.exportData()).markets[0];
assert.equal(riskExport.plans.length,0);
assert.equal(riskExport.paper.records.length,0);
assert.deepEqual(riskExport.issues[0].guard.protection.original,[1,1,1]);
const restored=await simulate({...riskOptions,fullFails:true,fastFails:true});
assert.equal(restored.text('dir-30'),'暂缓');
assert.deepEqual(restored.db.find('okx',bar),receipt);

// Older receipts keep their originally displayed direction in the ledger.
const priorStorage=memory();
await simulate({...priceCase,storage:priorStorage});
const upgraded=await simulate({...riskOptions,storage:priorStorage});
assert.equal(upgraded.text('dir-30'),'暂缓');
assert.equal(upgraded.db.find('okx',bar).calls[0].shown,1);
assert.equal(upgraded.text('paper-entry'),'—');
assert.equal(upgraded.text('paper-tp2'),'—');

// Reject evidence from the other exchange or an already expired structure.
const issueInput={...original,guard:receipt.guard};
assert.throws(()=>directionGroup({...issueInput,guard:{...receipt.guard,
  protection:{...receipt.guard.protection,venue:'bn'}}},receipt.quote,before),/冲突证据/);
assert.throws(()=>directionGroup({...issueInput,guard:{...receipt.guard,
  protection:{...receipt.guard.protection,end:bar}}},receipt.quote,before),/冲突证据/);

const afterExpiryTape={okx:await incidentTape('okx',1798706100000+12*step)};
assert.ok(afterExpiryTape.okx.at(-1).close>0);
const earlier=await simulate({...riskOptions,storage:memory(),tapeByVenue:afterExpiryTape,initialEntry:idleEntry,
  firstQuote:{...sameVenue,price:afterExpiryTape.okx.at(-1).close}});
assert.equal(earlier.db.find('okx',bar).guard.protection,undefined);
assert.notEqual(earlier.text('paper-action'),'方向冲突 · 暂缓');
console.log('PASS captured failed rebound, both cards, price hold, old receipts, reload and expiry');

const confidenceView=await simulate({...priceCase,storage:memory()});
const confidenceIssue=confidenceView.db.find('okx',bar);
assert.equal(confidenceView.text('confidence-30'),'历史 56.6%');
assert.match(confidenceView.text('confidence-evidence-30'),
  /673 \/ 1189.*55.0%–58.2%.*4216 \/ 8266.*164 \/ 290.*本机 暂无/);
assert.equal(confidenceView.hidden('confidence-empty'),true);
assert.equal(confidenceView.hidden('confidence-30'),false);
assert.equal(restored.hidden('confidence-30'),true);
assert.equal(restored.hidden('confidence-empty'),false);

confidenceView.now(before+11_000);
confidenceView.fail();
await confidenceView.api.pollQuote();
assert.equal(confidenceView.hidden('confidence-30'),true);
confidenceView.recover();
confidenceView.now(before+13_000);
await confidenceView.api.pollQuote();
assert.equal(confidenceView.text('confidence-30'),'历史 56.6%');
assert.deepEqual(confidenceView.db.find('okx',bar),confidenceIssue);

confidenceView.setDirection({...original,venue:'bn'});
confidenceView.setEntry({...idleEntry,venue:'bn'});
confidenceView.switchVenue();
await flushFrames();
assert.equal(confidenceView.text('confidence-30'),'历史 56.8%');
assert.match(confidenceView.text('confidence-evidence-30'),/674 \/ 1186/);
confidenceView.now(before+16_000);
confidenceView.price(50880);
await confidenceView.api.pollQuote();
assert.equal(confidenceView.hidden('confidence-30'),true);
assert.equal(confidenceView.hidden('confidence-evidence-30'),true);
console.log('PASS historical confidence cohort, interval, withheld, expiry, rebinding and original first display');
