import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import {direction} from "../supervised/live/direction.mjs";
import {predictLocal} from "../supervised/live/local.mjs";
import {predictD6} from "../supervised/live/d6.mjs";
import {guardLocal,contextFor} from "../supervised/live/guard.mjs";
import {strength, candidate, classify} from "../supervised/live/confidence.mjs";

const read=path=>JSON.parse(readFileSync(new URL(path,import.meta.url)));
const {venue:v,bars:data,rows}=JSON.parse(readFileSync(0));
const bars=data.map(([t,open,high,low,close,volume])=>({venue:v,t,open,high,low,close,volume}));
const model=read("./weights/"+v+".json"), d1=read("../forward/weights/"+v+".json");
const local=read("../d6/local_weights/"+v+".json"), d6=read("../d6/weights/"+v+".json");
const label={strength:0,alignment:0,range:0,spacing:1,quota:2,guard:3,admitted:4};
let checked=0, plans=0, deviation=0;
for (const row of rows) {
  const t=row.t, tape=bars.slice(Math.max(0,row.idx-599),row.idx+1), now=t+2000;
  assert.equal(t,tape.at(-1).t);
  const pred=direction(v,tape,now,d1);
  pred.context=contextFor(tape);
  pred.d6=predictD6(v,tape,now,d6);
  pred.local=predictLocal(v,tape,now,local);
  const g=guardLocal(pred,{venue:v,t:now-500,price:row.ref});
  const s=strength(v,tape,now,model);
  const groups=classify(s,g);
  const old=row[model.method+"_"+model.gate];
  for (let j=0;j<3;j++) {
    const h=model.horizons[j];
    assert.equal(pred.directions[j],row["d1_"+h]);
    assert.equal(g.shown[j],row["g2_"+h],v+" G2 "+t+" "+h);
    const value=row[model.method+"_"+h], rank=row[model.method+"_bin"+h];
    const err=Math.abs(value-s.scores[j]);
    deviation=Math.max(deviation,err);
    // Some rolling sums differ at the last rounded feature decimal across runtimes.
    assert.ok(err<1e-7,"score difference "+err+" "+t);
    assert.equal(s.levels[j],rank);
    assert.equal(groups[j]==="select",g.shown[j]*value>0&&rank>=3);
  }
  if(old<0) continue;
  const c=candidate(v,tape,now,model,g);
  assert.deepEqual(c.scores,s.scores);
  assert.equal(label[c.reason],old,"admission "+v+" "+t);
  assert.equal(c.side,old===4?g.shown[0]:0);
  if(c.plan) {
    assert.ok(Math.abs(c.plan.stop-row[c.side>0?"stop_up":"stop_down"])<1e-7);
    assert.equal(c.plan.entry_open_ms,t+300000);
    assert.equal(c.plan.deadline_ms,t+3600000);
    plans++;
  }
  checked++;
}
console.log(v,"direction decisions",rows.length*3,"comparable entry slots",checked,
            "plans",plans,"max score distance",deviation);
