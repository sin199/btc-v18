// A live deadline must never wait for older history requests. In a 15 s
// window each venue can have at most one due call per horizon.
export function createAnswerQueue(grace) {
  const running = new Map();
  let waiting = new Map(), dirty = true;

  function add(target,issue,ledger) {
    for (const call of issue.calls) {
      if (ledger?.answer(issue,call)) continue;
      const key = issue.id+"/"+call.minutes;
      const old = waiting.get(key);
      target.set(key,old && old.call.due === call.due ? old :
        {key,issue,call,at:call.due+1000,attempts:0});
    }
  }

  function invalidate(issue) {
    if (issue) add(waiting,issue);
    else dirty = true;
  }

  function take(ledger,now) {
    if (dirty) {
      const pending = new Map();
      for (const venue of ["okx","bn"]) {
        for (const issue of ledger.issues(venue)) add(pending,issue,ledger);
      }
      waiting = pending;
      dirty = false;
    }
    const slots = {live:6,history:2};
    for (const lane of running.values()) slots[lane]--;
    const due = {live:[],history:[]};
    let next = Infinity;
    for (const job of waiting.values()) {
      if (running.has(job.key)) continue;
      if (job.at > now) {
        next = Math.min(next,job.at);
        continue;
      }
      const lane = now <= job.call.due+grace ? "live" : "history";
      if (slots[lane]) due[lane].push(job);
    }
    const jobs = [];
    for (const lane of ["live","history"]) {
      // Prefer fresh evidence and give untried historical calls a turn before retries.
      due[lane].sort((a,b)=>a.attempts-b.attempts || b.call.due-a.call.due);
      for (const job of due[lane].slice(0,slots[lane])) {
        running.set(job.key,lane);
        jobs.push(job);
      }
    }
    return {jobs,next};
  }

  function finish(job,now,done,paused) {
    running.delete(job.key);
    // Another tab may already have completed it or removed the original.
    if (waiting.get(job.key) !== job) return;
    if (done) waiting.delete(job.key);
    else if (!paused) {
      if (now <= job.call.due+grace) job.at = now+3000;
      else job.at = now+Math.min(7200000,60000*2**Math.min(job.attempts++,7));
    }
  }
  return {invalidate,take,finish};
}
