import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import vm from 'node:vm';
import * as advisor from './live/advisor.mjs';
import {band} from './live/confidence.mjs';
const sampleModel=JSON.parse(await readFile(new URL('../confidence/reference/okx.json',import.meta.url)));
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
async function flushFrames() {
  for (let i=0; i<6; i++) await new Promise(resolve=>setImmediate(resolve));
}
async function simulate({visible=true, dockFits=true, storage=memory(), tapNow=before, quoteFails=false,
  cannotReadDirection=false, fullFails=false, fastFails=false, startStop=false,
  focus=false, badPath=false, adverse=false, cannotReadD6=false, independent=[.1,-.1,.1], local=[.1,-.1,.1], slope=1}={}) {
  let now=tapNow, view=visible, servedQuote=sameVenue, failure=quoteFails, stopTouched=startStop;
  let shortFailure=fastFails, directionFetches=0;
  let currentEntry=entry, currentDirection=original;
  const handlers = new Map();
  let downloaded;
  class TempURL extends URL {
    static createObjectURL(blob){downloaded=blob;return 'blob:offline';}
    static revokeObjectURL(){}
  }
  const elements = new Map(ids.map(id=>[id,{textContent:'',hidden:false,style:{},
    getBoundingClientRect:()=>id==='directions' && view ?
      {left:12,right:310,top:80,bottom:160,width:298,height:80} :
      id==='direction-dock' && dockFits ?
        {left:0,right:320,top:624,bottom:680,width:320,height:56} : {width:0,height:0}}]));
  const venues = [{dataset:{venue:'okx'},setAttribute(){}},{dataset:{venue:'bn'},setAttribute(){}}];
  const doc = {visibilityState:'visible',getElementById:id=>elements.get(id),createElement:()=>({click(){}}),
    addEventListener:(k,v)=>handlers.set(k,v),querySelectorAll:q=>q==='[data-venue]'?venues:[]};
  class Time extends Date {static now(){return now;}}
  const context = vm.createContext({document:doc,window:{innerWidth:320,innerHeight:680,addEventListener(){}},
    localStorage:storage,navigator:{},Date:Time,Intl,Blob,URL:TempURL,AbortSignal,TextDecoder,Uint8Array,
    crypto:{subtle:{digest:async()=>Buffer.from('e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3','hex')}},
    fetch:async()=>({ok:true,arrayBuffer:async()=>new TextEncoder().encode('{}').buffer}),
    requestAnimationFrame:callback=>setImmediate(callback),setInterval(){},setTimeout,clearTimeout});
  const snapshot = venue=>({venue,bars:Array.from({length:13},(_,i)=>({
    t:Math.floor(now/step)*step-(12-i)*step,close:49010+(i-12)*slope,high:49011+(i-12)*slope,low:49009+(i-12)*slope,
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
      planPath:async(venue,s)=>{
        if(s.version==='V23-C1'&&badPath) throw Error('等候期行情缺失');
        return {...servedQuote,bar:s.t,checkedAt:now,stopTouched,guardTouched:s.version==='V23-C1'&&adverse};
      },
      opening:async()=>({status:'entry_confirmed',open_trade:{price:49000,trade_id:900}}),
      settlement:async(venue,due)=>({venue,t:due+1,price:49100,trade_id:2000,
        previous_trade_id:1999,previous_t:due-1,receivedAt:now}),
    },
    './model.mjs':{latest:()=>currentEntry},
    './direction.mjs':{loadDirection:async()=>{if (cannotReadDirection) throw Error('测试方向权重缺失'); return {};},
      direction:()=>({...currentDirection})},
    './guard.mjs':await import('./live/guard.mjs'),
    './local.mjs':{loadLocal:async()=>({}),
      predictLocal:(venue,bars)=>({version:'V23-L1',venue,t:bars.at(-1).t,scores:local})},
    './d6.mjs':{loadD6:async()=>{if(cannotReadD6)throw Error('D6 权重缺失');return {};},
      predictD6:(venue,bars)=>({version:'V23-D6',venue,t:bars.at(-1).t,scores:independent,cuts:[.04,.04,.04]})},
    './advisor.mjs':!focus?advisor:{...advisor,
      atPaint:(m,window,guard)=>m&&window.venue==='okx'?{version:'V23-C1',venue:'okx',t:bar,
        scores:[.3,.25,.01],levels:[4,3,0],groups:['select','split','weak']}:null,
      assess:(m,window,issue,time,q)=>({...issue.guard.c1,side:1,plan:band(window.bars,1),
        used:1,observed_ms:time,reason:'admitted',valid_before:issue.bar+step,initial:issue.quote,
        issue:issue.id,limitBp:issue.guard.limitBp}),
    },
    './confidence.mjs':{loadConfidence:async v=>{if(focus&&v==='okx') return sampleModel;throw Error('独立校准资料暂缺');}},
    './opportunity.mjs':{loadOpportunity:async()=>{throw Error('独立路径资料暂缺');}},
    './ledger.mjs?v=g2':await import('./live/ledger.mjs'),
  };
  const src = new vm.SourceTextModule(app+'\nexport {tick,refresh,pollDirection,pollQuote,pollPlans,pollAnswers,evaluateFocus};',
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
    hidden:id=>elements.get(id).hidden,fail:()=>{failure=true;},recover:()=>{failure=false;},
    recoverDirection:()=>{shortFailure=false;},directionFetches:()=>directionFetches,stop:()=>{stopTouched=true;},
    now:t=>{now=t;servedQuote={...servedQuote,t:t-10,receivedAt:t-5,trade_id:servedQuote.trade_id+1};},
    price:p=>{servedQuote={...servedQuote,price:p};},
    independent:s=>{independent=s;},local:s=>{local=s;},
    view:v=>{view=v;},setDirection:d=>{currentDirection=d;},setEntry:s=>{currentEntry=s;},
    hide:()=>{doc.visibilityState='hidden';handlers.get('visibilitychange')();},
    show:()=>{doc.visibilityState='visible';handlers.get('visibilitychange')();},
    setPath:({fail=false,touch=false}={})=>{badPath=fail;adverse=touch;},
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
assert.equal(tested.text('dir-45'),'待核验','new close cannot reuse an old model');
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

// C1's plan is a separate, fail-closed paper record. Simulate the browser lifecycle with two ledgers.
const c1Store=memory();
const marked=await simulate({focus:true,storage:c1Store});
await marked.api.evaluateFocus();
assert.equal(marked.text('grade-30'),'精选');
assert.equal(marked.text('dock-grade-30'),'精选');
assert.equal(marked.text('grade-45'),'分歧');
assert.equal(marked.text('grade-60'),'偏弱');
assert.equal(marked.text('dir-30'),'看涨');
assert.equal(marked.text('focus-status'),'模拟多向候选');
assert.match(marked.text('history-summary'),/56\.9%.*3,171.*5,572.*52\.2%/);
assert.match(marked.text('focus-fee'),/231.*43.*-13\.95/);
assert.equal(marked.hidden('c1-plan'),false);
assert.equal(marked.hidden('c1-past'),true);
assert.equal(marked.db.plans('okx').length,1);
const c1key='v23-c1-shadow-v1/';
const getPlans=m=>createLedger(m,()=>{},c1key).plans('okx');
assert.equal(getPlans(c1Store).length,1);
assert.equal(getPlans(c1Store)[0].signal.plan.reference,49010);
assert.equal(marked.db.plans('okx')[0].signal.plan.reference,49000);
const packed=await marked.exportData();
assert.equal(packed.markets[0].confidence.stats[0].pending,1);
assert.equal(packed.markets[0].confidence.plans.length,1);
marked.hide();
assert.equal(marked.hidden('c1-plan'),true);
assert.equal(marked.hidden('c1-past'),true);
const reloadC1=await simulate({focus:true,storage:c1Store,badPath:true});
await reloadC1.api.pollDirection();
await reloadC1.api.pollPlans();
reloadC1.api.tick();
await flushFrames();
assert.equal(reloadC1.text('dir-30'),'看涨');
assert.equal(reloadC1.hidden('c1-plan'),true);
assert.equal(reloadC1.hidden('c1-past'),true);
reloadC1.setPath();
await reloadC1.api.pollPlans();
assert.equal(reloadC1.hidden('c1-plan'),false);
reloadC1.now(before+6100);
await reloadC1.api.pollQuote();
assert.equal(reloadC1.hidden('c1-plan'),true);
await reloadC1.api.pollPlans();
assert.equal(reloadC1.hidden('c1-plan'),false);
reloadC1.setPath({touch:true});
await reloadC1.api.pollPlans();
assert.equal(reloadC1.hidden('c1-plan'),true);
assert.equal(reloadC1.hidden('c1-past'),false);
assert.match(reloadC1.text('c1-last'),/方向失效价/);
assert.equal(getPlans(c1Store)[0].status,'guard_touch');
assert.equal(reloadC1.db.plans('okx')[0].status,'pending_open');
reloadC1.setPath();
await reloadC1.api.pollPlans();
assert.equal(reloadC1.hidden('c1-plan'),true);
reloadC1.price(48925);
reloadC1.now(before+7500);
await reloadC1.api.pollQuote();
assert.equal(reloadC1.text('grade-30'),'已撤回');
reloadC1.price(49000);
reloadC1.now(time+4000);
await reloadC1.api.pollAnswers();
const realized=(await reloadC1.exportData()).markets[0].confidence.stats[0];
assert.deepEqual([realized.n,realized.hits,realized.withdrawn,realized.calls],[1,1,1,1]);
assert.deepEqual([realized.aboveCost,realized.g2_n,realized.g2_hits,realized.g2_calls],[1,1,1,1]);
assert.match(reloadC1.text('c1-fee-audit'),/超过往返费用 1 \/ 1/);
reloadC1.switchVenue();
await flushFrames();
assert.equal(reloadC1.hidden('c1-plan'),true);
assert.equal(reloadC1.hidden('c1-past'),true);
const noPage=await simulate({focus:true,fullFails:true});
await noPage.api.evaluateFocus();
assert.equal(noPage.text('grade-30'),'精选');
assert.equal(noPage.hidden('c1-plan'),true);
const lateStore=memory();
const latePlan=await simulate({focus:true,storage:lateStore,badPath:true});
await latePlan.api.evaluateFocus();
assert.equal(latePlan.hidden('c1-plan'),true);
latePlan.now(bar+90000);
latePlan.setPath();
await latePlan.api.pollQuote();
await latePlan.api.evaluateFocus();
assert.equal(getPlans(lateStore).length,0);
const failStore=memory(), put=failStore.setItem;
const needsStorage=await simulate({focus:true,storage:failStore});
await needsStorage.api.evaluateFocus();
failStore.setItem=(k,v)=>{if(k.startsWith(c1key))throw Error('quota');put(k,v);};
needsStorage.setPath({touch:true});
await needsStorage.api.pollPlans();
assert.equal(needsStorage.hidden('c1-plan'),true);
assert.match(needsStorage.text('c1-last'),/记录失败/);
assert.equal(needsStorage.text('dir-30'),'看涨');
const expires=await simulate({focus:true});
await expires.api.evaluateFocus();
expires.now(bar+step+1000);
await expires.api.pollQuote();
await expires.api.pollPlans();
assert.equal(expires.hidden('c1-plan'),true);
assert.match(expires.text('c1-last'),/开盘满足模拟入场/);
console.log('PASS C1 annotation, independent ledger, fee display, stale/hidden/expired plan, recovery and terminal veto');
