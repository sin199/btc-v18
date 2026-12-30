import {readFileSync} from "node:fs";
import assert from "node:assert/strict";
import {pairScores,opportunity} from "../supervised/live/opportunity.mjs";

const {venue:v,bars:data,rows}=JSON.parse(readFileSync(0));
const bars=data.map(([t,open,high,low,close,volume])=>({t,open,high,low,close,volume,venue:v}));
const model=JSON.parse(readFileSync(new URL("./q1weights/"+v+".json",import.meta.url)));
let total=0,plans=0,err=0;
for(const r of rows){
  const tape=bars.slice(Math.max(0,r.idx-598),r.idx+1);
  const guard={version:"V23-G2",d6:{venue:v,t:r.t},shown:[r.shown,0,0]};
  const p=r.stage>=0?opportunity(v,tape,r.t+1000,model,guard):null;
  const scores=p?.scores??pairScores(model,tape.slice(-289));
  err=Math.max(err,Math.abs(scores[0]-r.long_score),Math.abs(scores[1]-r.short_score));
  assert.ok(err<1e-10,v+" Q1 score at "+r.t+" error "+err);
  if(p){
    assert.equal(p.side,r.side);
    assert.equal(p.reason,["below","spacing","quota","guard","admitted"][r.stage]);
    assert.equal(p.used,r.used);
    total++;
    if(p.plan) plans++;
    if(total%500===0) console.log(v,"checked",total);
  }
}
console.log("Q1 replay",v,"scores",rows.length*2,"comparable",total,"plans",plans,"max error",err);
