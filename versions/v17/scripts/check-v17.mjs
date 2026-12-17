import {strict as assert} from 'node:assert';
import {readFileSync,writeFileSync,mkdtempSync,rmSync} from 'node:fs';
import {createRequire} from 'node:module';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import vm from 'node:vm';
import site from '../dist/server/index.js';
const fetchPage=path=>site.fetch(new Request('https://private.test'+path));
const text=async path=>{const res=await fetchPage(path);assert.equal(res.status,200);return res.text()};
const html=await text('/v17'),download=await text('/v17/muse'),file=await text('/BTC-V17-Muse.txt');
assert.equal(await text('/v17/signals'),html);
assert(!html.includes('<!--CONFIRM_'));
assert(!html.includes('www.okx.com')&&!html.includes('OKX · BTC-USDT-SWAP'));
assert.equal(Buffer.from(download.match(/atob\('([^']+)'/)[1],'base64').toString(),file);
assert(download.includes(createHash('sha256').update(file).digest('hex')));
assert(download.includes('静默')&&!download.includes('切换原盘中任务')&&!download.includes('115 MB'));
assert.equal((await primaryHead()).status,200);
function primaryHead(){return site.fetch(new Request('https://private.test/BTC-V17-Study.xlsx',{method:'HEAD'}))}
assert.deepEqual(Buffer.from(await(await fetchPage('/BTC-V17-Study.xlsx')).arrayBuffer()),readFileSync('src/v17-study.xlsx'));
const [body,script]=html.split('<script>');
const source=script.split('</script>')[0];
const ids=Array.from(body.matchAll(/ id="(\w+)"/g),a=>a[1]);
assert.equal(new Set(ids).size,ids.length);
const el=Object.fromEntries(ids.map(k=>[k,{dataset:{},replaceChildren(){this.innerHTML=''}}]));
let clock=0;const memory=new Map();
const context={Date:class extends Date{static now(){return clock}},
 document:{getElementById:id=>el[id],hidden:false,querySelectorAll:()=>[]},
 navigator:{},localStorage:{getItem:k=>memory.get(k),setItem:(k,v)=>memory.set(k,v)},
 window:{location:{pathname:'/v17'},addEventListener(){}},setTimeout(){},clearTimeout(){}};
const ui=vm.runInNewContext(source.slice(0,source.lastIndexOf('initBinance();'))+`
;({V17,observerBook,pullModel,trendUI,inspect,
 present(z){quote=z.q;clockAt=Date.now();data={...z,info:inspect(z)};pullUI.sync()},
 stale(){pullUI.sync()}
})`,context);
ui.trendUI.bind();
assert(!el.confirmCard.hidden&&!el.confirmBody.hidden&&el.trendCard.hidden&&el.signal.hidden);
el.tabIntra.onclick();assert(el.confirmBody.hidden&&!el.signal.hidden);
el.tabTrend.onclick();assert(!el.trendCard.hidden&&el.confirmCard.hidden);
el.tabConfirm.onclick();assert(!el.confirmCard.hidden);
const temp=mkdtempSync(join(tmpdir(),'v17-test-'));
const path=join(temp,'observer.cjs'),req=createRequire(import.meta.url);
writeFileSync(path,file);
const paper=req(path);
try{
 await paper.operate17('--test');
 console.log('PASS V17 routes, tabs, report, OKX transfer file, checksum and self-test');
 if(process.argv[2])await verifyReplay(process.argv[2]);
}finally{rmSync(temp,{recursive:true,force:true})}

async function verifyReplay(dir){
 const {load}=req(join(dir,'features.cjs')),F=300000;
 for(const k of ['bn','okx']){
  const {xs,hs}=load(k),[fields,...csv]=readFileSync(join(dir,k+'-replay.csv'),'utf8').trim().split('\n');
  const keys=fields.split(','),expected=csv.map(x=>Object.fromEntries(x.split(',').map((v,i)=>[keys[i],v]))).filter(r=>r.part==='recent');
  function snap(j){
   const cut=xs[j].t+F,n=Math.floor((j+1)/12);
   return {xs:xs.slice(j-259,j+1),hs:hs.slice(n-180,n),cut,q:{at:cut+14000,price:xs[j].c},at:cut+15000}
  }
  let hit=0,kept=0,conflicts=0;const tested=new Set();
  for(const expectedRow of expected){
   const r=expectedRow,i=Number(r.i),s=Number(r.s);
   const z=snap(i+1);
   const current=k==='bn'?ui.V17.scan(z.xs,z.hs,ui.inspect(z).rows,ui.pullModel,k):paper.calculate(z);
   const pick=current[0];
   assert.equal(pick.t,+r.t);assert.equal(pick.s,s);assert.equal(pick.reference,+r.reference);
   assert.equal(pick.limit,+r.limit);assert.equal(pick.due,+r.due);
   assert(Math.abs(pick.dir-Number(r.dir))<1e-8);
   assert(Math.abs(pick.danger-Number(r.danger))<1e-8);
   assert.equal(pick.pass,r.valid==='True'&&+r.dir>0);
   assert.equal(pick.active,pick.pass);
   assert.equal(pick.finish,undefined);
   if(pick.pass){kept++;hit+=Number(r.ok==='True');conflicts+=Number(pick.risk)}
   if(k==='bn'){
    const tag=pick.invalid?'invalid':!pick.pass?'reject':s>0?'long':'short';
    if(!tested.has(tag)){
     tested.add(tag);
     const before=snap(i);clock=before.at;ui.present(before);
     assert.equal(el.confirmBadge.textContent,'等待复核');
     clock=z.at;ui.present(z);
     assert.equal(el.confirmDir.textContent,pick.pass?s===1?'多':'空':'观望',el.confirmWhy.textContent);
     assert.equal(el.confirmBadge.textContent,pick.phase);
     assert(el.confirmPlan.innerHTML.includes('复核收盘'));
     clock+=14000;ui.stale();assert.equal(el.confirmDir.textContent,'暂停');assert(!el.confirmPlan.innerHTML);
     const after=snap(i+6);clock=after.at;ui.present(after);assert.equal(el.confirmDir.textContent,'观望')
    }
    if(tested.size===4&&!tested.has('checked')){
     tested.add('checked');
     const bad=z.xs.slice();bad[259]={...bad[259],ofi:null};
     assert.throws(()=>ui.V17.scan(bad,z.hs,ui.inspect(z).rows,ui.pullModel,k),/主动量/);
     const b=ui.observerBook;
     if(!pick.invalid){
      const book=b.update([],current,z,z.at);assert.equal(book.length,1);
      assert.equal(b.update(book,current,z,z.at).length,1);
      assert.throws(()=>b.update([],current,z,z.at+14000));
      assert.equal(b.update([],current,{...z,q:{at:z.cut+92000,price:z.q.price}},z.cut+93000).length,0)
     }
    }
   }else if(!tested.size&&pick.pass){
    tested.add('saved');
    const first=await paper.operate17('--run',async()=>z);
    assert.equal(first.summary.waiting,1);assert(first.saved);
    const duplicate=await paper.operate17('--run',async()=>z);
    assert(!duplicate.saved);assert.equal(duplicate.summary.waiting,1);
    const check=await paper.operate17('--run',async()=>snap(i+6));
    assert.equal(check.summary.selected.n,1);assert.equal(check.summary.selected.correct,Number(r.ok==='True'));
    await assert.rejects(paper.operate17('--run',async()=>z),/倒退/)
   }
  }
  assert.equal(kept,k==='bn'?831:669);assert.equal(hit,k==='bn'?450:379);assert(conflicts>0);
  if(k==='bn'){assert(tested.size===5);assert(memory.size>0)}
  console.log('PASS',k,expected.length,'triggers:',kept,'passed,',hit,'correct,',conflicts,'with independent risk flag')
 }
}
