import assert from 'node:assert/strict';
import {createAnswerQueue} from './live/answers.mjs';
import {grace,horizons,step} from './live/ledger.mjs';

const start = 1798528206000;
const due = start + 3600000;
function group(venue,firstVisibleAt) {
  const bar = Math.floor(firstVisibleAt/step)*step;
  return {id:venue+'/'+bar,venue,firstVisibleAt,bar,
    calls:horizons.map(minutes=>({minutes,due:firstVisibleAt+minutes*60000}))};
}
function backlog(groups) {
  const settled = new Set();
  return {groups,settled,scans:0,reads:0,
    issues(venue) {
      this.scans++;
      return groups.filter(g=>g.venue===venue);
    },
    answer(issue,call) {
      this.reads++;
      return settled.has(issue.id+'/'+call.minutes);
    }};
}

// The initial historical requests remain open as three deadlines per venue arrive.
const ledger = backlog([group('okx',start-10*step)]);
for (const venue of ['okx','bn']) {
  for (const minutes of horizons) ledger.groups.push(group(venue,due-minutes*60000));
}
const queue = createAnswerQueue(grace);
const history = queue.take(ledger,due+900);
assert.equal(history.jobs.length,2);
assert.ok(history.jobs.every(job=>job.call.due < due-grace));
assert.equal(history.next,due+1000);
const fresh = queue.take(ledger,due+1000);
assert.equal(fresh.jobs.length,6);
assert.ok(fresh.jobs.every(job=>job.call.due === due));
assert.equal(new Set(fresh.jobs.map(job=>job.key)).size,6);
assert.equal(queue.take(ledger,due+1500).jobs.length,0);
queue.invalidate();
assert.equal(queue.take(ledger,due+2000).jobs.length,0,'rebuilding cannot duplicate active requests');
const [failed,paused,...saved] = fresh.jobs;
queue.finish(failed,due+2000,false,false);
queue.finish(paused,due+2000,false,true);
for (const job of saved) {
  ledger.settled.add(job.key);
  queue.finish(job,due+2000,true,false);
}
assert.deepEqual(queue.take(ledger,due+2001).jobs,[paused]);
queue.finish(paused,due+2001,true,false);
const cooling = queue.take(ledger,due+4999);
assert.equal(cooling.next,due+5000);
assert.equal(cooling.jobs.length,0);
assert.deepEqual(queue.take(ledger,due+5000).jobs,[failed]);
queue.finish(failed,due+5000,true,false);
queue.finish(history.jobs[0],due+5100,true,false);
const next = queue.take(ledger,due+5101);
assert.equal(next.jobs.length,1,'a single historical completion frees a single slot');
assert.ok(!history.jobs.includes(next.jobs[0]));

// Completed history is indexed once, regardless of the number of foreground ticks.
const full = backlog(Array.from({length:2016},(_,i)=>group('okx',start-(i+1)*step)));
for (const g of full.groups) for (const c of g.calls) full.settled.add(g.id+'/'+c.minutes);
const indexed = createAnswerQueue(grace);
for (let i=0;i<20;i++) {
  assert.deepEqual(indexed.take(full,due+i*650),{jobs:[],next:Infinity});
}
assert.equal(full.scans,2);
assert.equal(full.reads,2016*3);
const added = group('bn',due);
full.groups.push(added);
indexed.invalidate(added);
indexed.invalidate(added);
const first = added.calls[0].due+1000;
assert.equal(indexed.take(full,first-1).next,first);
const live = indexed.take(full,first).jobs;
assert.equal(live.length,1);
assert.equal(full.scans,2);
assert.equal(full.reads,2016*3);
full.settled.add(live[0].key);
indexed.invalidate();
assert.equal(indexed.take(full,first+1).jobs.length,0);
indexed.finish(live[0],first+2,false,false);
assert.equal(indexed.take(full,first+4000).next,added.calls[1].due+1000);

// Old calls use delayed retries. An external refresh must not erase the backoff.
const late = backlog([group('bn',start)]);
const recovery = createAnswerQueue(grace);
const now = due + grace + 1;
const prior = recovery.take(late,now).jobs;
for (const job of prior) recovery.finish(job,now,false,false);
const last = recovery.take(late,now+1).jobs;
assert.equal(last.length,1);
recovery.finish(last[0],now+1,false,false);
recovery.invalidate();
assert.deepEqual(recovery.take(late,now+59999),{jobs:[],next:now+60000});
assert.equal(recovery.take(late,now+60000).jobs.length,2);
console.log('PASS independent live deadlines, bounded history, duplicate suppression, retry and cached queue');
