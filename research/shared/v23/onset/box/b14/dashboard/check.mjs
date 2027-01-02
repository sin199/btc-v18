// Offline unit tests of the embedded report with a minimal set of DOM interfaces.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
const html=fs.readFileSync(new URL('./research.html',import.meta.url),'utf8');
const js=html.split('<script>')[1].split('</script>')[0];
assert(!/fetch\(|localStorage|sessionStorage|WebSocket/.test(js));
const nodes={};
for(const m of html.matchAll(/ id="([^"]+)"/g)){
 assert(!nodes[m[1]]);
 nodes[m[1]]={setAttribute(k,v){this[k]=v},children:[],clientWidth:290};
}
const context=vm.createContext({document:{getElementById:k=>nodes[k]},window:{addEventListener(){}},location:{search:'?venue=bn'},URLSearchParams});
vm.runInContext(js,context);
function click(id,v){nodes[id].onclick({target:{dataset:{v}}})}
assert.match(nodes.summary.innerHTML,/156\/271/);
let count=0;
for(const venue of ['bn','okx']){
 click('venue',venue);
 for(const period of ['recent','90d']){
  click('period',period);
  for(const delay of ['2','5']){
   click('delay',delay);
   const total=Number(nodes.openChanges.textContent.match(/\d+/)[0]);
   assert.equal(nodes.changes.innerHTML.split('<div>').length-1,total);
   count+=total;
   assert(!nodes.summary.innerHTML.includes('NaN'));
   assert(!nodes.summary.innerHTML.includes('undefined'));
  }
 }
 for(const i of ['0','1','2','3']){
  click('example',i);
  assert(!/NaN|undefined|Infinity/.test(nodes.chart.innerHTML));
  assert(nodes.chart.innerHTML.includes('判断'));
  if(i==='0')assert(nodes.judgement.textContent.includes('漏报'));
  if(i==='1')assert(nodes.judgement.textContent.includes('先止损'));
  if(i==='3')assert(nodes.why.textContent.includes('提前 20 分钟'));
  nodes.peek.onclick();
  assert(!nodes.chart.innerHTML.includes('退出')&&!nodes.figures.innerHTML.includes('目标价'));
  nodes.peek.onclick();
 }
}
assert.equal(count,140);
assert.match(nodes.summary.innerHTML,/137\/265/);
for(const dir of process.argv.slice(2)){
 const idx=fs.readFileSync(dir+'/dist/index.html','utf8');
 assert.equal(idx.split('id="research-b14"').length,2);
 assert.equal(fs.readFileSync(dir+'/dist/research.html','utf8'),html);
 const portal=idx.split('<!-- research start -->')[1].split('<!-- research end -->')[0];
 const link={addEventListener(){}};
 let fired;
 let bn=false;
 vm.runInNewContext(portal.split('<script>')[1].split('</script>')[0],{
  document:{getElementById:()=>link,querySelector:()=>bn,querySelectorAll:()=>[]},
  MutationObserver:class{constructor(handle){fired=handle}}
 });
 assert.equal(link.href,'./research.html?venue=okx');
 bn=true;fired();
 assert.equal(link.href,'./research.html?venue=bn');
}
console.log('8 comparisons, 140 changes across both delays, 8 case views, both venue links verified');
