import worker from '../worker/index.js';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {createRequire} from 'node:module';
const ref=createRequire(import.meta.url)('../src/muse.txt');
const request=path=>worker.fetch(new Request('https://v14.local'+path));
const src=await (await request('/v14')).text();
const js=src.split('<script>')[1].split('</script>')[0];
const ids=Object.fromEntries([...src.matchAll(/ id="([a-zA-Z]+)"/g)].map(x=>[x[1],{dataset:{},replaceChildren(){}}]));
const env={document:{getElementById:k=>ids[k],querySelectorAll:()=>[]},setTimeout,clearTimeout,AbortController,fetch,localStorage:{getItem(){return null},setItem(){}}};
const lib=vm.runInNewContext(js.slice(0,js.indexOf("$('refresh').onclick"))+`
;({volumeDay,dayStart,scores,replayDay,inspect,snapshot,historyPath,refreshDay,
 render(z){data={...z,info:inspect(z)};show();bindDayControls();return refreshDay(data,true)},
 mark:collectLocal,
 observedHere,dayCache,clearView})`,env);
const H=3600000,D=24*H,F=H/12;
const midnight=Date.parse('2026-12-15T16:00:00Z');
assert.equal(lib.dayStart(midnight-1),midnight-D);
assert.equal(lib.dayStart(midnight),midnight);
assert.equal(lib.scores([],[]).rate,'—');
const tally=lib.scores([{s:1,price:2,finish:3,lost:1},{s:-1,price:2,finish:1},{s:1,price:2,finish:1},{s:-1,price:2,finish:3},{s:-1,price:2,finish:2},{s:1,price:2}],[{lead:10},{seen:true},{}]);
assert.deepEqual({...tally},{correct:2,wrong:2,waiting:1,flat:1,lost:1,settled:5,rate:'40.0%',hit:1,miss:1,pending:1});
for(const path of ['hist-swap-1234567890000','hist-foo-'+midnight,'hist-hour-'+(midnight+1),'hist-idx-'+(Math.floor(Date.now()/D)+1)*D,'hist-mark-0000000000000/secret']){
 assert.equal((await request('/okx/'+path)).status,404)
}
const feed=async key=>{
 const res=await request('/okx/'+key);
 assert.equal(res.status,200,key);
 return (await res.json()).data
};
const z=await lib.snapshot(feed),today=lib.dayStart(z.cut);
const cache=lib.dayCache;
let totalD=0,totalW=0;
for(let i=0;i<7;i++){
 const left=today-D*i;
 const a=await lib.replayDay(z,left,feed);
 const tally=lib.scores(a.rows,a.warnings);
 const xs=[...cache.five.values()].sort((a,b)=>a.t-b.t);
 const hs=[...cache.hour.values()].sort((a,b)=>a.t-b.t);
 assert.equal(a.stop,Math.min(z.cut,left+D+5*F));
 const tIndex=new Map(xs.map((b,i)=>[b.t+F,i]));
 const expected=xs.filter(x=>x.t>=left-F&&x.t+F<left+D&&x.t+F<=z.cut);
 assert.equal(expected.length,Math.min(288,(z.cut-left)/F+1));
 // Separate 5-minute checks use the original Muse infer(), reinitializing the cooldown each time.
 for(const x of expected){
  const t=x.t+F,end=tIndex.get(t);
  const bars=xs.slice(end-184,end+1);
  for(const b of bars.slice(-13)){
   const k=b.t% D/F;
   if(b.rvol==null){
    const vs=volumes(b.t,k);
    b.rvol=20*b.v/vs.reduce((a,b)=>a+b)
   }
  }
  const result=ref.infer(bars,hs.filter(h=>h.t+H<=t).slice(-180));
  const r=a.rows.find(v=>v.t===t),w=a.warnings.find(v=>v.t===t);
  assert.equal(r?.s||0,result.call);
  assert.equal(w?.s||0,result.call||result.prior?0:result.radar);
  if(r){
   assert.equal(r.price,x.c);
   assert.equal(r.finish,t+6*F<=z.cut?xs[end+6].c:undefined);
   assert.equal(r.due,t+6*F)
  }
 }
 assert.equal(a.rows.length,tally.settled+tally.waiting);
 assert.equal(a.warnings.length,tally.hit+tally.miss+tally.pending);
 console.log(new Date(left+8*H).toISOString().slice(0,10),expected.length,'closes',JSON.stringify(tally));
 totalD+=a.rows.length;totalW+=a.warnings.length
}
function volumes(t,k){
 const d=Math.floor(t/D);
 return Array.from({length:20},(_,i)=>(lib.volumeDay(d-i-1)||cache.vol.get(d-i-1))[k])
}
console.log('7 day replay PASS',totalD,'directions',totalW,'alerts',new Date(z.cut).toISOString());
const sample={s:-1,t:z.cut,price:50000,band:[49900,50100]};
const observe=dt=>lib.mark({at:z.cut+dt,cut:z.cut,info:{rows:[sample],warnings:[]}});
observe(90000);assert.equal(lib.observedHere.size,0);
env.document.hidden=true;observe(10000);assert.equal(lib.observedHere.size,0);
env.document.hidden=false;observe(15000);observe(20000);assert.equal(lib.observedHere.size,1);
lib.observedHere.clear();
await lib.render(z);
assert.equal(ids.dayBody.hidden,false);
assert.ok(ids.dayUntil.textContent.includes('北京时间'));
assert.equal(ids.dayDate.innerHTML.match(/<option/g).length,7);
assert.ok(ids.dailyLink.textContent.includes('今日'));
ids.dayLocal.onchange({target:{checked:true}});
assert.ok(ids.dayMode.textContent.includes('90 秒'));
ids.dayLocal.onchange({target:{checked:false}});
ids.dayDate.onchange({target:{value:String(today-D)}});
await new Promise(r=>setTimeout(r,30));
assert.ok(ids.dayCount.textContent);
assert.equal(ids.dayBody.hidden,false);
assert.equal(ids.dayDate.value,String(today-D));
ids.dayDate.onchange({target:{value:String(today-6*D)}});
ids.dayDate.onchange({target:{value:String(today)}});
await new Promise(r=>setTimeout(r,60));
assert.equal(ids.dayDate.value,String(today));
assert.equal(ids.dayBody.hidden,false);
assert.ok(ids.dailyLink.textContent.includes('今日'));
lib.clearView(false,'模拟断线');
assert.ok(ids.dayBody.hidden);assert.ok(ids.dayStatus.textContent.includes('暂停'));
const blank=()=>({five:new Map(),hour:new Map(),vol:new Map()});
await assert.rejects(lib.replayDay(z,today-7*D,feed,blank()),/范围/);
await assert.rejects(lib.replayDay(z,today-2*D,async()=>[],blank()),/连续/);
console.log('Day selection, local filtering, pause and incomplete data PASS');
