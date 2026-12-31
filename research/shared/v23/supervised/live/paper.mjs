// V23 conditional entries, evaluated on the same confirmed candles for all exits.
const STEP = 300000, GRACE = 15000, EPS = 1e-8;
export const defaults = Object.freeze({risk:null, fee:5, spread:1, slip:1});
export const modes = Object.freeze({fixed:"固定 2R", split:"分批止盈", trail:"分批＋移动止损"});
const positive = x => Number.isFinite(x) && x > 0;
const venueOK = v => v === "bn" || v === "okx";
const time = n => Number.isSafeInteger(n) && n > 0;
const require = (ok, msg) => { if (!ok) throw new Error(msg); };

export function settings(value) {
  const {risk,fee,spread,slip} = value;
  require((risk === null || (positive(risk) && risk <= 1e7)) &&
    [fee,spread,slip].every(n=>Number.isFinite(n) && n>=0 && n<=200), "检查预算和成本输入");
  return {risk,fee,spread,slip};
}

export function planAt(signal, entry, costs) {
  const {venue,t,side,plan:p} = signal;
  require(venueOK(venue) && time(t) && t % STEP === 0 && [1,-1].includes(side) &&
    p?.side === side && p.wait_start === t && p.entry_open_ms === t+STEP &&
    p.deadline_ms === t+12*STEP && [entry,p.reference,p.stop,p.lower,p.upper].every(positive) &&
    p.lower <= entry && entry <= p.upper &&
    side*(entry-p.stop) > EPS, "入场价、方向、价带或时钟不符");
  const c = settings(costs), unitRisk = side*(entry-p.stop);
  const result = {venue,t,side,entry,stop:p.stop,lower:p.lower,upper:p.upper,
    open:p.entry_open_ms,due:p.deadline_ms,tp1:entry+side*unitRisk,tp2:entry+2*side*unitRisk,unitRisk,costs:c};
  require(positive(result.tp1) && positive(result.tp2),"目标价不在有效范围");
  const stopLoss = -cash(result,p.stop).netUnit, targetNet = cash(result,result.tp2).netUnit;
  require(positive(stopLoss),"初始风险无效");
  const size = c.risk === null ? null : c.risk/stopLoss;
  return {...result,stopLoss,targetNet,size,rr:targetNet/stopLoss};
}

function cash(plan, mark) {
  const {side,entry,costs:{fee,spread,slip}} = plan;
  const drag = (spread+slip)/10000, feeRate = fee/10000;
  const pay = entry*(1+side*drag), get = mark*(1-side*drag);
  const fees = feeRate*(pay+get), execution = drag*(entry+mark);
  return {netUnit:side*(mark-entry)-fees-execution,costUnit:fees+execution};
}

function adjacent(trade, due) {
  return trade && time(trade.trade_id) && time(trade.previous_trade_id) &&
    trade.trade_id === trade.previous_trade_id+1 && time(trade.previous_t) && time(trade.t) &&
    trade.previous_t < due && due <= trade.t && trade.t <= due+GRACE && positive(trade.price);
}

export function newPaper(signal, trade, costs) {
  const plan = planAt(signal,trade?.price,costs);
  require(adjacent(trade,plan.open) && (trade.venue == null || trade.venue === plan.venue),
    "缺少同所开盘相邻成交");
  return {version:1,plan,origin:{...trade,venue:plan.venue}};
}

function closedPath(record, bars) {
  const {open,due,venue,entry} = record.plan;
  const path = bars.filter(b=>open<b.t && b.t<=due);
  const valid = path.every((b,i)=>b.t===open+(i+1)*STEP && (!b.venue || b.venue===venue) &&
    [b.open,b.low,b.high,b.close].every(positive) && b.low <= Math.min(b.open,b.close) &&
    Math.max(b.open,b.close) <= b.high);
  if (!valid || (path.length && Math.abs(path[0].open-entry)>1e-5)) {
    return {path:[],gap:true};
  }
  return {path,gap:false};
}

