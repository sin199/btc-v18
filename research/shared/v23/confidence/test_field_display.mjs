// Test the sealed replay in memory. No test record is bundled in the research deliverable.
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
import vm from 'node:vm';
const read=f=>readFileSync(new URL(f,import.meta.url),'utf8');
const terms=[30,45,60], key=h=>String(h);
const byTerm=f=>Object.fromEntries(terms.map(h=>[key(h),f(h)]));
function fixture(){
  const first=1798650000000;
  const observations=Array.from({length:240},(_,i)=>{
    const t=first+i*300000,batch=Math.floor(i/5)+1;
    if(i<16)return {t,batch,missing:true};
    const side=[0,1,-1,-1,1][i%5],issued=t+8002,price=100,limit=15;
    const group=['quiet','select','split','aligned','weak'][i%5];
    const calls=terms.map(h=>{
      const due=issued+h*60000,truth=i===239?null:i%3-1;
      return {h,truth,group,reason:side?'agree':'trend',level:i%5,g2:side,due,
        end:truth==null?null:due+11,end_id:2040123456,end_price:100+truth};
    });
    return {t,batch,trade:2000080017+i,quoted:t+6030,issued,ref:100,price,limit,
      timely:i!==239,calls,tag:i===16?'admitted':'strength'};
  });
  const pair={n:3,hits:1,up:1,down:2,up_hits:1,down_hits:0,calls:4,same_d1:2,reverse_hits:1};
  const row={observations:224,settled:223,...Object.fromEntries(['g2','select','aligned','weak','split','d1','quiet'].map(k=>[k,pair]))};
  const stats=byTerm(()=>({all:row,grid:row,nonoverlap:row}));
  const net={n:1,wins:1,mean:31,pf:null};
  const costs={g2:net,select:net};
  const directions=byTerm(()=>({all:costs,grid:costs,nonoverlap:costs}));
  const entries={c1:{n:1,net,target:1,hit30:1,stress:{...net,mean:15},status:{filled:1}},
    original:{n:1,net:{n:0,wins:0,pf:null,mean:null}},q1:{n:0,net:{n:0,wins:0,pf:null,mean:null}}};
  const plan={t:observations[16].t,side:1,lower:99.85,upper:100.15,stop:99.85,opening:100,
    open_at:observations[16].t+300000};
  const plans=[{...plan,model:'c1',target:100.45,exit:100.45,status:'filled',reason:'target',net:30.97},
               {...plan,t:observations[17].t,model:'original',status:'wait_stop'}];
  const batches=Array.from({length:48},(_,i)=>({batch:i+1,event:10023+i,commit:"e".repeat(40),push:first+(5*i+4)*300000+15000}));
  return {observations,first,last:observations.at(-1).t,batches,entries,directions,stats,
    gate_counts:{missing:16,plans_before_open:1,passed:{observed:224,strong:9,aligned:8,spaced:6,quota:5,admitted:1}},
    tip:"a".repeat(40),observed:224,timely:223,plans,prices:null,calibration:byTerm(()=>({brier_flat:.25,brier_band:.249}))};
}
let doc=read('results/study.html');
const data=JSON.parse(doc.match(/id="evidence">([\s\S]*?)<\/script>/)[1]);
const simulated=!data.proof;
if(simulated){
  data.proof=fixture();
  doc=doc.replace('<section id="proof" hidden></section>',()=>read('field.template.html'))
      .replace('// FIELD_WINDOW',()=>read('field.js'));
}
const source=doc.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
const ids=[...doc.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
assert.equal(ids.length,new Set(ids).size);
const toggles={tabs:['tab','history','proof'],horizons:['h',...terms],costs:['cost',0,7,15],
  'field-terms':['term',...terms]};
const nodes=new Map();
for(const id of [...ids,...Array.from({length:240},(_,i)=>'field-tick-'+i)]) {
  const [prop,...values]=toggles[id]||[];
  const buttons=values.map(v=>({dataset:{[prop]:String(v)},setAttribute(k,val){this[k]=val}}));
  nodes.set(id,{id,innerHTML:'',textContent:'',clientWidth:400,hidden:false,value:'',
    querySelectorAll:()=>buttons,buttons,options:[{},{},{},{}],setAttribute(k,v){this[k]=v}});
}
const get=id=>{assert.ok(nodes.has(id),id);return nodes.get(id)};
get('evidence').textContent=JSON.stringify(data);
get('period').value='okx-year';
get('tabs').hidden=true;
const context=vm.createContext({document:{getElementById:get},window:{addEventListener(){}}});
vm.runInContext(source,context);
assert.equal(get('tabs').hidden,false);
get('tabs').buttons[1].onclick();
const f=data.proof;
const gates=f.gate_counts;
assert.ok(get("field-funnel").textContent.includes("强度达前 2% 的有 "+gates.passed.strong+" 格"));
assert.ok(get("field-funnel").textContent.includes("获 G2 确认 "+gates.passed.admitted+" 格"));
assert.ok(get("field-funnel").textContent.includes("缺测 "+gates.missing+" 格"));
const check=(...good)=>{
  for(const id of good) {
    const e=get(id);
    assert.doesNotMatch(e.textContent+e.innerHTML,/NaN|Infinity|undefined|\[object |Invalid Date|@@|@\{/);
  }
};
function change(k,v){
  get(k).value=String(v);
  get(k).onchange();
}
const names=['field-tiles','field-groups','field-side','field-score','field-limit','field-baseline','field-scope',
  'field-second','field-cover','field-timing','field-files','field-detail','field-counts','field-plans',
  'field-order-list','field-map','field-choice'];
assert.equal(get('proof').hidden,false);
assert.equal(get('history').hidden,true);
assert.match(get('field-files').innerHTML,/closed\.json/);
assert.ok(get('field-files').innerHTML.includes(f.tip));
for(const [j,button] of get('field-terms').buttons.entries()){
  button.onclick();
  for(const group of ['grid','nonoverlap','all']){
    change('sample-method',group);
    const q=f.stats[terms[j]][group];
    assert.ok(get('field-tiles').innerHTML.includes(q.select.hits+' / '+q.select.n));
    assert.ok(get('field-scope').textContent.includes('取到 '+q.observations+' 格'));
    assert.equal(get('field-second').hidden,group!=='all');
    check(...names);
  }
  for(const [op,take] of [
    ['select',r=>r.calls?.[j].group==='select'],['long',r=>r.calls?.[j].g2===1],
    ['short',r=>r.calls?.[j].g2===-1],['plans',r=>f.plans.some(p=>p.t===r.t)],
    ['miss',r=>r.calls?.[j].g2&&r.calls[j].truth!=null&&r.calls[j].g2!==r.calls[j].truth],
    ['missing',r=>r.missing],['all',()=>true]]){
    change('field-search',op);
    const n=f.observations.filter(take).length;
    assert.equal(get('field-choice').disabled,n===0);
    assert.equal((get('field-choice').innerHTML.match(/<option value=/g)||[]).length,n);
    assert.equal((get('field-map').innerHTML.match(/data-idx=/g)||[]).length,240);
    if(n>1){
      if(!get('field-next').disabled)get('field-next').onclick();
      if(!get('field-prev').disabled)get('field-prev').onclick();
    }
    check(...names);
  }
  for(const [i,r] of f.observations.entries()){
    change('field-choice',i);
    const t=get('field-detail').innerHTML;
    assert.ok(t.includes(f.batches[r.batch-1].commit));
    if(r.missing) assert.ok(t.includes('缺测')&&!t.includes('起价'));
    else {
      assert.ok(t.includes(String(r.trade)));
      assert.ok(t.includes(terms[j]+' 分钟'));
      if(r.calls[j].end_id)assert.ok(t.includes(String(r.calls[j].end_id)));
      if(r.calls[j].truth==null)assert.ok(t.includes('未核'));
    }
    check('field-detail');
  }
  get('field-map').onclick({target:{dataset:{idx:'0'}}});
  assert.equal(get('field-choice').value,'0');
  get('field-map').onkeydown({target:{dataset:{idx:'0'}},key:'ArrowDown',preventDefault(){}});
  assert.equal(get('field-choice').value,'12');
  for(const plan of f.plans) {
    const i=String((plan.t-f.first)/300000);
    get('field-order-list').onclick({target:{dataset:{jump:i}}});
    assert.equal(get('field-choice').value,i);
    assert.match(get('field-detail').innerHTML,/价带/);
    check('field-detail');
  }
}
get('tabs').buttons[0].onclick();
assert.equal(get('proof').hidden,true);
assert.equal(get('history').hidden,false);
assert.match(get('headline').innerHTML,/56\.91%/);
console.log("PASS",simulated?"in-memory fixture":"closed study","240 slots, 3 horizons, 3 sampling clocks, filtering, links and plan outcomes");
