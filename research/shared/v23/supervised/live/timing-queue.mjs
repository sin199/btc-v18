// A single optional query at a time, after the primary foreground work.
// Prefer raw ticks already received. Never invent a boundary across a gap.
import {enrolled,fromPage,offsets,point,pointKey} from './timing.mjs?v=timing1';

const minute=60000;
const maxAge=venue=>venue==='okx' ? 90*minute : 20000;
const rank=offset=>offset===2 || offset===5 ? 0 : [32,35,47,50,62,65].includes(offset) ? 1 : 2;
export function createTimingQueue({store,settlement,clock,active,find}) {
  let venue, jobs=new Map(), inFlight=false, nextQuery=0;
  const holds=new Map(), queued=new Map();
  function bind(selected,issues,now) {
    const work=new Map(), prior=queued.get(selected);
    // Keep the retry budget across market switches, bounded to two venues.
    for(const issue of issues) {
      if(issue.firstVisibleAt+65*minute+maxAge(selected)<now || !enrolled(issue,selected)) continue;
      for(const offset of offsets(issue)) {
        const due=issue.firstVisibleAt+offset*minute;
        if(now>due+maxAge(selected) || store.has(issue,offset)) continue;
        const key=pointKey(issue,offset);
        work.set(key,prior?.get(key)??{issue,offset,key,due,next:due+1800,n:0});
      }
    }
    queued.set(selected,work);
    jobs=work;
    venue=selected;
  }
  function suspend() {
    venue=null;
    jobs=new Map();
  }
  function valid(job) {
    if(!active() || job.issue.venue!==venue || jobs.get(job.key)!==job || store.has(job.issue,job.offset)) return false;
    const original=find(venue,job.issue.bar);
    return enrolled(original,venue) && pointKey(original,job.offset)===job.key;
  }
  function consume(selected,ticks,now) {
    if(venue!==selected || !active() || !Number.isSafeInteger(now) || store.status().state==='opening') return;
    for(const job of jobs.values()) {
      if(job.due>now || now>job.due+20000 || !valid(job)) continue;
      const p=fromPage(job.issue,job.offset,ticks,now);
      if(p && store.add(job.issue,p)) jobs.delete(job.key);
    }
  }
  function take(now) {
    const due=[];
    for(const [key,job] of jobs) {
      if(now<job.next && now<=job.due+maxAge(venue)) continue;
      if(now>job.due+maxAge(venue) || store.has(job.issue,job.offset)) {
        jobs.delete(key);
        continue;
      }
      due.push(job);
    }
    // Live deadlines first, then the two entry prices, paired exits, path points.
    due.sort((a,b)=>Number(now-a.due>15000)-Number(now-b.due>15000) ||
      a.n-b.n || rank(a.offset)-rank(b.offset) || a.due-b.due);
    return due[0];
  }
  async function pulse(selected,allowed) {
    if(!allowed || inFlight || venue!==selected || !active() || store.status().state==='opening') return;
    const now=clock(venue);
    if(!Number.isSafeInteger(now) || now<nextQuery || now<(holds.get(venue)||0)) return;
    const job=take(now);
    if(!job) return;
    if(!valid(job)) { jobs.delete(job.key);return; }
    inFlight=true;
    nextQuery=now+1200;
    try {
      const t=await settlement(selected,job.due);
      const at=clock(selected);
      if(!valid(job) || !t || !Number.isSafeInteger(at)) return;
      const result=point(job.issue,job.offset,t,at,'query');
      if(store.add(job.issue,result)) jobs.delete(job.key);
    } catch (err) {
      if(/HTTP (403|429|451)/.test(err.message)) holds.set(selected,now+120000);
    } finally {
      inFlight=false;
      const end=clock(selected)??now;
      const bounds=[3200,9000,90000,10*minute,30*minute];
      if(queued.get(selected)?.get(job.key)===job) {
        job.next=job.n<bounds.length?end+bounds[job.n++]:Infinity;
      }
      if(selected===venue) nextQuery=Math.max(nextQuery,end+600);
    }
  }
  return {bind,consume,pulse,suspend};
}
