import assert from 'node:assert/strict';
import {createLedger, directionGroup, grace, horizons, step, summarize} from './live/ledger.mjs';

const bar = 1798528200000;
const memory = () => {
  const map = new Map();
  return {get length(){return map.size;}, key:i=>[...map.keys()][i],
    getItem:k=>map.get(k) ?? null, setItem:(k,v)=>map.set(k,String(v))};
};
const zero = {issued:0,skipped:0,verified:0,correct:0,pending:0,missing:0,withdrawn:0,
  up:0,down:0,trend:0,fade:0,sample:0,d1:0,d6:0,fullFade:0,actualUp:0,caughtUp:0,actualDown:0,caughtDown:0,
  local:0,localN:0,blockedWrong:0,blockedRight:0,changedRight:0,changedWrong:0};

function prediction(i,{venue='okx',directions=[1,-1,1],hourSide=-1,
  shown=[1,-1,0],scores=[0.03,-0.35,-0.1]}={}) {
  const t = bar + i*step;
  return {venue,t,version:'V23-D1',horizons,directions,hourSide,agreement:[true,true,false],
    guard:{version:'V23-G1',limitBp:15,shown,reasons:shown.map(x=>x ? '同向' : '观望'),
      d6:{version:'V23-D6',venue,t,scores,cuts:[0.1,0.2,0.1]}}};
}
const quote = p => ({venue:p.venue,t:p.t+5900,receivedAt:p.t+5950,trade_id:125,price:50000});
const issue = (db,p) => db.issue(p,quote(p),p.t+6000);
const tradeAt = (issue,at,price) => ({venue:issue.venue,t:at-10,receivedAt:at-5,price,trade_id:130});
function settle(db,group,deltas) {
  for (const [i,call] of group.calls.entries()) {
    const t = call.due;
    db.settle(group,call,{venue:group.venue,t:t+4,previous_t:t-1,price:50000+deltas[i],
      trade_id:2000+i*100,previous_trade_id:1999+i*100,receivedAt:t+1000},t+2000);
  }
}

// Original D1 keys, calls and outcomes survive an upgrade in place.
const storage = memory(), db = createLedger(storage);
const legacy = prediction(0);
delete legacy.guard;
const old = issue(db,legacy);
assert.ok(!('guard' in old) && old.calls.every(c=>!('shown' in c)));
db.withdraw(old,old.firstVisibleAt+20000,'行情中断');
settle(db,old,[1,-1,1]);
const before = storage.getItem('v23-forward-v1/issue/'+old.id);
assert.deepEqual(issue(db,prediction(0)),old);
assert.equal(storage.getItem('v23-forward-v1/issue/'+old.id),before);
assert.deepEqual(summarize(db,'okx',bar+20*step)[0].guard,zero);

const p = prediction(1);
const one = issue(db,p);
assert.deepEqual(one.calls.map(c=>c.direction),[1,-1,1]);
assert.deepEqual(one.calls.map(c=>c.shown),[1,-1,0]);
p.guard.shown[0] = 0;
p.guard.d6.scores[0] = 0;
p.guard.reasons[0] = '修改';
assert.deepEqual(one.guard,prediction(1).guard);
assert.deepEqual(createLedger(storage).find('okx',one.bar),one);
const two = issue(db,prediction(2,{directions:[-1,1,-1],hourSide:1,
  shown:[-1,0,0],scores:[-0.2,-0.3,0]}));
const three = issue(db,prediction(3,{hourSide:1,shown:[0,0,0],scores:[-0.3,0,0.01]}));
const four = issue(db,prediction(4,{directions:[-1,1,-1],shown:[-1,1,-1],scores:[-0.2,0.2,-0.3]}));

