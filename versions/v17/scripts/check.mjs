import worker from '../worker/index.js';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import vm from 'node:vm';
const request=p=>worker.fetch(new Request('https://app.test'+p));
const src=await (await request('/v14')).text();
const muse=await (await request('/BTC-V14-Muse.txt')).text();
assert.equal(muse,readFileSync('src/muse.txt','utf8'));
assert.equal((await request('/okx/unknown')).status,404);
const js=src.split('<script>')[1].split('</script>')[0];
new vm.Script(js);
const lib=vm.runInNewContext(js.slice(0,js.indexOf('function price()'))+';({snapshot,inspect,infer})',{setTimeout,clearTimeout,fetch,AbortController});
const ref=createRequire(import.meta.url)('../src/muse.txt');
ref.verify();
const feed=async name=>{
 const res=await request('/okx/'+name);
 assert.equal(res.status,200,name);
 return (await res.json()).data
};
for(const f of [feed,undefined]){
 const s=await lib.snapshot(f);
 const view=lib.inspect(s),prediction=ref.infer(s.xs,s.hs);
 assert.equal(view.last.call,prediction.call);
 assert.equal(view.last.why,prediction.why);
 for(let i=188;i<260;i++){
   const a=ref.infer(s.xs.slice(0,i+1),s.hs.filter(x=>x.t+3600000<=s.xs[i].t+300000));
   const y=view.rows.find(x=>x.t===a.t);
   assert.equal(y?.s??0,a.call);
 }
 console.log(f?'Worker':'Direct','PASS',s.cut,'checked 72 closes',view.rows.length,'triggers');
}
const ids=Object.fromEntries([...src.matchAll(/ id="([a-zA-Z]+)"/g)].map(x=>[x[1],{dataset:{},replaceChildren(){}}]));
const render=vm.runInNewContext(js.slice(0,js.indexOf("$('refresh').onclick"))+'; (z=>{data={...z,info:inspect(z)};show();return data.info})',{document:{getElementById:k=>ids[k],querySelectorAll:()=>[]},setTimeout,clearTimeout,fetch,AbortController});
const z=await lib.snapshot(feed);
const ui=render(z);
assert.ok(ids.direction.textContent);
assert.equal(ids.metricVol.textContent,z.xs.at(-1).rvol.toFixed(2)+'×');
assert.ok(ids.details.innerHTML.includes('主动量差比'));
assert.equal(ui.last.call,ref.infer(z.xs,z.hs).call);
const day=Math.floor(z.cut/86400000)-2;
const ar=await feed('d'+day);assert.equal(ar.length,288);
console.log('Render function and historical-volume endpoint passed');
