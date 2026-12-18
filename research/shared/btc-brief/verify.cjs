'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const {pathToFileURL} = require('node:url');
const {resolve} = require('node:path');
const {parseJournal, outcome, summarize} = require('./brief.js');
const [, , path, dist] = process.argv;
const html = fs.readFileSync(path,'utf8');
const scripts = [...html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)].map(m=>m[1]);
assert.equal(scripts.length,2);
assert(!html.includes('@@'));
assert(!/\b(fetch|XMLHttpRequest|WebSocket|localStorage|sessionStorage|sendBeacon)\b/.test(scripts[1]));
const data = JSON.parse(scripts[0]);
const ids = [...html.matchAll(/\sid="([\w-]+)"/g)].map(m=>m[1]);
assert.equal(ids.length,new Set(ids).size);
assert(html.includes("connect-src 'none'"));
const wanted = {
  clean:{bn:[569,284,231,58,32,'-14.35'],okx:[558,272,225,55,35,'-16.97']},
  archive:{bn:[554,279,236,50,29,'-14.79'],okx:[568,275,225,60,37,'-16.42']},
  flow:{bn:[74,47,41,4,3,'3.35'],okx:[77,48,40,3,3,'-1.29']}
};
for(const mode in wanted)for(const venue in wanted[mode]){
  const {n,right,wins,hits,early,net}=summarize(data[mode][venue].rows.map(outcome));
  assert.deepEqual([n,right,wins,hits,early,net.toFixed(2)],wanted[mode][venue]);
}
function button(prop,value){
  return {dataset:{[prop]:value},setAttribute(k,v){this[k]=v}};
}
const el = Object.fromEntries(ids.map(id=>[id,{textContent:'',innerHTML:'',replaceChildren(){this.innerHTML=''}}]));
el.modes.children=Object.keys({...wanted,local:0}).map(key=>button('mode',key));
el.venues.children=['bn','okx'].map(key=>button('venue',key));
el.size.value='10000';
el.dataset.textContent=scripts[0];
vm.runInNewContext(scripts[1],{document:{getElementById(id){assert(el[id],id);return el[id]}}});
for(const tab of el.modes.children.slice(0,3)){
  tab.onclick();
  assert.equal(tab['aria-pressed'],'true');
  for(const venue of el.venues.children){
    venue.onclick();
    const info=wanted[tab.dataset.mode][venue.dataset.venue];
    assert(el.result.innerHTML.includes(info[5].replace('-','−')));
    assert(el.result.innerHTML.includes(info[2]+' 次 · '));
    el.filter.value='lost';el.filter.onchange();
    assert(el.page.textContent.startsWith('共 '+(info[1]-info[2])+' 条'));
    el.filter.value='all';el.filter.onchange();
    let count=0;
    for(;;) {
      count+=(el.rows.innerHTML.match(/<tr>/g)||[]).length-1;
      assert(count<=info[0]);
      if(el.next.disabled)break;
      el.next.onclick();
    }
    assert.equal(count,info[0]);
    el.back.onclick();
    assert(!el.next.disabled);
  }
}
el.size.value='1000';el.size.onchange();
assert(el.result.innerHTML.includes('−0.13'));
el.size.value='100000';el.size.onchange();
assert(el.result.innerHTML.includes('−12.95'));
el.size.value='10000';el.size.onchange();
console.log('6 datasets, totals, costs, sides, filter, navigation and 3 size controls passed');
async function run() {
  const {csv} = await import(pathToFileURL(resolve(dist,'journal.mjs')));
  const start=Date.UTC(2026,11,16),end=start+300000;
  const base={kind:'V19-W08',start,end,recorded:end+42000,close:200,cut:.2};
  const up={...base,venue:'bn',side:1,long:.21,short:.01,result:{checked:end+3600100,entry:201,finish:201.1}};
  const down={...base,venue:'okx',side:-1,short:.27,long:0,result:{checked:end+3600123,entry:199,finish:188}};
  const pending={...up,end:end+3600000,recorded:end+3601000,result:null};
  const raw=csv([up,down,pending]);
  const parsed=parseJournal(raw);
  assert.equal(parsed.bn.pending,1);
  assert.equal(parsed.okx.rows.length,1);
  const bn=summarize(parsed.bn.rows.map(outcome));
  assert.equal(bn.right,1);assert.equal(bn.wins,0);
  assert.equal(summarize(parsed.okx.rows.map(outcome)).wins,1);
  for (const bad of [csv([up,up]),raw.replace('201.1','201.2'),raw.replace('settled','pending'),
    raw.replace('bn','<script>'),csv([]),raw.replace('V19-W08','V20'),raw.replace('199,188','0,188')]){
    assert.throws(()=>parseJournal(bad));
  }
  const upload=async raw=>el.file.onchange({target:{files:[{size:raw.length,text:async()=>raw}]}});
  el.modes.children[3].onclick();assert(el.board.hidden);
  await upload(raw);
  assert(!el.board.hidden);
  assert.match(el.period.textContent,/已核对 1 条，待核对 1 条/);
  assert(!el.result.innerHTML.includes('捕捉率'));
  el.venues.children[1].onclick();assert.match(el.period.textContent,/OKX/);
  await upload(csv([pending]));assert(el.ledger.hidden);
  assert(!el.result.innerHTML.includes('0%'));
  await upload('wrong');assert(el.board.hidden);
  await upload(raw);el.forget.onclick();assert(el.board.hidden);
  assert(!el.result.innerHTML && !el.rows.innerHTML && !el.feedback.textContent);
  console.log('V19 export, pending/settled, malformed and duplicate rejection, local import and clearing passed');
}
run().catch(e=>{console.error(e);process.exitCode=1});