// A long stop must not withdraw the short or the abstention.
const at = one.firstVisibleAt+2000, fall = tradeAt(one,at,49925);
const [long,short,skip] = one.calls;
const cancel = (call,trade=fall,when=at) => db.withdrawCall(one,call,when,'逆向触线',trade);
for (const invalid of [null, {...fall,venue:'bn'}, {...fall,price:49925.01},
  {...fall,trade_id:125}, {...fall,t:one.firstVisibleAt-1}, {...fall,receivedAt:at+1}]) {
  assert.throws(()=>cancel(long,invalid),/触线/);
}
assert.throws(()=>cancel(skip),/触线/);
assert.throws(()=>cancel(short),/触线/);
assert.throws(()=>cancel(two.calls[0]),/触线/);
assert.throws(()=>cancel(long,fall,at+6000),/触线/);
assert.throws(()=>cancel(long,tradeAt(one,one.bar+step,49950),one.bar+step),/触线/);
assert.equal(db.callWithdrawal(one,long),null);
const stopped = cancel(long);
assert.deepEqual(cancel(long,{...fall,price:49900}),stopped);
assert.deepEqual(createLedger(storage).callWithdrawal(one,long).trade,fall);
assert.equal(db.callWithdrawal(one,short),null);
assert.equal(db.withdrawal(one),null);
assert.deepEqual(summarize(db,'okx',bar+5*step).map(row=>row.guard.withdrawn),[1,0,0]);
assert.deepEqual(summarize(db,'okx',bar+5*step).map(row=>row.withdrawn),[2,1,1]);
assert.throws(()=>db.withdraw(one,at,'异常',{...fall,venue:'bn'}),/成交/);
const outage = db.withdraw(one,at+6000,'行情过期',fall);
assert.deepEqual(outage.trade,fall);
assert.deepEqual(db.withdraw(one,at+7000,'重复'),outage);
assert.deepEqual(summarize(db,'okx',bar+5*step).map(row=>row.guard.withdrawn),[1,1,0]);
assert.deepEqual(summarize(db,'okx',bar+5*step).map(row=>row.withdrawn),[2,2,2]);

settle(db,one,[1,-1,1]);
settle(db,two,[-1,-1,0]);
settle(db,three,[-1,1,1]);
settle(db,four,[1,1,0]);
const rows = summarize(createLedger(storage),'okx',bar+20*step);
assert.deepEqual(rows.map(r=>r.correct),[3,3,3]);
assert.deepEqual(rows.map(r=>r.verified),[5,5,5]);
assert.deepEqual(rows[0].guard,{...zero,issued:3,skipped:1,blockedWrong:1,verified:3,correct:2,withdrawn:1,
  up:2,down:1,fade:3,sample:4,d1:2,d6:3,fullFade:4,actualUp:2,caughtUp:1,actualDown:2,caughtDown:1});
assert.deepEqual(rows[1].guard,{...zero,issued:2,skipped:2,blockedWrong:2,verified:2,correct:2,withdrawn:1,
  up:1,down:1,trend:1,fade:1,sample:4,d1:2,d6:3,fullFade:2,actualUp:2,caughtUp:1,actualDown:2,caughtDown:1});
assert.deepEqual(rows[2].guard,{...zero,issued:1,skipped:3,blockedWrong:1,blockedRight:2,verified:1,
  sample:4,d1:2,d6:1,fullFade:1,actualUp:2});

// A flat settlement is never a correct sign, even for a zero D6 score.
assert.equal(db.answer(two,two.calls[2]).actual,0);
const bn = issue(db,prediction(1,{venue:'bn'}));
const deadline = bn.calls[0].due + grace;
const bnSummary = now => summarize(db,'bn',now).map(row=>row.guard);
db.withdrawCall(bn,bn.calls[1],at,'空头触线',tradeAt(bn,at,50075));
assert.deepEqual(bnSummary(deadline)[0],{...zero,issued:1,pending:1});
assert.deepEqual(bnSummary(deadline+1),[{...zero,issued:1,missing:1},
  {...zero,issued:1,pending:1,withdrawn:1},{...zero,skipped:1}]);
