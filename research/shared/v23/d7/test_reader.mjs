// Test the inline script in the exact generated page with a synthetic DOM.
// No fetch, browser storage, models or order APIs are provided.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const html=readFileSync(process.argv[2],'utf8');
const ids=[...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
assert.equal(ids.length,new Set(ids).size);
assert.doesNotMatch(html,/<script[^>]+src=|<iframe|<img |@import /i);
const raw=html.match(/<script type="application\/json" id="dataset">([^<]+)<\/script>/)[1];
const data=JSON.parse(raw);
const app=html.match(/<script>([\s\S]*?)<\/script>/)[1];
assert.doesNotMatch(app,/\bfetch\b|\bWebSocket\b|\bXMLHttpRequest\b|\blocalStorage\b|\bsessionStorage\b|indexedDB/);
assert.equal(data.slots.length,265);
assert.equal(data.slots.filter(r=>r.issued).length,data.report.summary.issues);
function node() {
  return {value:'',textContent:'',innerHTML:'',disabled:false,children:[],
    replaceChildren(...items){this.children=items;},click(){savedName=this.download;},remove(){}};
}
const nodes=new Map(ids.map(id=>[id,node()]));
const $=id=>nodes.get(id);
$('dataset').textContent=raw;
$('h').value='30';
$('model').value='g2';
$('clock').value='display';
$('scope').value='all';
$('filter').value='all';
let saved,savedName;
const fakeURL={createObjectURL:b=>{saved=b;return 'blob:mock';},revokeObjectURL(){}};
const context=vm.createContext({document:{getElementById:$,createElement:node,body:{append(){}}},
  Blob,URL:fakeURL,setTimeout:fn=>fn(),Intl});
vm.runInContext(app,context);
assert.equal($('slot').children.length,265);
assert.equal($('slot').value,'0');
assert.match($('proof').innerHTML,/序号 1</);
assert.ok($('prev').disabled);
$('next').onclick();
assert.match($('proof').innerHTML,/序号 2</);
$('prev').onclick();
assert.equal($('slot').value,'0');
$('slot').value='264';
$('slot').onchange();
assert.match($('proof').innerHTML,/序号 265</);
assert.ok($('next').disabled);
const first=data.slots[0];
if(first.issued) {
  $('slot').value='0';
  $('slot').onchange();
  assert.ok($('proof').innerHTML.includes(first.hash));
  assert.ok($('proof').innerHTML.includes('#'+first.quote[0]));
  const end=first.points['30'];
  if(Array.isArray(end)) {
    assert.ok($('proof').innerHTML.includes('前笔 #'+end[4]));
    assert.ok($('proof').innerHTML.includes('编号 #'+end[0]));
  }
}
let tests=0, downloads=0;
for(const h of ['30','45','60']) for(const clock of ['display','first','delay2','delay5'])
for(const method of ['g2','g3','d1','d7']) for(const sample of ['all','separate']) {
  const stats=data.report.comparisons[h][clock][sample][method];
  const allowed=sample==='all'?265:stats.available+stats.absent;
  for(const [key,val] of [['h',h],['model',method],['clock',clock],['scope',sample]]) $(key).value=val;
  for(const [filter,total] of Object.entries({
      all:allowed,correct:stats.correct,wrong:stats.checked-stats.correct,watch:stats.watch,
      missing:stats.missing,absent:stats.absent+(sample==='all'?265-data.report.summary.issues:0)
  })) {
    $('filter').value=filter;
    $('filter').onchange();
    assert.equal($('slot').children.length,total,[h,clock,method,sample,filter].join('/'));
    assert.equal($('export').disabled,!total);
    if(total) {
      assert.ok($('slot').value>=0&&Number($('slot').value)<total);
      if(filter==='all') {
        $('export').onclick();
        assert.equal(savedName,'V23-OKX-'+method+'-'+h+'m-'+clock+'-'+sample+'-all.csv');
        const content=await saved.text();
        assert.match(content,/原件SHA256/);
        const lines=content.trim().split('\r\n');
        assert.equal(lines.length,total+1);
        assert.ok(lines.every(s=>s.split(',').length===24));
        const tally=s=>lines.slice(1).filter(row=>row.split(',')[6]==='"'+s+'"').length;
        assert.equal(tally('正确'),stats.correct);
        assert.equal(tally('错误')+tally('持平计错'),stats.checked-stats.correct);
        downloads++;
      }
    } else {
      assert.match($('proof').innerHTML,/没有对应记录/);
    }
    for(const id of ['selected','baselines','common','pattern','remaining','regime','sides','proof']) {
      assert.doesNotMatch($(id).innerHTML,/NaN|undefined|Infinity|\bnull\b/);
    }
    tests++;
  }
}
console.log(JSON.stringify({final:data.report.summary.final,slots:265,tests,downloads,
  signed:data.report.summary.issues,asOf:data.report.summary.asOf}));
