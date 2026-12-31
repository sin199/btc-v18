// Replay archived candles through the actual public panel's model loaders and decision path.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {gunzipSync} from 'node:zlib';
import {loadConfidence,band} from './live/confidence.mjs';
import {loadOpportunity} from './live/opportunity.mjs';
import {loadDirection,direction} from './live/direction.mjs';
import {loadLocal,predictLocal} from './live/local.mjs';
import {loadD6,predictD6} from './live/d6.mjs';
import {contextFor,guardLocal} from './live/guard.mjs';
import {directionGroup,step} from './live/ledger.mjs';
import {loadOverlap,clusterTag,loadBands,atPaint,assess,storageTagOK,renderConfidence,breakEven,waitLimit,checkpoints} from './live/advisor.mjs';

const read=target=>readFile(new URL(target,import.meta.url));
const site=async url=>{
  if(url.pathname.endsWith('/overlap.json')) return new Response(await read('../confidence/overlap.json'));
  if(url.pathname.endsWith('/bands.json')) return new Response(await read('../confidence/bands.json'));
  const dir={c1:'confidence/reference',q1:'confidence/q1results/reference',
    d1:'forward/weights',d6:'d6/weights',local:'d6/local_weights'};
  const [_,model,venue]=url.pathname.match(/\/(c1|q1|d1|d6|local)-(okx|bn)\.json$/);
  return new Response(await read('../'+dir[model]+'/'+venue+'.json'));
};
const tamper=async url=>{
  const buf=new Uint8Array(await (await site(url)).arrayBuffer());
  buf[1]^=1;
  return new Response(buf);
};
const bands=await loadBands(site);
const overlap=await loadOverlap(site);
await assert.rejects(loadOverlap(tamper),/校验/);
await assert.rejects(loadOverlap(async()=>new Response("",{status:404})),/缺少/);
assert.equal(overlap("okx","select",4).band.net_wins,249);
assert.equal(overlap("bn","select",4).band.net_wins,45);
assert.equal(overlap("okx","weak",4),null);
assert.equal(overlap("okx","quiet",4),null);
assert.equal(overlap("wrong","select",4),null);
assert.equal(overlap("okx","split",4).band.hits,bands("okx",30,"split",4).hits);
const selection={id:'v23',venue:'okx',bar:30*step,guard:{c1:{groups:['select']}},calls:[{shown:1}]};
const visible={find:(venue,t)=>({venue,bar:t,guard:{c1:{groups:['quiet']}}})};
assert.deepEqual(clusterTag(visible,selection),{key:"first"});
assert.equal(clusterTag(null,selection).key,"unknown");
assert.equal(clusterTag({find(){throw Error("missing");}},selection).key,"unknown");
assert.equal(clusterTag({find:()=>({...selection,venue:"bn"})},selection).key,"unknown");
const mixed={find:(venue,t)=>t===selection.bar-5*step?{...selection,bar:t,calls:[{shown:-1}]}:null};
assert.deepEqual(clusterTag(mixed,selection),{key:"overlap",minutes:25,same:false});
assert.equal(clusterTag(visible,visible.find('okx',30*step)),null);
const recovered={find:(venue,t)=>t===selection.bar-step?{...selection,bar:t}:null};
assert.deepEqual(clusterTag(recovered,selection),{key:"overlap",minutes:5,same:true});
await assert.rejects(loadBands(tamper),/校验/);
await assert.rejects(loadBands(async()=>new Response("",{status:404})),/暂缺/);
assert.deepEqual(bands('okx',30,'select',4),{label:'同向，前 2%',hits:573,n:986,ci:[.53645091,.62579975]});
assert.notEqual(bands('bn',30,'select',4).n,986);
assert.equal(bands('okx',30,'split',4).hits,6229);
assert.equal(bands('okx',30,'weak',0).n,26330);
assert.equal(bands('okx',45,'select',1),null);
assert.equal(bands('wrong',30,'weak',1),null);
assert.equal(bands('bn',5,'select',4),null);
assert.equal(bands('okx',30,'quiet',4),null);
const keys=['open','high','low','close','volume'];
const readTape=async venue=>gunzipSync(await read('../joint-target/inputs/'+venue+'.csv.gz'))
  .toString('utf8').trim().split('\n').slice(1).map(line=>{
    const [t,...f]=line.split(',').map(Number);
    return {venue,t,...Object.fromEntries(keys.map((k,i)=>[k,f[i]]))};
  });
