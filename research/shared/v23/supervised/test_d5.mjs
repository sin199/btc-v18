// Public historical observations only. Does not write to any browser ledger.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {gunzipSync} from "node:zlib";
import {loadDirection,direction} from "./live/direction.mjs";
import {loadD5,predictD5,inputs} from "./live/d5.mjs";

const read = path => readFileSync(new URL(path,import.meta.url));
function csv(path) {
  const [first,...lines] = gunzipSync(read(path)).toString().trim().split(/\r?\n/);
  const keys=first.split(",");
  return lines.map(row=>{
    const values=row.split(",");
    assert.equal(values.length,keys.length);
    return Object.fromEntries(keys.map((k,i)=>[k, k==="strong" ? values[i]==="True" : Number(values[i])]));
  });
}

for (const venue of ["okx","bn"]) {
  const other=venue==="okx"?"bn":"okx";
  const raw=read("../d5/weights/"+venue+".json");
  const d5=await loadD5(venue, async (url,opts)=>{
    assert.ok(url.pathname.endsWith("/d5-"+venue+".json"));
    assert.equal(opts.credentials,"omit");
    return new Response(raw);
  });
  await assert.rejects(loadD5(other,async()=>new Response(raw)),/校验/);
  await assert.rejects(loadD5(venue,async()=>new Response(Buffer.concat([raw,Buffer.from(" ")]))),/校验/);
  await assert.rejects(loadD5(venue,async()=>new Response("",{status:503})),/不可用/);
  const d1=await loadDirection(venue,async()=>new Response(read("../forward/weights/"+venue+".json")));
  const bars=csv("../joint-target/inputs/"+venue+".csv.gz");
  const expected=csv("../d5/results/"+venue+"/recent.csv.gz");
  assert.equal(bars.length,12*288);
  assert.equal(expected.length,3*3156);
  const first=bars.slice(0,289), bar=first.at(-1).t;
  const trial=(b=first,at=bar,m=d5)=>predictD5(venue,b,at,m);
  assert.throws(()=>trial(first.slice(1)),/289/);
  assert.throws(()=>trial(first,bar-1),/未收盘/);
  assert.throws(()=>trial(first,bar+300000),/过期/);
  assert.throws(()=>trial(first,bar,{...d5,venue:other}),/不符/);
  assert.throws(()=>trial(first,bar,{...d5,features:d5.features.toReversed()}),/不符/);
  assert.throws(()=>trial(first,bar,{...d5,cuts:[.1,0,NaN]}),/不符/);
  for (const corrupt of [{t:bar-300000},{venue:other},{close:0},{high:NaN},{volume:-1}]) {
    assert.throws(()=>trial(first.with(-1,{...first.at(-1),...corrupt})),/异常/);
  }
  const reflected=first.map(b=>({...b,low:1/b.high,high:1/b.low,open:1/b.open,close:1/b.close}));
  const x=inputs(venue,first), y=inputs(venue,reflected);
  assert.ok(x.every((v,i)=>Math.abs(v+y[i])<1.1e-6));
  assert.deepEqual(trial().directions,trial(reflected).directions.map(v=>-v));
  let checked=0, maxError=0;
  for (let i=288;i<bars.length-12;i++) {
    const sample=bars.slice(i-288,i+1), time=bars[i].t;
    const baseline=direction(venue,sample,time,d1), candidate=trial(sample,time);
    for (let j=0;j<3;j++) {
      const row=expected[checked++];
      assert.equal(row.t,time);
      assert.equal(row.h,baseline.horizons[j]);
      assert.equal(row.d1,baseline.directions[j]);
      assert.equal(row.d5,candidate.directions[j]);
      assert.equal(row.start,bars[i].close);
      assert.equal(row.end,bars[i+row.h/5].close);
      assert.equal(row.actual,Math.sign(row.end-row.start));
      assert.equal(row.strong,candidate.strong[j]);
      assert.ok(Math.abs(row.cut-d5.cuts[j])<1e-13);
      maxError=Math.max(maxError,Math.abs(row.score-candidate.scores[j]));
    }
  }
  assert.equal(checked,expected.length);
  assert.ok(maxError<1e-7);
  console.log(venue,checked,"decisions matched, max D5 numerical error",maxError);
}
