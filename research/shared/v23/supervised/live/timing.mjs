// Additional proof for later entry clocks. This module has no model or issue writer.
import {fresh, grace, horizons, issueWindow, step, verifyEnd} from './ledger.mjs?v=timing1';

export const delays = Object.freeze([0,2,5]);
const minute = 60000;
const baseOffsets = new Set(horizons);
const safe = n => Number.isSafeInteger(n) && n>0;
const valid = (b,msg) => { if(!b) throw Error(msg); };
const keyOf = issue => [issue.id,issue.firstVisibleAt,issue.quote.t,issue.quote.trade_id,issue.quote.price,issue.guard.shown.join(",")].join('/');
export const pointKey = (issue,offset) => keyOf(issue)+'/'+offset;

// Registration is prospective. Older records still settle in the original ledger.
export function enrolled(issue,venue) {
  return ['bn','okx'].includes(venue) && issue?.venue===venue && issue.timingVersion===1 &&
    issue.guard?.version==='V23-G2' && issue.id===venue+'/'+issue.bar &&
    safe(issue.bar) && issue.bar%step===0 && safe(issue.firstVisibleAt) &&
    issue.firstVisibleAt>=issue.bar && issue.firstVisibleAt<issue.bar+issueWindow &&
    fresh(issue.quote,venue,issue.firstVisibleAt,issue.bar) &&
    issue.calls?.length===horizons.length && horizons.every((h,i)=>{
      const c=issue.calls[i];
      return c?.minutes===h && c.due===issue.firstVisibleAt+h*minute && [-1,0,1].includes(c.shown) &&
        c.shown===issue.guard.shown?.[i];
    });
}

export function offsets(issue) {
  const votes=issue.calls.filter(c=>c.shown);
  if(!votes.length) return [];
  const result=new Set([2,5]);
  for(const call of votes) {
    result.add(call.minutes+2);
    result.add(call.minutes+5);
    for(let i=5;i<call.minutes;i+=5) if(!baseOffsets.has(i)) result.add(i);
  }
  return [...result].sort((a,b)=>a-b);
}

export function point(issue,offset,trade,checkedAt,source) {
  valid(enrolled(issue,issue?.venue) && offsets(issue).includes(offset),'采样不属于该首显');
  valid(['recent','query'].includes(source),'采样来源错误');
  const due=issue.firstVisibleAt+offset*minute;
  // Reuse the exact adjacent-ID, actual trade time and venue checks.
  const proof=verifyEnd(issue,{minutes:offset,due},trade,checkedAt);
  valid(trade.previous_t>=issue.quote.t &&
    (trade.previous_trade_id!==issue.quote.trade_id || trade.previous_t===issue.quote.t),'采样与首显成交顺序冲突');
  return {key:pointKey(issue,offset),offset,due,source,checkedAt,trade:proof.trade};
}

export function readPoint(issue,offset,p) {
  if(!p) return null;
  valid(p.key===pointKey(issue,offset) && p.offset===offset &&
    p.due===issue.firstVisibleAt+offset*minute,'采样原件错位');
  return point(issue,offset,p.trade,p.checkedAt,p.source);
}

// A tick observed in an already requested raw page can eliminate a separate
// history request only if the immediately preceding ID proves the boundary.
export function fromPage(issue,offset,ticks,now) {
  const target=issue.firstVisibleAt+offset*minute;
  if(!enrolled(issue,issue.venue) || !safe(now) || target>now || !Array.isArray(ticks) || ticks.length<2) return null;
  if(!ticks.every((q,i)=>fresh(q,issue.venue,now) &&
      (!i || (q.trade_id>ticks[i-1].trade_id && q.t>=ticks[i-1].t)))) return null;
  const index=ticks.findIndex(t=>t.t>=target);
  if(index<1) return null;
  const q=ticks[index], previous=ticks[index-1];
  if(q.trade_id!==previous.trade_id+1 || q.t>target+grace || q.trade_id<=issue.quote.trade_id) return null;
  return point(issue,offset,{...q,previous_trade_id:previous.trade_id,previous_t:previous.t},now,'recent');
}

function evaluate(issue,call,delay,read,now) {
  const entry=delay ? read(delay) : issue.quote;
  const end=read(call.minutes+delay);
  const target=issue.firstVisibleAt+delay*minute, due=call.due+delay*minute;
  const common={delay,target,due};
  if(!entry || !end) {
    const missed=(!entry && now>target+grace) || (!end && now>due+grace);
    return {...common,state:missed?'missing':'pending'};
  }
  if(entry.t>=end.t || entry.trade_id>=end.trade_id || end.receivedAt>now || entry.receivedAt>now)
    return {...common,state:'missing'};
  const actual=Math.sign(end.price-entry.price);
  return {...common,state:'verified',correct:call.shown===actual,actual};
}

