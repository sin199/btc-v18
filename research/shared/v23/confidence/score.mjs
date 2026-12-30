// Offline calculation over one captured OKX sample or a sequence of samples.
// No market access. Use the exact same decision functions as the V23 panel.
import {readFileSync} from "node:fs";
import {createInterface} from "node:readline";
import {direction} from "../supervised/live/direction.mjs";
import {predictLocal} from "../supervised/live/local.mjs";
import {predictD6} from "../supervised/live/d6.mjs";
import {guardLocal,contextFor} from "../supervised/live/guard.mjs";
import {latest} from "../supervised/live/model.mjs";
import {opportunity} from "../supervised/live/opportunity.mjs";
import {candidate} from "../supervised/live/confidence.mjs";

const read=path=>JSON.parse(readFileSync(new URL(path,import.meta.url)));
const d1=read("../forward/weights/okx.json"), l1=read("../d6/local_weights/okx.json");
const d6=read("../d6/weights/okx.json"), c1=read("./weights/okx.json");
const pathModel=read("./q1weights/okx.json");
const early=read("../supervised/frozen/okx.json"), venue="okx";

function score({bars:rows,clock,q}) {
  const bars=rows.map(([t,open,high,low,close,volume])=>({t,open,high,low,close,volume,venue}));
  const first=direction(venue,bars,clock,d1);
  first.context=contextFor(bars);
  first.d6=predictD6(venue,bars,clock,d6);
  first.local=predictLocal(venue,bars,clock,l1);
  const guard=guardLocal(first,{...q,venue});
  const c=candidate(venue,bars,clock,c1,guard);
  const q1=opportunity(venue,bars,clock,pathModel,guard);
  let original;
  try { original=latest(venue,bars,clock,early); }
  catch(e) {
    // An undecidable old cooldown must not manufacture a negative baseline.
    if(!e.message.includes("跨日冷却状态不确定")) throw e;
    original={version:early.version,side:null,plan:null,reason:"unknown_cooldown"};
  }
  return {d1:first.directions,context:first.context,guard,c1:c,q1,original};
}

const input=createInterface({input:process.stdin,crlfDelay:Infinity});
for await (const line of input) {
  if(line) process.stdout.write(JSON.stringify(score(JSON.parse(line)))+"\n");
}