const historical=JSON.parse(await read('../confidence/agreement.json')).year;
assert.equal(historical.all.triple.now.hits,2822);
assert.equal(historical.all.triple.now.n,4925);
assert.equal(historical.all.agree.now.hits,3149);
assert.equal(historical.all.agree.now.n,5539);
const rows=new Map();
const ui={$:id=>{if(!rows.has(id)) rows.set(id,{}); return rows.get(id);},amount:n=>n.toFixed(2),stamp:String};
for(const venue of ['okx','bn']) {
  const [c1,q1,d1,d6,l1]=await Promise.all(
    [loadConfidence,loadOpportunity,loadDirection,loadD6,loadLocal].map(f=>f(venue,site)));
  assert.equal(c1.entry_support,false);
  assert.equal(q1.entry_support,false);
  assert.ok(Object.isFrozen(c1.reference[0].horizons[0].select));
  await assert.rejects(loadConfidence(venue,tamper),/校验/);
  await assert.rejects(loadOpportunity(venue,tamper),/校验/);
  const tape=await readTape(venue);
  const result=await read('../confidence/results/'+venue+'-recent/p98.csv');
  const cases=result.toString().trim().split('\n').slice(1).map(x=>x.split(',').slice(0,4).map(Number));
  let admitted=0;
  for(const [t,side,ref,stop] of cases) {
    const bars=tape.filter(c=>c.t<=t).slice(-1152), asOf=t+5000;
    const read={venue,bars,asOf}, fast={...read,bars:bars.slice(-289)};
    const q={t:t+5010,venue,price:ref,trade_id:12345,receivedAt:t+5100};
    const d=direction(venue,fast.bars,asOf,d1);
    d.context=contextFor(fast.bars);
    d.d6=predictD6(venue,fast.bars,asOf,d6);
    d.local=predictLocal(venue,fast.bars,asOf,l1);
    d.guard={...guardLocal(d,q),context:d.context};
    d.guard.c1=atPaint(c1,fast,d.guard);
    const issue=directionGroup(d,q,t+5300);
    const now=t+5800;
    const signal=assess(c1,read,issue,now,q);
    const record={signal,status:'pending_open',seenAt:now+10};
    assert.equal(signal.side,side);
    assert.equal(signal.plan.reference,ref);
    assert.ok(Math.abs(signal.plan.stop-stop)<1e-7);
    assert.deepEqual(signal.plan,band(bars,side));
    assert.ok(storageTagOK(record,issue));
    assert.equal(storageTagOK({...record,seenAt:t+90000},issue),false);
    assert.equal(storageTagOK({...record,signal:{...signal,used:4}},issue),false);
    assert.equal(storageTagOK({...record,signal:{...signal,initial:{...q,venue:'wrong'}}},issue),false);
    assert.equal(storageTagOK({...record,signal:{...signal,plan:{...signal.plan,stop:ref}}},issue),false);
    assert.throws(()=>assess(c1,read,issue,t+90000,{...q,t:t+89990,receivedAt:t+89995}),/限时/);
    assert.throws(()=>assess(c1,read,issue,t+11000,q),/限时/);
    assert.throws(()=>assess(c1,{...read,bars:bars.slice(0,-1)},issue,now,q),/同一根/);
    assert.throws(()=>assess(c1,{...read,bars:bars.slice(-289)},issue,now,q),/冷却/);
    const changed=structuredClone(read);
    changed.bars.at(-2).volume*=3;
    assert.throws(()=>assess(c1,changed,issue,now,q),/不一致/);
    const bad=structuredClone(d);
    bad.guard.c1.groups[0]='split';
    assert.throws(()=>directionGroup(bad,q,t+5300),/不一致/);
    const state={model:c1,historyOnly:q1,bands,overlap,group:issue,live:true,venue,withdrawn:[false,false,false],
      statusText:{},decision:signal,checking:false,now,quote:q,record};
    renderConfidence(ui,state);
    assert.equal(ui.$('c1-plan').hidden,false);
    assert.equal(ui.$('gates').hidden,false);
    assert.equal(ui.$('historical-cost').textContent.includes('353 个时段中 215 个没有模拟入场'),venue==='okx');
    assert.match(ui.$('alert-cluster').textContent,/记录不全/);
    assert.match(ui.$('strength-cost').textContent,venue==="okx"?/249 \/ 986/:/45 \/ 187/);
    renderConfidence(ui,{...state,book:visible});
    assert.match(ui.$('alert-cluster').textContent,/本轮首次/);
    renderConfidence(ui,{...state,overlap:null});
    assert.equal(ui.$('strength-cost').hidden,true);
    assert.equal(ui.$('cluster-sample').hidden,true);
    assert.equal(ui.$('c1-plan').hidden,false);
    renderConfidence(ui,{...state,overlap:()=>overlap(venue==="okx"?"bn":"okx","select",4)});
    assert.equal(ui.$('strength-cost').hidden,true);
    renderConfidence(ui,state);
    for(const k of ['rank','pair','vote','gap','quota']) assert.equal(ui.$('gate-'+k).className,'pass');
    const veto=waitLimit(side,q.price,issue.guard.limitBp,stop);
    assert.ok(ui.$('c1-veto').textContent.includes(veto.toFixed(2)));
    assert.match(ui.$('c1-veto').textContent,side>0?/跌至/:/升至/);
    if(venue==="okx"){
      assert.equal(ui.$('same-horizons').hidden,false);
      assert.match(ui.$('same-horizons').textContent,/2,822 \/ 4,925.*57\.30%/);
      const one=structuredClone(issue);
      one.guard.c1.groups[2]='aligned';
      renderConfidence(ui,{...state,group:one,record:null,decision:null});
      assert.match(ui.$('same-horizons').textContent,/3,149 \/ 5,539.*56\.85%/);
      renderConfidence(ui,{...state,withdrawn:[false,true,false]});
      assert.equal(ui.$('same-horizons').hidden,true);
      assert.equal(ui.$('same-horizons').textContent,'');
    } else assert.doesNotMatch(ui.$('same-horizons').textContent,/OKX|4,925|5,539/);
    const noVote=structuredClone(issue);
    noVote.guard.c1.scores[0]*=-1;
    noVote.guard.c1.groups[0]="split";
    renderConfidence(ui,{...state,group:noVote,record:null,decision:null});
    assert.equal(ui.$('same-horizons').hidden,true);
    assert.equal(ui.$('focus-direction').textContent,'分歧 · 观望');
    assert.match(ui.$('focus-reason').textContent,side>0?/G2 偏多，C1 偏空/:/G2 偏空，C1 偏多/);
    assert.equal(ui.$('gate-vote').className,'hold');
    assert.equal(ui.$('c1-veto').textContent,'');
    assert.equal(ui.$('c1-plan').hidden,true);
    renderConfidence(ui,state);
    assert.match(ui.$('same-30').textContent,/前 2%/);
    assert.equal(ui.$('strength-sample').hidden,false);
    if(venue==='okx') assert.match(ui.$('strength-sample').textContent,/573 \/ 986/);
    renderConfidence(ui,{...state,bands:null});
    assert.equal(ui.$('strength-sample').hidden,true);
    assert.equal(ui.$('c1-plan').hidden,false);
    assert.match(ui.$('same-30').textContent,/精选/);
    assert.match(ui.$('focus-status').textContent,side>0?/多向/:/空向/);
    assert.match(ui.$('q1-note').textContent,/扣费盈利/);
    for(const diff of [{checking:true},{live:false},{withdrawn:[true,false,false]},{paused:true},
      {quote:{...q,trade_id:q.trade_id-1}},{record:{...record,signal:{...signal,used:4}}},
      {now:t+step},{now:t+11000},{quote:{...q,price:stop}},{venue:'wrong'}]) {
      renderConfidence(ui,{...state,...diff});
      assert.equal(ui.$('c1-plan').hidden,true);
      assert.equal(ui.$('c1-past').hidden,true);
      assert.equal(ui.$('c1-band').textContent,'');
      if(diff.withdrawn||diff.paused||diff.live===false||diff.venue||diff.now||diff.quote?.trade_id<q.trade_id) {
        assert.equal(ui.$('strength-sample').hidden,true);
        assert.equal(ui.$('gates').hidden,true);
        assert.equal(ui.$('gate-rank').textContent,'—');
        assert.equal(ui.$('alert-cluster').hidden,true);
        assert.equal(ui.$('same-horizons').hidden,true);
        assert.equal(ui.$('strength-cost').hidden,true);
      }
    }
    admitted++;
  }
  if(venue==='okx') assert.equal(admitted,2);
  console.log('PASS',venue,admitted,'archived cases, checksums, G2 vs C1 integrity, live limits and adverse discontinuity');
}

