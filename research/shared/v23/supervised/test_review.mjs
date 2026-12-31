import assert from 'node:assert/strict';
import {createLedger, emptyGuard, grace, horizons, step} from './live/ledger.mjs';
import {review} from './live/review.mjs';

const bar = 1798528200000;
const storage = new Map();
const ledger = createLedger({
  get length() { return storage.size; },
  key:i => [...storage.keys()][i], getItem:k => storage.get(k) ?? null,
  setItem:(k,v) => storage.set(k,v),
});
function issue(i, {venue='okx', version='V23-G2', shown=[1,-1,0], directions=[-1,1,1],
    hourSide=-1, start=5900, seen=6000}={}) {
  const t = bar + i*step;
  const guard = {version, shown, limitBp:15, reasons:shown.map(x=>x ? 'agree' : 'split'),
    d6:{version:'V23-D6',venue,t,scores:[.3,-.1,.4],cuts:[.1,.1,.1]}};
  if (version === 'V23-G2') guard.local = {version:'V23-L1',venue,t,scores:shown.map(x=>x*.2)};
  const prediction = {venue,t,version:'V23-D1',hourSide,horizons,directions,
    agreement:[true,false,true],...(version && {guard})};
  const quote = {venue,t:t+start,price:50000,trade_id:200,receivedAt:t+start};
  return ledger.issue(prediction,quote,t+seen);
}
function settle(group, deltas) {
  for (const [i,c] of group.calls.entries()) {
    if (deltas[i] == null) continue;
    ledger.settle(group,c,{venue:group.venue,t:c.due+1,previous_t:c.due-1,trade_id:500,
      previous_trade_id:499,price:50000+deltas[i],receivedAt:c.due+100},c.due+150);
  }
}
const empty = {...emptyGuard(),total:0, sameD1:0, upCalls:0, downCalls:0};
const at = now => review(ledger,'okx',now);
const late = bar + 100*step;

// Older guards and other venues must neither enter the counts nor anchor the sample.
settle(issue(-2,{version:null}),[1,1,1]);
settle(issue(-1,{version:'V23-G1',directions:[1,-1,1]}),[1,1,1]);
settle(issue(0,{venue:'bn'}),[1,1,1]);
assert.deepEqual(at(late),{recent:[],horizons:horizons.map(minutes=>({minutes,all:empty,separate:empty}))});

const first = issue(0,{shown:[0,-1,1]});
const deadline = first.calls[0].due + grace;
assert.equal(at(deadline).recent[0].calls[0].state,'pending');
assert.equal(at(deadline+1).recent[0].calls[0].state,'missing');
assert.deepEqual(at(deadline+1).horizons[0].all,{...empty,total:1,skipped:1});
const last45 = first.calls[1].due + grace;
assert.equal(at(last45).horizons[1].all.pending,1);
assert.equal(at(last45+1).horizons[1].all.missing,1);
assert.equal(at(last45+1).horizons[2].all.pending,1);

// An individual stop followed by a group outage must count only once per shown call.
const stop = ledger.withdrawCall(first,first.calls[1],bar+8000,'逆向触线',
  {venue:'okx',t:bar+7100,receivedAt:bar+7200,price:50100,trade_id:201});
const outage = ledger.withdraw(first,bar+9000,'行情失联');
settle(first,[1,-1,0]);
const {recent:[row],horizons:initial} = at(late);
assert.deepEqual(row.issue,first);
assert.deepEqual(row.withdrawal,outage);
assert.deepEqual(row.calls[1],{minutes:45,shown:-1,d1:1,d6:-1,local:-1,due:first.calls[1].due,
  withdrawal:stop,end:ledger.answer(first, first.calls[1]),state:'verified'});
assert.equal(row.calls[1].end.correct,false); // Stored D1 result disagrees with displayed G2.
assert.equal(row.calls[0].withdrawal,null);
assert.equal(row.calls[0].local,0);
assert.deepEqual(initial[0].all,{...empty,total:1,skipped:1,actualUp:1,sample:1,fullFade:1,d6:1,localN:1,blockedWrong:1});
assert.deepEqual(initial[1].all,{...empty,total:1,issued:1,verified:1,correct:1,down:1,
  downCalls:1,actualDown:1,caughtDown:1,withdrawn:1,sample:1,trend:1,local:1,d6:1,localN:1,changedRight:1});
assert.deepEqual(initial[2].all,{...empty,total:1,issued:1,verified:1,upCalls:1,withdrawn:1,sample:1,localN:1});
for (const r of initial) assert.deepEqual(r.all,r.separate);

// The first skipped 30m call anchors selection. A trade 1 ms early is excluded
// even when the actual display time is after the threshold. The next missing call
// also anchors selection. Exact equality on the following boundary is admissible.
settle(issue(6,{start:20999,seen:21020}),[1,1,1]);
issue(7);
settle(issue(12,{start:21000,seen:21100}),[1,1,1]);
settle(issue(13,{start:21000,seen:21100,hourSide:1,directions:[1,-1,1]}),[1,-1,1]);
const before = [...storage];
const {horizons:[m30,m45,m60]} = at(late);
assert.deepEqual(m30.separate,{...empty,total:3,issued:2,skipped:1,correct:1,verified:1,
  missing:1,upCalls:2,actualUp:2,caughtUp:1,d1:1,sameD1:1,up:1,sample:2,d6:2,local:1,localN:2,fullFade:1,trend:1,blockedWrong:1});
assert.deepEqual(m30.all,{...empty,total:5,issued:4,skipped:1,correct:3,verified:3,
  missing:1,upCalls:4,actualUp:4,caughtUp:3,d1:1,sameD1:1,fade:2,up:3,sample:4,d6:4,local:3,localN:4,fullFade:3,trend:1,changedRight:2,blockedWrong:1});
assert.equal(m45.separate.total,2);
assert.equal(m45.separate.correct,1);
assert.equal(m60.separate.total,2);
assert.equal(m60.separate.skipped,1);
assert.deepEqual([...storage],before);

// Restrict only recent history, never the aggregate. Insert out of chronological order.
for (let i=40;i>18;i--) issue(i);
const full = at(late);
assert.equal(full.recent.length,20);
assert.deepEqual(full.recent.map(r=>r.issue.bar),Array.from({length:20},(_,i)=>bar+(40-i)*step));
for (const {all,separate} of full.horizons) {
  assert.equal(all.total,27);
  for (const r of [all,separate]) {
    assert.equal(r.total,r.issued+r.skipped);
    assert.equal(r.issued,r.upCalls+r.downCalls);
    assert.equal(r.issued,r.verified+r.pending+r.missing);
    assert.equal(r.correct,r.caughtUp+r.caughtDown);
  }
}
assert.equal(review(ledger,'bn',late).horizons[0].all.total,1);
console.log('PASS G2 review, same-call controls, neutral and withdrawn rows, exact sparse clock, latest 20');