function space(issue,call,read,now) {
  const bp=q=>call.shown*(q.price/issue.quote.price-1)*10000;
  const mark=read(15);
  const fixed=mark && mark.receivedAt<=now ? bp(mark) : null;
  let best=0,worst=0,id=issue.quote.trade_id,t=issue.quote.t;
  for(let i=5;i<=call.minutes;i+=5) {
    const q=read(i);
    if(!q || q.receivedAt>now || q.t<=t || q.trade_id<=id) return {fixed,path:null};
    id=q.trade_id;
    t=q.t;
    const move=bp(q);
    best=Math.max(best,move);
    worst=Math.max(worst,-move);
  }
  return {fixed,path:{best,worst}};
}

function blank(minutes) {
  return {minutes,issued:0,matched:0,nextComplete:null,clocks:delays.map(delay=>({
    delay,verified:0,correct:0,missing:0,pending:0,matchedCorrect:0,matchedUp:0,matchedDown:0,
  })),paths:0,bestBp:null,worstBp:null,fixedCount:0,net14Bp:null,net30Bp:null};
}
function add(row,checks,space) {
  row.issued++;
  const matched=checks.every(result=>result.state==='verified');
  if(matched) row.matched++;
  else if(checks.every(c=>c.state!=='missing')) {
    row.nextComplete=Math.min(row.nextComplete??Infinity,checks.at(-1).due);
  }
  for(const [i,check] of checks.entries()) {
    const c=row.clocks[i];
    c[check.state]++;
    if(check.correct) c.correct++;
    if(matched) {
      if(check.correct) c.matchedCorrect++;
      if(check.actual>0) c.matchedUp++;
      if(check.actual<0) c.matchedDown++;
    }
  }
  if(space.path) {
    row.paths++;
    row.bestBp=(row.bestBp??0)+space.path.best;
    row.worstBp=(row.worstBp??0)+space.path.worst;
  }
  if(space.fixed!==null) {
    row.fixedCount++;
    row.net14Bp=(row.net14Bp??0)+space.fixed-14;
    row.net30Bp=(row.net30Bp??0)+space.fixed-30;
  }
}
function finish(row) {
  if(row.paths) {
    row.bestBp/=row.paths;
    row.worstBp/=row.paths;
  }
  if(row.fixedCount) {
    row.net14Bp/=row.fixedCount;
    row.net30Bp/=row.fixedCount;
  }
  return row;
}

// Price reads for the three original horizons always go through the primary
// ledger. Other offsets use private supplementary proofs, never a candle.
export function reviewTiming(issues,venue,answer,getPoint,now,details=false) {
  const all=horizons.map(blank), separate=horizons.map(blank), next=horizons.map(()=>0);
  let expires=Infinity, enrolledCount=0;
  const records=[], seen=new Set();
  for(const issue of issues.filter(i=>enrolled(i,venue)).sort((a,b)=>a.firstVisibleAt-b.firstVisibleAt)) {
    if(seen.has(issue.id) || issue.firstVisibleAt>now) continue;
    seen.add(issue.id);
    enrolledCount++;
    // Include a full extra five minutes for the latest end of the paired clocks.
    const chosen=issue.calls.map((c,i)=>{
      if(issue.quote.t<next[i]) return false;
      next[i]=c.due+5*minute+grace;
      return true;
    });
    if(!issue.calls.some(c=>c.shown)) continue;
    const memo=new Map(), proofs=[], calls=[];
    function read(offset) {
      if(!memo.has(offset)) {
        const baseline=baseOffsets.has(offset);
        const proof=baseline ? answer(issue,issue.calls[horizons.indexOf(offset)]) : getPoint(issue,offset);
        const available=proof && proof.checkedAt<=now;
        const trade=available ? proof.trade : null;
        if(!trade) {
          const ends=issue.firstVisibleAt+offset*minute+grace;
          if(ends>=now) expires=Math.min(expires,ends+1);
          if(proof && proof.checkedAt>now) expires=Math.min(expires,proof.checkedAt);
        } else if(details && !baseline) proofs.push(proof);
        memo.set(offset,trade);
      }
      return memo.get(offset);
    }
    issue.calls.forEach((call,i)=>{
      if(!call.shown) return;
      const checks=delays.map(d=>evaluate(issue,call,d,read,now));
      const path=space(issue,call,read,now);
      add(all[i],checks,path);
      if(chosen[i]) add(separate[i],checks,path);
      if(details) calls.push({minutes:call.minutes,shown:call.shown,separate:chosen[i],checks,...path});
    });
    if(details) records.push({issue:issue.id,firstVisibleAt:issue.firstVisibleAt,quoteId:issue.quote.trade_id,calls,proofs});
  }
  return {version:1,enrolled:enrolledCount,all:all.map(finish),separate:separate.map(finish),expires,
    ...(details?{records}:{})};
}
