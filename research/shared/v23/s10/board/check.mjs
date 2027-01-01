// Offline integration checks. Supply a temporary directory made by build.py.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import assert from 'node:assert/strict';
const root=pathToFileURL(resolve(process.argv[2])+"/");
const mod=name=>import(new URL(name+".mjs",root));
const {examples,evidence}=await mod("evidence");
const {analyse}=await mod("view");
const {loadDirection}=await mod("direction");
const {loadD6}=await mod("d6");
const {loadLocal}=await mod("local");
const local=async url=>new Response(readFileSync(url));
for(const v of ["bn","okx"]){
  const models=await Promise.all([loadDirection,loadD6,loadLocal].map(f=>f(v,local)));
  assert.equal(evidence[v+"/30"][0],v==="bn"?16185:16362);
  if(v==="okx") for(const sample of examples){
    const t=sample.bars.at(-1).t;
    const {move,calls}=analyse(v,sample.bars,t,models);
    console.log(sample.issued,move.label,move.hour,move.quarter,calls.map(a=>a.w));
    assert.deepEqual(calls.map(a=>a.g2),sample.sides);
    assert.deepEqual(calls.map(a=>a.w),[0,0,0]);
    assert.deepEqual(calls.map(a=>a.h),[30,45,60]);
    assert.throws(()=>analyse(v,sample.bars,t+300000,models));
    assert.throws(()=>analyse(v,sample.bars.slice(1),t,models));
  }
}
assert.equal(examples.length,2);
assert.equal(examples.flatMap(x=>x.terms.map(([,p])=>p<x.origin)).filter(Boolean).length,5);
const html=readFileSync(new URL("index.html",root),"utf8");
class Element {
  children=[];
  textContent="";
  replaceChildren(){this.children=[]}
  append(x){this.children.push(x)}
  setAttribute(k,v){this[k]=v}
}
const elements=Object.fromEntries(Array.from(html.matchAll(/\bid="([\w-]+)"/g),a=>[a[1],new Element()]));
globalThis.document={getElementById:id=>elements[id],createElement:()=>new Element(),addEventListener(){}};
globalThis.window={addEventListener(){}};
let current=Date.now(), bad=false;
const candleTime=Math.floor(current/300000)*300000;
Date.now=()=>candleTime+12000+Math.round(performance.now())%1000;
globalThis.fetch=async url=>{
  if(url instanceof URL && url.protocol==="file:")return local(url);
  if(bad)throw new TypeError("network");
  if(url.includes("public/time"))return Response.json({code:"0",data:[{ts:String(Date.now())}]});
  assert.ok(url.includes("BTC-USDT-SWAP"));
  const data=examples[0].bars.map((b,i)=>[candleTime+(i-289)*300000,b.open,b.high,b.low,b.close,1,b.volume,b.volume*b.close,"1"].map(String)).reverse();
  return Response.json({code:"0",data});
};
await mod("app");
const done=async()=>{
  for(let i=0;elements.refresh.disabled&&i<80;i++) await new Promise(r=>setTimeout(r,10));
  assert.equal(elements.refresh.disabled,false);
};
await done();
assert.match(elements.status.textContent,/已核验/);
assert.equal(elements.rows.children.length,3);
bad=true;
elements.bn.onclick();await done();
assert.equal(elements.rows.children.length,0);
assert.equal(elements.price.textContent,"—");
assert.match(elements.status.textContent,/重试/);
elements.replay.onclick();await done();
assert.match(elements.correct.textContent,/0 \/ 3/);
assert.equal(elements.history.children.length,3);
assert.equal(elements.settled.children.length,3);
elements.second.onclick();await done();
assert.match(elements.correct.textContent,/1 \/ 3/);
assert.match(elements.origin.textContent,/51,050.1/);
console.log("hash checks, closed bars, 3 horizons, stale rejection, network failure, venue switch, two receipts passed");