assert.deepEqual(bnSummary(bn.calls[2].due+grace+1)[2],{...zero,skipped:1});
assert.deepEqual(summarize(db,'okx',bar+20*step),rows);

// Reject damaged or cross-market snapshots both on admission and on reload.
for (const damage of [
  g=>{g.version='V23-G2';},g=>{g.d6.version='V23-D1';},g=>{g.d6.t+=step;},g=>{g.d6.venue='bn';},
  g=>{g.d6.scores[1]=NaN;},g=>{g.d6.cuts[0]=0;},g=>{g.d6.cuts.length=2;},
  g=>{g.limitBp=14.9;},g=>{g.limitBp=45.1;},
  g=>{g.shown[0]=-1;g.d6.scores[0]=-1;},g=>{g.d6.scores[0]=0;},g=>{g.shown[2]=1;},
  g=>{g.shown[1]='-1';},g=>{delete g.shown[1];},g=>{g.reasons[1]='';},g=>{g.reasons.push('多余');},
]) {
  const invalid = prediction(1);
  damage(invalid.guard);
  assert.throws(()=>directionGroup(invalid,quote(invalid),invalid.t+6000),/筛选/);
}
let invalidCount = 0;
const damaged = createLedger(storage,()=>{ invalidCount++; });
const withdrawalKey = 'v23-forward-v1/withdraw/'+one.id;
storage.setItem(withdrawalKey,JSON.stringify(stopped));
assert.equal(damaged.withdrawal(one),null);
storage.setItem(withdrawalKey,JSON.stringify(outage));
storage.setItem(withdrawalKey+'/30',JSON.stringify({...stopped,trade:{...fall,price:50001}}));
assert.equal(damaged.callWithdrawal(one,long),null);
storage.setItem(withdrawalKey+'/30',JSON.stringify(stopped));
const endKey = 'v23-forward-v1/end/'+one.id+'/30';
const validEnd = storage.getItem(endKey);
storage.setItem(endKey,JSON.stringify({...JSON.parse(validEnd),issue:two.id}));
assert.equal(damaged.answer(one,long),null);
storage.setItem(endKey,validEnd);
const key = 'v23-forward-v1/issue/'+one.id;
for (const damage of [
  v=>{v.guard=null;},v=>{delete v.guard;},v=>{v.guard.d6.t++;},v=>{v.guard.d6.scores[0]=-1;},
  v=>{delete v.calls[1].shown;},v=>{v.calls[2].shown=1;},v=>{v.calls[1].due++;},
]) {
  const copy = structuredClone(one);
  damage(copy);
  storage.setItem(key,JSON.stringify(copy));
  assert.equal(damaged.find('okx',one.bar),null);
  assert.equal(damaged.issues('okx').length,4);
  assert.equal(summarize(damaged,'okx',bar+20*step)[0].guard.sample,3);
  assert.throws(()=>issue(damaged,prediction(1)),/损坏/);
  assert.equal(storage.getItem(key),JSON.stringify(copy));
}
assert.ok(invalidCount>0);
console.log('PASS G1 immutable display, per-call stops, mixed D1 history, guarded and full comparisons, corruption');

