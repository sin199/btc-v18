// Independent recomputation in the panel's JavaScript engine. No connections or localStorage.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync, readdirSync, existsSync} from "node:fs";
import {join} from "node:path";
import {direction,loadDirection} from "../supervised/live/direction.mjs";
import {loadD5,predictD5} from "../supervised/live/d5.mjs";
import {directionGroup,verifyEnd,grace} from "../supervised/live/ledger.mjs";

const folder=process.argv[2];
if (!folder) throw Error("Provide the read-only stream directory.");
const sha=x=>createHash("sha256").update(x).digest("hex");
const lock=sha(readFileSync(new URL("./PROSPECT.sha256",import.meta.url)));
const weights=part=>async()=>new Response(readFileSync(new URL(part,import.meta.url)));
const baseline=await loadDirection("okx",weights("../forward/weights/okx.json"));
const current=await loadD5("okx",weights("./weights/okx.json"));
const first=Date.parse("2026-12-29T11:30:00Z"), end=Date.parse("2026-12-30T07:25:00Z");
const totals=[30,45,60].map(h=>({h,issued:0,verified:0,d1:0,d5:0,fixed:0,broken:0,
  flat:0,up:0,down:0,trend:0,fade:0,marked:0,markedHits:0,separate:0,separateHits:0,separateD1:0}));
const next=[first,first,first], seen=new Set(), answers=new Set();
let error=0, age=0;
const list=dir=>existsSync(join(folder,dir))?readdirSync(join(folder,dir)).filter(s=>s.endsWith(".json")).sort():[];
for (const file of list("issues")) {
  const raw=readFileSync(join(folder,"issues",file)), r=JSON.parse(raw);
  assert.equal(file,`okx-${r.bar}.json`);
  assert.equal(r.lock,lock);
  assert.equal(r.venue,"okx");
  assert.equal(r.symbol,"BTC-USDT-SWAP");
  assert.ok(!seen.has(r.bar) && r.bar>=first && r.bar<=end && (r.bar-first)%300000===0);
  seen.add(r.bar);
  assert.deepEqual(r.columns,["t","open","high","low","close","volume"]);
  assert.equal(r.bars.length,289);
  assert.equal(r.bars.at(-1)[0],r.bar);
  assert.equal(r.price,r.quote.price);
  const b=r.bars.map(row=>Object.fromEntries(r.columns.map((k,i)=>[k,row[i]])));
  const one=direction("okx",b,r.issued,baseline);
  const five=predictD5("okx",b,r.issued,current);
  assert.deepEqual(one.directions,r.d1.directions);
  assert.deepEqual(five.directions,r.d5.directions);
  assert.deepEqual(one.agreement,r.d1.agreement);
  assert.deepEqual(five.strong,r.d5.strong);
  for (const [calc,saved] of [[one,r.d1],[five,r.d5]]) {
    const a=calc.scores.flat(), z=saved.scores.flat();
    assert.equal(a.length,z.length);
    for (let i=0;i<a.length;i++) {
      error=Math.max(error,Math.abs(a[i]-z[i]));
      assert.ok(Math.abs(a[i]-z[i])<1e-7);
    }
  }
  const trend=Math.sign(b.at(-1).close-b.at(-13).close);
  const group=directionGroup({...one,d5:five,hourSide:trend},
    {...r.quote,venue:"okx",receivedAt:r.quote.received},r.issued);
  age=Math.max(age,r.issued-r.quote.t);
  for (const [j,call] of group.calls.entries()) {
    const s=totals[j], h=s.h;
    s.issued++;
    assert.equal(h,call.minutes);
    assert.equal(call.shown.model,"D5");
    assert.equal(call.shown.direction,five.directions[j]);
    assert.equal(call.shown.highlight,h!==60 && five.strong[j] && five.directions[j]===one.directions[j]);
    const separate=r.quote.t>=next[j];
    if (separate) next[j]=call.due+grace;
    const name=`okx-${r.bar}-${h}.json`;
    const path=join(folder,"answers",name);
    if (!existsSync(path)) continue;
    const item=JSON.parse(readFileSync(path)), trade=item.trade;
    assert.equal(sha(raw),item.sha256);
    assert.equal(call.due,item.due);
    assert.equal(h,item.horizon);
    assert.ok(trade.cross_received<=Date.parse("2026-12-30T08:32:00Z"));
    const out=verifyEnd(group,call,{...trade,venue:"okx",receivedAt:trade.received},trade.cross_received);
    assert.equal(out.shownCorrect,out.d5Correct);
    s.verified++;
    s.d1+=+out.correct;
    s.d5+=+out.d5Correct;
    s.fixed+=+(out.d5Correct && !out.correct);
    s.broken+=+(out.correct && !out.d5Correct);
    s.flat+=+(out.actual===0);
    s.up+=+(out.actual>0);
    s.down+=+(out.actual<0);
    s.trend+=+(trend*out.actual>0);
    s.fade+=+(trend*out.actual<0);
    if (separate) {
      s.separate++;
      s.separateD1+=+out.correct;
      s.separateHits+=+out.d5Correct;
    }
    if (call.shown.highlight) {
      s.marked++;
      s.markedHits+=+out.d5Correct;
    }
    answers.add(name);
  }
}
assert.ok(seen.size>0);
assert.deepEqual(list("answers"),Array.from(answers).sort());
console.log(JSON.stringify({issues:seen.size,answers:answers.size,maxError:error,maxAge:age,totals}));