function exitMode(plan,path,end,mode) {
  const {entry,side,tp1,tp2,open,unitRisk} = plan;
  let stop=plan.stop, remains=1;
  const fills=[];
  const reached=(price,level)=>side*(price-level)>=-EPS;
  const touched=(price)=>side*(price-stop)<=EPS;
  function fill(t,price,fraction,kind,ambiguous=false) {
    fills.push({t,price,fraction,kind,ambiguous});
    remains-=fraction;
  }
  for (const bar of path) {
    const {t,open:op,high,low,close} = bar;
    const favorable=side===1?high:low, adverse=side===1?low:high;
    const opened=Math.max(open,t-STEP);
    const stopName=stop===plan.stop?"stop":"trail";
    if (touched(op)) { fill(opened,op,remains,stopName); break; }
    if (mode!=="fixed" && remains===1 && reached(op,tp1)) fill(opened,tp1,.5,"tp1");
    if (reached(op,tp2)) { fill(opened,tp2,remains,"tp2"); break; }
    if (touched(adverse)) {
      const rival=mode!=="fixed" && remains===1 ? tp1 : tp2;
      fill(t,stop,remains,stopName,reached(favorable,rival));
      break;
    }
    if (mode!=="fixed" && remains===1 && reached(favorable,tp1)) fill(t,tp1,.5,"tp1");
    if (reached(favorable,tp2)) { fill(t,tp2,remains,"tp2"); break; }
    if (mode==="trail" && remains===.5) {
      // This confirmed close can tighten protection starting with the next bar.
      const tighten=side===1?Math.max:Math.min;
      stop=tighten(stop,entry,close-side*unitRisk);
    }
  }
  if (remains && end) fill(end.t,end.price,remains,"expiry");
  let netUnit=0,costUnit=0;
  for (const f of fills) {
    const cashFlow=cash(plan,f.price);
    netUnit+=f.fraction*cashFlow.netUnit;
    costUnit+=f.fraction*cashFlow.costUnit;
  }
  return {stop,remains,fills,netBp:netUnit/entry*10000,
    net:plan.size===null?null:netUnit*plan.size,costBp:costUnit/entry*10000};
}

export function simulate(record,bars,end=null) {
  const {plan,origin}=record;
  const {path,gap}=closedPath(record,bars);
  const complete=!gap && path.at(-1)?.t===plan.due;
  const verifiedEnd=complete && end?.venue===plan.venue && adjacent(end,plan.due) &&
    end.trade_id>origin.trade_id ? end : null;
  const paths=Object.fromEntries(Object.keys(modes).map(m=>[m,exitMode(plan,path,verifiedEnd,m)]));
  const marks=path.flatMap(b=>[b.high,b.low]).concat(verifiedEnd?[verifiedEnd.price]:[]);
  const returns=marks.map(p=>plan.side*(p/plan.entry-1)*10000);
  return {status:complete && Object.values(paths).every(x=>x.remains===0)?"done":gap?"gap":"pending",
    barThrough:path.at(-1)?.t??null,mfe:returns.length?Math.max(0,...returns):null,
    mae:returns.length?Math.max(0,...returns.map(r=>-r)):null,paths};
}

export function metrics(records,mode) {
  const ordered=records.map(row=>row.result.paths[mode]).sort((a,b)=>a.fills.at(-1).t-b.fills.at(-1).t);
  let netBp=0,peak=0,drawdown=0;
  for (const item of ordered) {
    netBp+=item.netBp;
    peak=Math.max(peak,netBp);
    drawdown=Math.max(drawdown,peak-netBp);
  }
  const sized=ordered.filter(x=>x.net!==null);
  return {n:ordered.length,wins:ordered.filter(x=>x.netBp>0).length,netBp,drawdown,
    avg:ordered.length?netBp/ordered.length:null,sized:sized.length,net:sized.reduce((n,x)=>n+x.net,0)};
}
