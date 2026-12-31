import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {decide,features,joinMarket,score,weightsSha256} from './d7.mjs';
const data=readFileSync(new URL('./d7-okx.json',import.meta.url));
assert.equal(createHash('sha256').update(data).digest('hex'),weightsSha256);
const m=JSON.parse(data), t=m.trainedThrough+300000;
const bars=Array.from({length:289},(_,i)=>({t:t-(288-i)*300000,open:50000,high:50000,low:50000,
  close:50000,volume:10}));
const candles=bars.map(b=>[b.t-300000,b.open,b.high,b.low,b.close,100,b.volume,b.close*b.volume,'1']).reverse();
const index=candles.slice(0,97).map(r=>r.slice(0,5).concat('1'));
const rows=joinMarket(bars,candles,index,index.slice().reverse());
assert.equal(rows.length,97);
assert.deepEqual(features(rows),Array(58).fill(0));
const dry=score(m,rows,t+1200);
assert.deepEqual(dry.scores,[[0,0],[0,0],[0,0]]);
for(const change of [r=>r[0][5]='0',r=>r[0][0]+=1,r=>r[0]=r[1],r=>r.pop(),r=>r[0][4]='NaN']) {
  const a=structuredClone(index);
  change(a);
  assert.throws(()=>joinMarket(bars,candles,index,a),/D7/);
}
for(const change of [r=>r.pop(),r=>r[0].t++,r=>r[2].venue='bn',r=>r[2].turnover=1,
                      r=>r[2].volume=-1,r=>r[10].index_px=NaN,r=>r[10].mark_px=0]) {
  const r=structuredClone(rows);
  change(r);
  assert.throws(()=>score(m,r,t+1000),/D7/);
}
assert.throws(()=>score(m,rows,t-1));
assert.throws(()=>score(m,rows,t+300000));
assert.throws(()=>score({...m,venue:'bn'},rows,t));
const ctx={t,last:0,quarter:0,hour:0,limitBp:15,close:50000};
const q={venue:'okx',t,price:50000};
const head={...dry,cuts:[1,1,1],scores:[[1,1],[-1,-2],[-.4,.6]]};
let g=decide(head,ctx,q);
assert.deepEqual(g.shown,[1,-1,0]);
assert.deepEqual(g.reasons,['agree','agree','clocks']);
assert.deepEqual(g.raw,[1,-1,1]);
assert.deepEqual(decide({...head,scores:[[1,.9],[-.99,-1],[0,0]]},ctx,q).reasons,['weak','weak','clocks']);
assert.deepEqual(decide(head,ctx,{...q,price:49925}).reasons,['quote','agree','clocks']);
assert.deepEqual(decide(head,ctx,{...q,price:50075}).reasons,['agree','quote','clocks']);
assert.deepEqual(decide(head,{...ctx,last:-15},q).shown,[0,-1,0]);
assert.deepEqual(decide(head,{...ctx,quarter:20,hour:20},q).shown,[1,0,0]);
assert.deepEqual(decide(head,{...ctx,quarter:-20,hour:20},q).shown,[1,-1,0]);
assert.throws(()=>decide(head,ctx,{...q,venue:'bn'}));
assert.throws(()=>decide(head,ctx,{...q,t:t-1}));
assert.throws(()=>decide({...head,scores:[[1,2],[1,2],[1,NaN]]},ctx,q));
console.log('PASS D7 source alignment, boundaries, two clocks, ties, thresholds, sign and adverse guards');
