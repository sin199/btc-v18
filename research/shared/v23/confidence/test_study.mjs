// Offline unit checks with a deliberately small element stub. No browser or live network.
import assert from 'node:assert/strict';
import vm from 'node:vm';
import {readFileSync} from 'node:fs';
const doc=readFileSync(process.argv[2]||new URL('./results/study.html',import.meta.url),'utf8');
const attr=key=>new RegExp(' '+key+'="([^"]+)"','g');
const ids=[...doc.matchAll(attr('id'))].map(m=>m[1]);
assert.equal(new Set(ids).size,ids.length);
const tabs={
  tabs:{tab:['history','proof']},horizons:{h:['30','45','60']},costs:{cost:['0','7','15']},
};
const seen=new Map();
function el(id){
  const buttons=[];
  for(const [key,values] of Object.entries(tabs[id]||{})) {
    values.forEach(value=>buttons.push({dataset:{[key]:value},setAttribute(k,v){this[k]=v}}));
  }
  return {id,clientWidth:600,innerHTML:'',textContent:'',value:'',hidden:false,options:[{},{},{},{}],
    setAttribute(k,v){this[k]=v},querySelectorAll:n=>buttons,buttons};
}
for(const id of ids) seen.set(id,el(id));
function node(id){
  assert.ok(seen.has(id),id);
  return seen.get(id);
}
node('period').value='okx-year';
node('evidence').textContent=doc.match(/id="evidence">([\s\S]*?)<\/script>/)[1];
const script=doc.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
const context=vm.createContext({document:{getElementById:node},window:{addEventListener(k,v){const prior=this[k];this[k]=(...args)=>{prior?.(...args);v(...args)}}}});
vm.runInContext(script+'\nglobalThis.values=()=>({at,cases,h,fee,tab,dataset,monthIndex});',context);
const title=()=>node('headline').innerHTML;
assert.match(title(),/56\.91%/);
assert.match(title(),/\+4\.66/);
assert.match(title(),/5\.31%/);
assert.match(node('cost-note').textContent,/231.*43.*−13\.95/);
assert.equal(context.values().cases.length,268);
assert.equal(node('amplitude').hidden,false);
assert.match(node('distance').innerHTML,/1,351.*1,820.*2,401/);
assert.match(node('level-chart').innerHTML,/573 \/ 986.*58\.11%/);
assert.match(node('level-calibration').textContent,/0\.000437/);
assert.match(node('distribution').textContent,/11\.29/);
assert.match(node('sensitivity').textContent,/185.*361/);
const change=(id,value)=>{node(id).value=String(value);node(id).onchange()};
assert.equal(node("agreement").hidden,false);
assert.match(node("agree-rows").innerHTML,/3,171 \/ 5,572.*3,149 \/ 5,539.*2,822 \/ 4,925.*57\.30%/);
assert.match(node("agree-comparison").textContent,/349 .*298 .*0\.39 .*−0\.12 至 \+0\.91/);
assert.match(node("agree-plans").textContent,/268 .*37 .*231 .*43 /);
assert.equal(node("clusters").hidden,false);
assert.match(node("cluster-body").innerHTML,/1,248 \/ 2,190.*56\.99%.*560/);
assert.match(node("cluster-bands").innerHTML,/573 \/ 986.*324.*249/);
change("cluster-start","later");
assert.match(node("cluster-body").innerHTML,/1,222 \/ 2,190.*55\.80%.*493/);
assert.match(node("cluster-desc").textContent,/25 分钟/);
change("cluster-side","short");
assert.match(node("cluster-desc").textContent,/仅偏空/);
change("cluster-side","both");
change("cluster-start","immediate");
const phase=k=>{node('progress').value=String(k);node('progress').oninput()};
const checkText=(...ids)=>{
  for(const id of ids){
    const e=node(id);
    for(const t of [e.textContent,e.innerHTML]) assert.doesNotMatch(t,/NaN|undefined|Infinity|\[object |@@|@\{/);
  }
};
const checkChart=id=>{
  checkText(id);
  const view=node(id).viewBox.split(' ').map(Number), svg=node(id).innerHTML;
  assert.equal(view[2],node(id).clientWidth);
  for(const m of svg.matchAll(/<circle cx="([^"]+)" cy="([^"]+)"/g)){
    assert.ok(+m[1]>=0&&+m[1]<=view[2]&&+m[2]>=0&&+m[2]<=view[3],m[0]);
  }
};
const list=JSON.parse(node('evidence').textContent);
const w=list.opportunities.windows;
assert.equal(node("watch-counts").hidden,false);
assert.match(node("watch-total").textContent,/353 .*192 .*215 .*60\.91%.*11/);
assert.match(node("watch-agreement").textContent,/2,225.*2,225/);
assert.match(node("watch-histogram").innerHTML,/215<.*80<.*38<.*19<.*1</);
assert.equal((node("watch-day").innerHTML.match(/<option /g)||[]).length,364);
assert.match(node("watch-day").innerHTML,/2025-12-17.*2026-01-15 · 不完整.*2026-12-15/);
const counts=Object.fromEntries(Object.keys(w.bins).map(k=>[k,[0,0,0,0,0]]));
for (const [i,r] of w.rows.entries()) {
  change("watch-day",i);
  if(!r.complete) {
    assert.match(node("watch-day-note").textContent,/228 \/ 240 格/);
    continue;
  }
  assert.deepEqual(node("watch-day-note").textContent.match(/\d+/g).map(Number),
    ["selected","admitted","filled","won"].map(k=>r[k]));
  for(const k of Object.keys(counts)) counts[k][Math.min(4,r[k])]++;
}
assert.deepEqual(counts,w.bins);
change("watch-day",0);
let n=0;
for(const [tag,c] of Object.entries(list.history)){
  change('period',tag);
  assert.equal(node("watch-counts").hidden,tag!=='okx-year');
  for(const button of node('horizons').buttons){
    button.onclick();
    const h=button.dataset.h, results=c.calls[h], t=results.groups.select;
    assert.equal(node("agreement").hidden,!["okx-year","okx-recent"].includes(tag)||h!=="30");
    if(!node("agreement").hidden){
      for(const sample of ["first","all"])for(const start of ["later","now"]){
        change("agree-sample",sample);change("agree-start",start);
        for(const part of ["selected","agree","triple"]){
          const row=c.agreement[sample][part][start];
          assert.ok(node("agree-rows").innerHTML.includes(row.hits.toLocaleString("en-US")+" / "+row.n.toLocaleString("en-US")));
        }
        assert.equal(node("agree-comparison").textContent.includes("95%"),start==="now"&&tag==="okx-year");
        checkText("agree-rows","agree-comparison","agree-plans");
      }
    }
    assert.equal(node('amplitude').hidden,tag!=='okx-year'||h!=='30');
    assert.equal(node('clusters').hidden,!['okx-year','bn-hold90'].includes(tag)||h!=='30');
    if(!node('clusters').hidden) {
      for(const s of ["long","short","both"]) for(const start of ["later","immediate"]) {
        change("cluster-side",s); change("cluster-start",start);
        const first=list.clusters[tag].groups.first[s][start];
        assert.ok(node('cluster-body').innerHTML.includes(first.hits.toLocaleString("en-US")+" / "+first.n.toLocaleString("en-US")));
        checkText("cluster-body","cluster-desc","cluster-note","cluster-bands");
      }
    }
    assert.ok(title().includes((100*t.hits/t.n).toFixed(2)+'%'));
    const levels=node('level-chart').innerHTML;
    assert.equal((levels.match(/class="level-row/g)||[]).length,6);
    assert.equal((levels.match(/level-row highlight/g)||[]).length,2);
    for (const k of ['split','0','1','2','3','4']){
      const row=results.bands.counts[k];
      assert.ok(levels.includes(row.hits.toLocaleString('en-US')+" / "+row.n.toLocaleString('en-US')));
    }
    checkText('level-chart','level-calibration','headline','side-breakdown','apples','ranks','nonoverlap','cost-note');
    for(const width of [274,324,460,545,720]){
      node('monthly').clientWidth=width;
      for(const [i,m] of results.months.entries()){
        change('month',i);
        checkChart('monthly');
        assert.ok(node('month-detail').textContent.includes(m[1]+'/'+m[2]));
      }
    }
  }
  for(const button of node('costs').buttons){
    button.onclick();
    const cost=Number(button.dataset.cost);
    const expected=c.entry[cost===0?'gross':cost===7?'net':'stress'];
    assert.ok(node('entry-metrics').innerHTML.includes(Math.abs(expected).toFixed(2)+' bp'));
    checkText('entry-metrics','cancellations','comparison','stages');
    for(const side of [-1,0,1]) {
      change('side',side);
      for(const state of ['cancel','loss','win','all']) {
        change('which',state);
        const group=c.cases.filter(p=>(!side||side===p.side)&&(state==='all'||
          (state==='cancel'?!p.exit:p.exit&&(state==='win')===(p.side*(p.exit-p.open)*10000>cost*(p.open+p.exit)))));
        assert.equal(context.values().cases.length,group.length);
        assert.equal(node('example').hidden,group.length===0);
        if(side===0&&cost===7&&state==='win') assert.equal(group.length,c.entry.wins);
      }
    }
  }
  change('side',0);
  node('costs').buttons[1].onclick();
  for(const [i,p] of c.cases.entries()){
    n++;
    change('choice',i);
    for(const k of [0,1,5,6,7,12]){
      phase(k);
      checkText('detail','position','case-title','offset');
      const content=node('detail').innerHTML;
      assert.equal(content.includes('模拟退出'),Boolean(p.exit!=null&&k*5>=p.mins));
      if(!k) {
        assert.match(content,/等待下一根/);
        assert.doesNotMatch(content,/触线取消|bp|跳空|开盘已失效|观察中/);
      }
      assert.equal(content.includes('打平价'),k>0&&p.status==='filled');
      if(k===12&&p.status==='filled') assert.ok(content.includes(Math.abs(p.net).toFixed(2)+' bp'));
      if(k===12&&p.status!=='filled') assert.match(content,/不参与收益计算/);
      for(const width of [260,350,650]){
        node('tape').clientWidth=width; context.window.resize();
        checkChart('tape');
        assert.equal((node('tape').innerHTML.match(/<title>/g)||[]).length,3+k);
      }
    }
  }
  if(c.cases.length>1) {
    node('prev').onclick();
    assert.equal(context.values().at,c.cases.length-2);
    node('next-case').onclick();
    assert.equal(context.values().at,c.cases.length-1);
    node('reset').onclick();
    assert.equal(node('progress').value,'0');
    node('reset').onclick();
    assert.equal(node('progress').value,'12');
  }
}
assert.equal(n,358);
console.log('PASS',n,'historical case views, 3 cost scenarios, 5 cohorts, outcomes, chart coordinates and replay cutoffs');
