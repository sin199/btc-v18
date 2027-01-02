// Re-evaluate the closed evidence before exposing optional explanatory features.
const assert = require('node:assert/strict');
(async()=>{
  const m=await weights('okx');
  await weights('bn');
  const extra={};
  for (const r of REPLAY) {
    const {row,bars,rows,now}=replay(r.i);
    assert.equal(rows.length,r.i+1);
    assert.equal(bars.at(-1).t,r.t);
    assert(rows.every(x=>x.calls?.every(c=>!c.end || c.end<=now) ?? x.missing));
    if (r.missing) {assert(!row.calls);continue;}
    assert(row.calls.every(c=>c.truth===undefined && c.end_price===undefined));
    if(row.plan) assert.equal(row.plan.status,'pending_open');
    const {prediction}=inference('okx',bars,r.issued,m);
    const g=Guard.guardLocal(prediction,{venue:'okx',price:r.price,t:r.quoted});
    const early=Model.latest('okx',bars.slice(-1152),r.issued,m.early);
    const c=C1.candidate('okx',bars,r.issued,m.c1,g);
    assert.equal(g.limitBp,r.limit);
    assert.equal(c.reason,r.tag);
    assert.equal(early.side,r.plan?.side||0);
    if (r.plan) {
      assert.equal(Model.checkOpen(early,'okx',ARCHIVE.find(b=>b.t===r.plan.open_at),
        r.plan.opening,r.plan.open_at),r.plan.status);
      for (const k of ['stop','lower','upper','reference'])
        assert(Math.abs(early.plan[k]-r.plan[k])<1e-6);
    }
    const batch=DB.batches.find(b=>b.batch===r.batch);
    assert(batch.push+999<r.calls[0].due);
    assert.equal(batch.push+999<r.t+STEP,r.before);
    for(const [j,call] of r.calls.entries()) {
      assert.equal(call.h,H[j]);
      assert.equal(call.due,r.issued+H[j]*60000);
      assert(call.end>=call.due && call.end<=call.due+15000);
      assert.equal(Math.sign(call.end_price-r.price),call.truth);
      assert.equal(call.g2,g.shown[j]);
      assert.equal(call.d1,prediction.directions[j]);
      assert.equal(call.level,c.levels[j]);
      assert.equal(call.c1,Math.sign(c.scores[j]));
      assert.equal(call.group,c.groups[j]);
      assert.equal(call.reason,g.reasons[j]);
    }
    extra[r.t]={scores:early.scores,reason:early.reason,
      d6:g.d6.scores.map(Math.sign),local:g.local.scores.map(Math.sign)};
  }
  assert.equal(Object.keys(extra).length,224);
  assert.deepEqual(H.map((h,j)=>{
    const s=statistics(REPLAY,j);
    return [s.n,s.hits,s.d1,s.positive,s.selected,s.correct];
  }),[[136,76,79,48,1,0],[123,64,73,53,1,0],[129,71,83,53,1,0]]);
  assert.equal(DB.trials.filter(x=>x.status==='filled').length,231);
  assert.equal(DB.trials.filter(x=>x.status==='filled' && +x.net>0).length,43);
  process.stdout.write(JSON.stringify(extra));
})().catch(err=>{console.error(err);process.exitCode=1});