for(const s of [-1,1]) {
  for(const bp of [0,7,15]) {
    const x=breakEven(s,49000,bp);
    assert.ok(Math.abs(10000*s*(x-49000)-bp*(49000+x))<1e-6);
    assert.ok(s*(x-49000)>=0);
  }
}
assert.throws(()=>breakEven(0,100));
assert.throws(()=>breakEven(1,0));
console.log("PASS exact two-leg cost threshold for both sides");

for(const s of [-1,1]){
  const limit=waitLimit(s,50000,20,50000-s*150);
  assert.ok(Math.abs(limit-(50000-s*100))<1e-7);
  assert.equal(waitLimit(s,50000,20,50000-s*75),50000-s*75);
  const tag={scores:[s*.2,s*.3,0],levels:[4,2,0]};
  assert.equal(checkpoints(tag,s,null).gap[0],"待核");
  assert.equal(checkpoints(tag,s,{reason:'spacing',used:1}).gap[1],"hold");
  assert.equal(checkpoints(tag,s,{reason:'quota',used:4}).quota[1],"hold");
  assert.equal(checkpoints(tag,s,{reason:'admitted',used:3}).quota[1],"pass");
  assert.equal(checkpoints(tag,0,{reason:'guard',used:3}).vote[0],"G2 观望");
  assert.equal(checkpoints({...tag,scores:[s*.2,-s*.3,0]},s,null).pair[1],"hold");
}
assert.throws(()=>waitLimit(0,50000,15,51000));
assert.throws(()=>waitLimit(1,50000,10,49000));
console.log("PASS agreement, strength, spacing, quota and first adverse boundary");