function g2(i,shown=[-1,1,-1],scores=[-0.3,0.4,-0.2]) {
  const p = prediction(i,{shown,scores:[-0.01,0.2,-0.3]});
  p.guard.version = 'V23-G2';
  p.guard.local = {version:'V23-L1',venue:p.venue,t:p.t,scores};
  return p;
}
const nextStorage = memory(), next = createLedger(nextStorage);
const voted = g2(1);
const changed = issue(next,voted);
voted.guard.local.scores[0] = 0;
assert.deepEqual(changed.guard,g2(1).guard);
assert.deepEqual(createLedger(nextStorage).find('okx',changed.bar),changed);
assert.deepEqual(changed.calls.map(c=>c.direction),[1,-1,1]);
assert.deepEqual(changed.calls.map(c=>c.shown),[-1,1,-1]);
assert.deepEqual(issue(next,prediction(1)),changed);
// A reversal uses the displayed side for the stop, while D1 is still scored as issued.
assert.throws(()=>next.withdrawCall(changed,changed.calls[0],at,'逆向触线',fall),/触线/);
next.withdrawCall(changed,changed.calls[0],at,'逆向触线',tradeAt(changed,at,50075));
settle(next,changed,[-1,-1,0]);
const reversed = summarize(createLedger(nextStorage),'okx',bar+20*step);
assert.deepEqual(reversed.map(r=>r.correct),[0,1,0]);
assert.deepEqual(reversed.map(r=>r.baseline.model),[0,1,0]);
assert.deepEqual(reversed.map(r=>r.guard.d1),[0,1,0]);
assert.deepEqual(reversed.map(r=>r.guard.correct),[1,0,0]);
assert.deepEqual(reversed.map(r=>r.guard.changedRight),[1,0,0]);
assert.deepEqual(reversed.map(r=>r.guard.changedWrong),[0,1,0]);
assert.deepEqual(reversed.map(r=>r.guard.caughtDown),[1,0,0]);
assert.deepEqual(reversed.map(r=>r.guard.withdrawn),[1,0,0]);
const blocked = issue(next,g2(2,[0,0,0],[0.2,0.3,0]));
settle(next,blocked,[1,1,0]);
const full = summarize(createLedger(nextStorage),'okx',bar+20*step);
assert.deepEqual(full.map(r=>r.guard.blockedRight),[1,0,0]);
assert.deepEqual(full.map(r=>r.guard.blockedWrong),[0,1,1]);
assert.deepEqual(full.map(r=>r.guard.local),[2,1,0]);
assert.deepEqual(full.map(r=>r.guard.localN),[2,2,2]);
assert.deepEqual(full.map(r=>r.guard.d1),[1,1,0]);
assert.deepEqual(full.map(r=>r.guard.correct),[1,0,0]);
assert.deepEqual(full.map(r=>r.guard.verified),[1,1,1]);

// L1 plus D1 is sufficient without D6 agreement. Pending, legacy and G1 rows
// contribute no observations to the L1 denominator.
const kept = issue(next,g2(19,[1,-1,1],[0.1,-0.1,0.1]));
assert.deepEqual(kept.calls.map(c=>c.shown),[1,-1,1]);
settle(next,issue(next,legacy),[1,-1,1]);
settle(next,issue(next,prediction(3)),[1,-1,1]);
const mixed = summarize(next,'okx',bar+20*step);
assert.deepEqual(mixed.map(r=>r.verified),[4,4,4]);
assert.deepEqual(mixed.map(r=>r.guard.sample),[3,3,3]);
assert.deepEqual(mixed.map(r=>r.guard.localN),[2,2,2]);
assert.deepEqual(mixed.map(r=>r.guard.local),[2,1,0]);
assert.deepEqual(mixed.map(r=>r.guard.pending),[1,1,1]);

for (const damage of [
  g=>{delete g.local;},g=>{g.local.version='V23-L2';},g=>{g.local.t+=step;},g=>{g.local.venue='bn';},
  g=>{g.local.scores[0]=0;},g=>{g.local.scores[0]=Infinity;},g=>{g.local.scores.length=2;},
  g=>{g.local.scores[1]=-1;},g=>{g.d6.scores[0]=1;},g=>{g.version='V23-G1';},
]) {
  const invalid = g2(1);
  damage(invalid.guard);
  assert.throws(()=>directionGroup(invalid,quote(invalid),invalid.t+6000),/筛选/);
  nextStorage.setItem('v23-forward-v1/issue/'+changed.id,JSON.stringify({...changed,guard:invalid.guard}));
  assert.equal(next.find('okx',changed.bar),null);
}
console.log('PASS G2 stored L1 votes, changed signs, abstentions, ties, isolated denominators and corrupt snapshots');
