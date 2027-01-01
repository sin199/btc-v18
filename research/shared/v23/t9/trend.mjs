// T9 is a research overlay. The caller supplies closed bars in exchange time.
// State is local to one venue. No order side effects or modification of G2.
const step=300000;
const tick=x=>Math.round(x*10);

function impulse(bars) {
  if(bars.length<12) return null;
  const {t,close}=bars.at(-1);
  const from=tick(bars.at(-7).close),to=tick(close),side=Math.sign(to-from);
  if(!side) return null;
  let count=0;
  for(let k=6;k>0;k--){
    const p=tick(bars.at(-k).close);
    if((p-to)*side>0) return null;
    if(side*(p-tick(bars.at(-k-1).close))>0) count++;
  }
  if(count<5) return null;
  const range=bars.reduce((s,r)=>s+(r.high-r.low)/r.close,0)*1e4/12;
  const limitBp=Math.min(45,Math.max(15,Math.round(range*10)/10));
  if(Math.abs(to-from)*1e4 < 2*limitBp*from-1e-7) return null;
  return {side,from,to,t,limitBp,pivot:to,first:0};
}

function advance(probe, t, price, events) {
  const {side,from,to}=probe;
  const pull=side*(to-price), span=Math.abs(to-from);
  if(pull>=span) return false; // fully recovered
  if(!probe.first){
    if(t>probe.t+3*step || pull<0) return false;
    if(3*pull>=span) {probe.first=t;probe.pivot=price;}
    return true;
  }
  if(t>probe.first+3*step) return false;
  if(side*(price-probe.pivot)<0) probe.pivot=price;
  if(2*pull>side*(to-probe.pivot)) return true;
  events.push({side,start:t,end:t+12*step,impulseAt:probe.t,first:probe.first,
    from:from/10,to:to/10,pivot:probe.pivot/10,trigger:(probe.pivot+to)/20,
    limitBp:probe.limitBp});
  return false;
}

export function createTracker(venue) {
  if(!['bn','okx'].includes(venue)) throw Error('venue');
  let last=null,bars=[],pending=[],active=null;
  const clear=()=>{bars=[];pending=[];active=null;};
  return (bar,asOf)=>{
    const {t,high,low,close,volume}=bar;
    if(bar.venue!==venue || !Number.isSafeInteger(t) || t<=0 || t%step ||
       !Number.isSafeInteger(asOf) || t>asOf || last!==null && t<=last ||
       ![high,low,close,volume].every(Number.isFinite) || volume<0 ||
       !(low>0 && high>=close && close>=low) || Math.abs(close*10-tick(close))>1e-6)
      throw Error('invalid, unordered or unclosed market bar');
    if(t-last!==step || !volume) clear();
    last=t;
    if(!volume) return null;
    bars.push({t,high,low,close});
    if(bars.length>12) bars.shift();
    if(active && (t>=active.end || active.side*(tick(close)-tick(active.pivot))<=0)) active=null;
    const events=[];
    pending=pending.filter(x=>advance(x,t,tick(close),events));
    const latest=events.at(-1); // probes are ordered by impulse end time
    if(latest && latest.side!==active?.side) active=Object.freeze({venue,...latest});
    const probe=impulse(bars);
    if(probe) pending.push(probe);
    return active;
  };
}

export function compare(side,active) {
  if(![-1,0,1].includes(side) || active && ![-1,1].includes(active.side))
    throw Error('invalid vote');
  const conflict=!!active && active.side*side<0;
  return {g2:side,t9:conflict?active.side:side,w:conflict?0:side};
}
