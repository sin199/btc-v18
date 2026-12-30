import {loadConfidence} from "./confidence.mjs";
import {loadOpportunity} from "./opportunity.mjs";
import {loadOverlap,loadBands,atPaint,assess,storageTagOK,summary as c1Summary,renderConfidence} from "./advisor.mjs";
import {market, directionMarket, opening, quote, settlement, planPath} from "./market.mjs";
import {latest} from "./model.mjs";
import {loadDirection, direction} from "./direction.mjs";
import {loadD6, predictD6} from "./d6.mjs";
import {loadLocal, predictLocal} from "./local.mjs";
import {contextFor, guardLocal, invalidated} from "./guard.mjs";
import {createLedger, fresh, summarize, horizons, step, issueWindow, grace} from "./ledger.mjs?v=g2";

const $ = id => document.getElementById(id);
const hashes = {
  bn: "fb6972247a12175b1d57902e637a1c57fe1a3240dc65a778199a5b0c7235e0df",
  okx: "e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3",
};
const date = new Intl.DateTimeFormat("sv-SE", {
  timeZone:"Asia/Shanghai", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit",
});
const preciseDate = new Intl.DateTimeFormat("sv-SE", {
  timeZone:"Asia/Shanghai", month:"2-digit", day:"2-digit", hour:"2-digit", minute:"2-digit",
  second:"2-digit", fractionalSecondDigits:3,
});
const stamp = ms => date.format(ms);
const amount = new Intl.NumberFormat("en-US", {minimumFractionDigits:1, maximumFractionDigits:2}).format;
const reasons = {below_or_tie:"未达到门槛或多空评分并列", cooldown:"同所预警仍在冷却期",
  quota:"已用完当日提醒额度", sent:"提前方向与入场路径达到冻结门槛"};
const outcomes = {opening_mismatch:"开盘首笔与行情开盘价不一致，停止模拟",storage_error:"本机记录失败，候选已停用",guard_touch:"已撤回 · 等待期越过方向失效价",guard_withdrawn:"已撤回 · 方向或行情中断",
  pending_open:"等候开盘核验", awaiting_open_evidence:"暂缺开盘首笔成交证据",
  opening_window_elapsed:"错过开盘核验窗口", entry_confirmed:"开盘满足模拟入场，追踪至到期",
  wait_stop:"已撤回 · 等待期触及失效价", open_stop:"已撤回 · 开盘价已失效",
  deviation:"已撤回 · 开盘价超出价带",
  observed_stop:"已停止追踪 · 观察成交触及失效价", observed_target:"已结束追踪 · 观察成交触及目标价",
  path_unverified:"已到期 · 中途路径未完整核验", end_unverified:"已到期 · 暂缺到期成交",
};
const openingStates = ["pending_open","awaiting_open_evidence"];
const active = () => document.visibilityState === "visible";
function viewportBounds() {
  const view = window.visualViewport;
  const left = view?.offsetLeft ?? 0, top = view?.offsetTop ?? 0;
  return {left, top, bottom:top+(view?.height ?? window.innerHeight),
    right:left+(view?.width ?? window.innerWidth)};
}
function inView(node,bounds = viewportBounds()) {
  if (node.hidden || !active()) return false;
  const box = node.getBoundingClientRect();
  return box.width > 0 && box.height > 0 && box.top >= bounds.top && box.left >= bounds.left &&
    box.bottom <= bounds.bottom && box.right <= bounds.right;
}
function syncDirectionDock() {
  const dock = $("direction-dock"), bounds = viewportBounds();
  dock.hidden = !active() || inView($("directions"),bounds);
  if (!dock.hidden) {
    dock.style.left = bounds.left+"px";
    dock.style.width = (bounds.right-bounds.left)+"px";
    dock.style.bottom = Math.max(0,window.innerHeight-bounds.bottom)+"px";
  }
}
function directionsInView() {
  return inView($("directions")) || inView($("direction-dock"));
}
const clock = () => Date.now();
const visibleFrame = () => new Promise(resolve => {
  const timeout = setTimeout(() => resolve(false), 800);
  requestAnimationFrame(() => {
    if (!directionsInView()) {
      clearTimeout(timeout);
      resolve(false);
      return;
    }
    requestAnimationFrame(() => {
      clearTimeout(timeout);
      resolve(directionsInView());
    });
  });
});
const serialize = (name, fn) => navigator.locks ?
  navigator.locks.request("v23/"+name,{signal:AbortSignal.timeout(1400)},fn) : fn();
const entries = new Map();
const models = new Map();
const d6Models = new Map();
const localModels = new Map();
// Fail closed for this page even if a storage quota error prevents persisting the withdrawal.
const blocked = new Map();
function withdrawn(issue,call) {
  if (!issue?.id) return null;
  const key = issue.id+(call ? "/"+call.minutes : "");
  return blocked.get(key) || (call ? ledger.callWithdrawal(issue,call) : ledger.withdrawal(issue));
}
function withdraw(issue,call,reason,trade) {
  if (withdrawn(issue,call)) return;
  const at = clock();
  const key = issue.id+(call ? "/"+call.minutes : "");
  try {
    if (call) ledger.withdrawCall(issue,call,at,reason,trade);
    else ledger.withdraw(issue,at,reason,trade);
  } catch {
    blocked.set(key,{at,reason,trade});
    ledgerFault = "方向已在本页撤回，但本机存储失败。请导出并检查可用空间。";
  }
}
function inspectLive(issue) {
  const now = clock();
  if (!issue?.id || !issue.guard || issue.venue!==venue || !active() || requireQuote ||
      quoteFault || now>=issue.bar+step || !fresh(quoteNow,venue,now,issue.firstVisibleAt) || withdrawn(issue)) return;
  for (const call of issue.calls) {
    if (invalidated(issue,call,quoteNow))
      withdraw(issue,call,"成交逆向触线",quoteNow);
  }
}
const c1Models=new Map(), q1Models=new Map(), c1Loading=new Map(), q1Loading=new Map();
const c1Rows=new Map();
let c1Book, fullRead, focusDecision, focusFault="", focusChecking=false,focusJob;
let nextFocus=0, nextPrime=0, focusProof;
// A display receipt expires even if another tab or an earlier visit recorded the plan.
const focusBlocked=new Map();
function checkReceipt(record, path, at) {
  if(at!==generation||!active()||record.signal.venue!==venue) return;
  focusProof=path?{id:record.signal.issue,at,path}:null;
}
function hasReceipt(record, now) {
  const proof=focusProof, path=proof?.path;
  return Boolean(record&&proof&&proof.at===generation&&proof.id===record.signal.issue&&
    !focusBlocked.has(proof.id)&&!path.stopTouched&&!path.guardTouched&&
    path.checkedAt<=now&&path.checkedAt>=record.signal.observed_ms&&
    path.bar===record.signal.t&&path.trade_id>=record.signal.initial.trade_id&&
    path.trade_id<=quoteNow?.trade_id&&fresh(path,venue,now,record.signal.t)&&
    record.signal.side*(quoteNow.price-record.signal.plan.stop)>1e-8);
}
const retry = new Map();
const planRows = new Map();
let venue = "okx", generation = 0, hours = 4, candles = [], signal, shownDirection, quoteNow;
let nextMarket = 0, nextDirection = 0, nextQuote = 0, nextAudit = 0, nextPlan = 0, nextAdmit = 0, lastVenueStart;
let pendingDirection;
let marketJob, directionJob, admitJob, quoteJob, planBusy = false, auditBusy = false, pathPending = false;
let requireQuote = false;
let quoteFault = "", forecastFault = "", entryFault = "", ledgerFault = "", ledger;

function accountForVenue() {
  if (!active() || lastVenueStart === venue) return;
  lastVenueStart = venue;
  try {
    ledgerFault = "";
    ledger = createLedger(localStorage,()=>{ledgerFault = "发现损坏的浏览器记录，已排除。";});
    ledger.seenVenue(venue,clock());
    c1Book=createLedger(localStorage,()=>{focusFault="本机模拟记录损坏，暂停显示候选。";},"v23-c1-shadow-v1/");
    prime(venue);
  } catch {
    ledger = null; c1Book=null;
    ledgerFault = "浏览器存储不可用，无法登记或核验。";
  }
}

function memo(cache, key, loader) {
  if (!cache.has(key)) {
    const pending = loader().catch(error => { cache.delete(key); throw error; });
    cache.set(key,pending);
  }
  return cache.get(key);
}

let bandsPromise=null,bandsLookup=null,overlapPromise=null,overlapLookup=null;
function prime(key) {
  nextPrime=clock()+15000;
  // Optional references must never delay or invalidate a G2 first paint.
  if(!c1Models.has(key)) void memo(c1Loading,key,()=>loadConfidence(key)).then(m=>{
    c1Models.set(key,m);
    if(key===venue) { focusFault=""; drawDirections(); }
  }).catch(()=>{if(key===venue) focusFault="置信度资料暂缺，暂不标记精选。";});
  if(!overlapPromise) overlapPromise=loadOverlap().then(get=>{ overlapLookup=get; }).catch(()=>{});
  if(!bandsPromise) bandsPromise=loadBands().then(get=>{ bandsLookup=get; }).catch(()=>{});
  if(!q1Models.has(key)) void memo(q1Loading,key,()=>loadOpportunity(key))
    .then(m=>q1Models.set(key,m)).catch(()=>{});
}

function focusPlans(key=venue) {
  if(!c1Rows.has(key)) {
    const list=c1Book?.plans(key)||[];
    const valid=list.filter(row=>storageTagOK(row,ledger?.find(key,row?.signal?.t)));
    if(list.length!==valid.length) focusFault="无法核对的本机计划已排除。";
    c1Rows.set(key,valid);
  }
  return c1Rows.get(key).map(row=>focusBlocked.get(row.signal.issue)||row);
}
const studyPlan=record=>record?.signal?.version==="V23-C1";
const allPlans=()=>[...plansForVenue(),...focusPlans()];

function focusStopped(issue) {
  return !issue?.id||!issue.guard?.c1||withdrawn(issue)||withdrawn(issue,issue.calls[0]);
}

async function evaluateFocus() {
  const issue=shownDirection, at=generation, key=venue, time=clock();
  const model=c1Models.get(key);
  if(!model||!c1Book||!active()||!fullRead||focusJob===at||focusStopped(issue)||
      nowInvalid()||focusDecision?.t===issue.bar||fullRead.venue!==key||
      fullRead.bars.at(-1).t!==issue.bar) return;
  function nowInvalid() {
    return at!==generation||shownDirection?.id!==issue?.id||!active()||requireQuote||quoteFault||
      clock()>=issue.bar+issueWindow||!fresh(quoteNow,key,clock(),issue.bar);
  }
  focusJob=at;
  nextFocus=time+1400;
  try {
    if(focusPlans().some(r=>r.signal.t===issue.bar)) return;
    const proposed=assess(model,fullRead,issue,time,quoteNow);
    if(!proposed.side){
      focusDecision=proposed; focusFault=""; return;
    }
    focusChecking=true;
    const path=await planPath(key,proposed,fetch,quoteNow);
    await serialize("c1/"+key+"/"+issue.bar,()=>{
      if(nowInvalid()||focusStopped(issue)) return;
      const record=c1Book.plan(proposed,clock());
      if(!storageTagOK(record,issue)) throw Error("模拟计划缺少原件。");
      c1Rows.delete(key);
      if(path.stopTouched||path.guardTouched||proposed.side*(quoteNow.price-proposed.plan.stop)<=1e-8)
        updatePlan(record,openingStates,{status:path.stopTouched||!path.guardTouched?"wait_stop":"guard_touch",pathTrade:path});
      checkReceipt(record,path,at);
      focusDecision=proposed;
      focusChecking=false;
      focusFault="";
    });
  } catch (e) {
    if(at===generation) focusFault=e.message||"等待同所价格核验。";
  } finally {
    if(focusJob===at) { focusJob=null; focusChecking=false; }
    if(at===generation) drawDirections();
  }
}

function entryModel(key) {
  return memo(entries,key,async () => {
    const resp = await fetch(new URL("./"+key+".json",import.meta.url),{signal:AbortSignal.timeout(10000)});
    if (!resp.ok) throw new Error("条件入场权重不可用");
    const data = await resp.arrayBuffer();
    const sum = [...new Uint8Array(await crypto.subtle.digest("SHA-256",data))]
      .map(n => n.toString(16).padStart(2,"0")).join("");
    if (sum !== hashes[key]) throw new Error("条件入场权重核验失败");
    return JSON.parse(new TextDecoder().decode(data));
  });
}
function renderChart() {
  const node = $("chart");
  const box = node.getBoundingClientRect();
  if (!box.width) return;
  const scale = window.devicePixelRatio || 1;
  node.width = Math.round(box.width*scale);
  node.height = Math.round(box.height*scale);
  const ctx = node.getContext("2d");
  ctx.scale(scale, scale);
  const series = candles.slice(-hours*12-1);
  if (series.length < 2) {
    $("move").textContent = "";
    return;
  }
  const values = series.map(b => b.close);
  const min = Math.min(...values), max = Math.max(...values);
  const pad = Math.max((max-min)*.08,.2);
  const low = min-pad, high = max+pad;
  const w = Math.max(40, box.width-72), bottom = box.height-22;
  const x = i => 2 + w*i/(values.length-1);
  const y = p => 8 + (bottom-16)*(high-p)/(high-low);
  ctx.font = "12px system-ui";
  for (const v of [max, (min+max)/2, min]) {
    ctx.beginPath(); ctx.strokeStyle = "#334658"; ctx.setLineDash([3,5]);
    ctx.moveTo(2,y(v)); ctx.lineTo(w+2,y(v)); ctx.stroke();
    ctx.fillStyle = "#9cb0c7"; ctx.fillText(amount(v),w+9,y(v)+4);
  }
  ctx.setLineDash([]);
  ctx.beginPath();
  values.forEach((v,i) => i ? ctx.lineTo(x(i),y(v)) : ctx.moveTo(x(i),y(v)));
  ctx.lineTo(x(values.length-1),bottom); ctx.lineTo(2,bottom); ctx.closePath();
  const gradient = ctx.createLinearGradient(0,2,0,bottom);
  gradient.addColorStop(0,"#3bcdb446"); gradient.addColorStop(1,"#3bcdb405");
  ctx.fillStyle = gradient; ctx.fill();
  ctx.beginPath();
  values.forEach((v,i) => i ? ctx.lineTo(x(i),y(v)) : ctx.moveTo(x(i),y(v)));
  ctx.strokeStyle = "#5cd6be"; ctx.lineWidth = 2.2; ctx.stroke();
  ctx.beginPath(); ctx.arc(x(values.length-1),y(values.at(-1)),3.7,0,2*Math.PI);
  ctx.fillStyle = "#5cd6be"; ctx.fill();
  ctx.fillStyle = "#9cb0c7";
  ctx.fillText(stamp(series[0].t).slice(-5),2,box.height-4);
  ctx.fillText(stamp(series.at(-1).t).slice(-5),w-28,box.height-4);
  const change = 100*(values.at(-1)/values[0]-1);
  $("move").textContent = (change>0?"+":"")+change.toFixed(2)+"%";
  $("move").className = change>=0 ? "up" : "down";
}

function status(msg,kind="") {
  $("feed").textContent = msg;
  $("dot").className = kind;
}

function plansForVenue() {
  if (!planRows.has(venue)) planRows.set(venue,ledger?.plans(venue) || []);
  return planRows.get(venue);
}

function updatePlan(record,expected,next) {
  if (!ledger) return;
  try {
    if(studyPlan(record)) {
      c1Book?.updatePlan(record,expected,next);
      c1Rows.delete(record.signal.venue);
    } else if (ledger.updatePlan(record,expected,next)) planRows.delete(record.signal.venue);
  } catch {
    if(studyPlan(record)) {
      focusBlocked.set(record.signal.issue,{...record,status:"storage_error"});
      c1Rows.delete(record.signal.venue);
      focusProof=null;
    }
    ledgerFault = "条件计划状态写入失败。";
  }
}

function drawPlans() {
  const now = clock(), recent = plansForVenue().at(-1);
  const conditionFresh = active() && signal && now < signal.valid_before;
  const current = conditionFresh && recent?.signal.t === signal.t ? recent : null;
  const canShowPlan = current && openingStates.includes(current.status) &&
    now < current.signal.plan.entry_open_ms && fresh(quoteNow,venue,now) && !pathPending && !quoteFault && !requireQuote;
  const tag = $("action");
  tag.className = "action watch";
  if (!conditionFresh) {
    tag.textContent = "等待条件评估";
    $("reason").textContent = entryFault || "每根新确认收盘后评估。";
  } else if (canShowPlan) {
    tag.textContent = current.signal.side === 1 ? "条件多" : "条件空";
    tag.className = "action "+(current.signal.side === 1 ? "up" : "down");
    $("reason").textContent = reasons.sent;
  } else if (current && !openingStates.includes(current.status)) {
    tag.textContent = "条件已撤回";
    $("reason").textContent = outcomes[current.status];
  } else if (signal.side) {
    tag.textContent = "条件待核验";
    $("reason").textContent = ledgerFault || entryFault || "等待最新成交和等待期价格核验。";
  } else {
    tag.textContent = "观望";
    $("reason").textContent = reasons[signal.reason] || signal.reason;
  }
  $("signal-time").textContent = conditionFresh ? stamp(signal.t)+" 收盘" : "等候收盘";
  for (const side of ["long","short"]) {
    const item = conditionFresh && signal.scores[side];
    $(side).textContent = item ? item.joint.toFixed(4)+" / "+item.cut.toFixed(4) : "—";
  }
  $("plan").hidden = !canShowPlan;
  if (canShowPlan) {
    const p = current.signal.plan;
    $("band").textContent = (p.lower_open?"(":"[")+amount(p.lower)+" – "+amount(p.upper)+(p.upper_open?")":"]");
    $("stop").textContent = amount(p.stop)+" USDT";
    $("open").textContent = stamp(p.entry_open_ms);
    $("expiry").textContent = stamp(p.deadline_ms);
    $("opening").textContent = outcomes[current.status];
  }
  $("previous").hidden = !recent || !!canShowPlan;
  if (recent) {
    $("previous-time").textContent = stamp(recent.signal.t);
    const side = recent.signal.side === 1 ? "条件多" : "条件空";
    let detail = outcomes[recent.status] || "待核验";
    if (recent.openTrade?.price) detail += " · 开盘 "+amount(recent.openTrade.price)+" USDT";
    if (recent.endTrade?.price) detail += " · 到期 "+amount(recent.endTrade.price)+" USDT";
    if (recent.pathTrade?.price) detail += " · "+amount(recent.pathTrade.price)+" USDT（前台抽样）";
    $("previous-result").textContent = side+" · "+detail;
  }
}

function drawQuote() {
  const ok = !quoteFault && !requireQuote && fresh(quoteNow,venue,clock());
  $("trade").textContent = ok ? amount(quoteNow.price) : "—";
  $("trade-time").textContent = quoteNow ? preciseDate.format(quoteNow.t) : "—";
  $("trade-age").className = ok ? "ready" : "stale";
  $("trade-age").textContent = ok ? "价龄 "+((clock()-quoteNow.t)/1000).toFixed(1)+" 秒" :
    quoteFault || (requireQuote ? "正在重新核验成交" : quoteNow ? "成交已过期" : "等待同所成交");
  return ok;
}

const rationale = {quote:"起价反向",trend:"走势冲突",split:"模型分歧",agree:"两版同向"};
const percent = (a,b) => b ? (100*a/b).toFixed(1)+"%" : "—";

function drawDirections(group = shownDirection) {
  const now = clock();
  const ok = active() && group && now < group.bar+step && fresh(quoteNow,venue,now) && !quoteFault && !requireQuote;
  const stopped = ok && withdrawn(group);
  const cleared = [];
  for (let i=0;i<horizons.length;i++) {
    const h = horizons[i], call = group?.calls[i];
    const revoked = ok && call.shown && withdrawn(group,call);
    if (revoked) cleared.push(h);
    const side = ok && !stopped && !revoked && group.guard ? call.shown : 0;
    const caption = !ok || !group.guard ? "待核验" : stopped || revoked ? "已撤回" :
      side===1 ? "看涨" : side===-1 ? "看跌" : "观望";
    const support = side && group.guard.local ?
      (side === call.direction && side === Math.sign(group.guard.d6.scores[i]) ? "三方同向" :
        side === call.direction ? "局部 + D1" : "局部 + D6") : "";
    const reason = !ok ? "等待行情" : stopped ? "行情中断" : revoked ? "逆向触线" :
      !group.guard ? "旧版原件" : support || rationale[group.guard.reasons[i]] || "等候确认";
    $("why-"+h).textContent = reason;
    for (const prefix of ["dir-","dock-"]) {
      const node = $(prefix+h);
      if (caption !== node.textContent) node.textContent = caption;
      node.className = side === 1 ? "up" : side === -1 ? "down" : "watch";
    }
  }
  $("dir-time").textContent = ok && group.firstVisibleAt ?
    "首次可见 "+preciseDate.format(group.firstVisibleAt) : "首次可见 —";
  $("dir-base").textContent = ok && group.quote ?
    "起价 "+amount(group.quote.price)+" · #"+group.quote.trade_id : "核验起点 —";
  let note = "等待新确认收盘和五秒内的同所成交。";
  if (ok && !group.guard) note = "本根已按旧版登记，下一根启用双重确认。";
  else if (stopped) note = "本根已撤回，等待下一根重新判断。";
  else if (ok) {
    const names = cleared.length ? cleared.join("、")+" 分钟已撤回。" : "";
    const threshold = (group.guard.limitBp/100).toFixed(3)+"%";
    note = names+(group.guard.shown.some(Boolean) ?
      "起价逆向变动 "+threshold+" 时撤回对应方向。下一根重新判断。" :
      "本组全部观望，各模型仍独立核验。下一根重新评估。");
  }
  $("dir-note").textContent = ledgerFault || forecastFault || note;
  const revoked=group?.id?group.calls.map(call=>Boolean(withdrawn(group,call))):[false,false,false];
  let hint=focusFault;
  if(!ok) hint=quoteFault||forecastFault||(requireQuote?"正在重新核验成交。":hint);
  else if(!group.guard?.c1) hint="首次显示时没有 C1 标记，本根不补发。";
  const record=focusPlans().at(-1);
  const waiting=record?.status==="pending_open"&&record.signal.t===group?.bar;
  const checking=focusChecking||(waiting&&!hasReceipt(record,now));
  if(ok&&checking&&!hint) hint="重新核对等候期最高、最低和当前成交，暂不显示价带。";
  renderConfidence({$,stamp,amount},{model:c1Models.get(venue),historyOnly:q1Models.get(venue),bands:bandsLookup,overlap:overlapLookup,book:ledger,
    venue,now,live:ok,group,paused:!!stopped,withdrawn:revoked,record,
    decision:focusDecision,checking,quote:quoteNow,statusText:outcomes,note:hint});

}

function drawAudit() {
  const result = ledger ? summarize(ledger,venue,clock()) : [];
  $("missed-30").textContent = result[0]?.missed ?? "—";
  for (const h of horizons) {
    const all = result.find(r=>r.minutes === h), row = all?.guard;
    $("rate-"+h).textContent = row?.verified ? (100*row.correct/row.verified).toFixed(2)+"%" :
      row ? "待验证" : "—";
    for (const stat of ["correct","verified","pending","missing","skipped","withdrawn"]) {
      $(stat+"-"+h).textContent = row ? row[stat] : "—";
    }
    $("coverage-"+h).textContent = h+" 分 "+(row ? percent(row.issued,row.issued+row.skipped) : "—");
    const diff = row ? row.changedRight-row.changedWrong : 0;
    $("delta-"+h).textContent = h+" 分 "+(row?.verified ? (diff>0?"+":"")+diff+" 次" : "—");
    $("delta-"+h).className = !row?.verified || !diff ? "" : diff>0 ? "up" : "down";
    $("baseline-"+h).textContent = row?.verified ?
      h+" 分钟 · 同批 "+row.verified+" 组 · G2 对 "+row.correct+" · D1 对 "+(row.correct-diff)+" · 固定涨 "+row.up+" · 固定跌 "+row.down+
        " · 顺上小时 "+row.trend+
        " · 逆上小时 "+row.fade : h+" 分钟 · 待核验";
    $("all-"+h).textContent = row?.sample ?
      "全量 "+row.sample+" 组 · D1 对 "+row.d1+" · D6 对 "+row.d6+" · 局部对 "+row.local+"/"+row.localN+" · 逆势对 "+row.fullFade+
      "。确认方向识别上涨 "+row.caughtUp+"/"+row.actualUp+"、下跌 "+row.caughtDown+"/"+row.actualDown+
      "。相比 D1 改对 "+row.changedRight+" 次，改错 "+row.changedWrong+" 次。观望拦下 "+row.blockedWrong+" 次错误，放弃 "+row.blockedRight+" 次正确判断。" : "";
    $("history-"+h).textContent = h+" 分钟 · "+(all ?
      "正确 "+all.correct+" / 已核 "+all.verified+" · 待核 "+all.pending+" · 缺测 "+all.missing : "—");
  }
  $("audit-note").textContent = ledgerFault || "新版单独统计 · 观望不算漏发 · 撤回仍计分 · 各期样本有重叠";
  $("export").disabled = !ledger;
  for(const r of c1Summary(ledger,venue,clock())) {
    $("c1-local-"+r.minutes).textContent=r.minutes+" 分钟 · 精选 "+r.calls+" / 标记 "+r.total+
      " · 命中 "+r.hits+" / 已核 "+r.n+"（"+percent(r.hits,r.n)+"） · 待核 "+r.pending+
      " · 缺测 "+r.missing+" · 撤回 "+r.withdrawn+" · 同批 G2 "+r.g2_hits+"/"+r.g2_n+"（"+percent(r.g2_hits,r.g2_n)+"）";
    if(r.minutes===30) $("c1-fee-audit").textContent="30 分钟精选方向超过往返费用 "+r.aboveCost+" / "+r.n+"。";
  }
}

function draw() {
  syncDirectionDock();
  drawQuote();
  if (shownDirection && clock() >= shownDirection.bar+step) shownDirection = null;
  if (active() && shownDirection?.firstVisibleAt && !requireQuote &&
      (quoteFault || !fresh(quoteNow,venue,clock()))) {
    withdraw(shownDirection,null,quoteFault || "成交超过五秒",quoteNow ?? null);
    forecastFault = "本根已撤回 · "+(quoteFault || "成交超过五秒")+"。等待下一根重新判断。";
    shownDirection = null;
  }
  inspectLive(shownDirection);
  for(const r of focusPlans()){
    if(!openingStates.includes(r.status)) continue;
    const issue=ledger.find(venue,r.signal.t);
    if(focusStopped(issue)) updatePlan(r,openingStates,{status:"guard_withdrawn"});
  }
  drawDirections();
  drawPlans();
}

function acceptQuote(update) {
  if (!quoteNow || (update.trade_id >= quoteNow.trade_id && update.t >= quoteNow.t)) {
    quoteNow = update;
    quoteFault = "";
    requireQuote = false;
    inspectLive(shownDirection);
    for (const record of allPlans()) {
      const p = record.signal.plan;
      if (openingStates.includes(record.status) && clock() < p.entry_open_ms &&
          fresh(update,venue,clock(),p.wait_start) && p.side*(update.price-p.stop) <= 0) {
        updatePlan(record,openingStates,{status:"wait_stop",pathTrade:update});
      }
    }
  }
}

async function admit(prediction,at) {
  await serialize("issue/"+prediction.venue+"/"+prediction.t,async () => {
    if (at !== generation || !active() || !ledger) return;
    const old = ledger.find(prediction.venue,prediction.t);
    if (old) {
      if (!withdrawn(old)) { shownDirection = old; inspectLive(old); }
      else forecastFault = "本根方向已撤回，等待下一根新判断。";
      drawDirections();
      return;
    }
    syncDirectionDock();
    if (!directionsInView()) return;
    const startQuote = quoteNow;
    if (clock() >= prediction.t+issueWindow || !fresh(startQuote,prediction.venue,clock(),prediction.t)) {
      forecastFault = "未取得登记窗口内的同所新成交。";
      drawDirections();
      return;
    }
    // The second foreground animation frame records a browser paint receipt.
    const guard = {...guardLocal(prediction,startQuote),context:prediction.context};
    try {
      const tag=atPaint(c1Models.get(venue),prediction.c1Window,guard);
      if(tag) guard.c1=tag;
    } catch { focusFault="C1 行情或版本不符，本根不加标记。"; }
    const provisional = {bar:prediction.t,quote:startQuote,guard,
      calls:horizons.map((minutes,i)=>({minutes,direction:prediction.directions[i],shown:guard.shown[i],agreement:prediction.agreement[i]}))};
    shownDirection = provisional;
    forecastFault = "";
    drawQuote();
    drawDirections();
    provisional.painted = visibleFrame();
    if (await provisional.painted && at === generation) {
      try {
        if (shownDirection !== provisional || quoteFault || requireQuote) throw Error("显示前成交证据失效。");
        if (quoteNow.trade_id !== startQuote.trade_id && guard.shown.some(side=>
            side && side*(quoteNow.price/startQuote.price-1)*10000 <= -guard.limitBp+1e-8))
          throw Error("首显前价格已反向触线，重新核对起点。");
        shownDirection = ledger.issue({...prediction,guard},startQuote,clock());
        inspectLive(shownDirection);
        forecastFault = "";
      } catch (error) {
        shownDirection = null;
        forecastFault = error.message || "首显登记失败。";
      }
    } else if (shownDirection === provisional) {
      shownDirection = null;
    }
    if (at === generation) { drawDirections(); drawAudit(); }
  });
}

function chartSnapshot(bars) {
  const close = bars.at(-1);
  if (candles.length > 0 && candles.at(-1).t >= close.t) return;
  candles = bars;
  $("price").textContent = amount(close.close);
  $("close-time").textContent = stamp(close.t);
  $("next").textContent = "下次收盘 "+stamp(close.t+step);
  renderChart();
}

async function pollDirection() {
  const at = generation, selected = venue, now = clock();
  const slot = Math.floor(now/step)*step;
  if (directionJob === at || !active() || !ledger) return;
  const existing = ledger.find(selected,slot);
  if (existing || pendingDirection?.t === slot) {
    const hasStopped = existing && withdrawn(existing);
    if (hasStopped) forecastFault = "本根已撤回 · "+hasStopped.reason+"。等待下一根重新判断。";
    const needsRestore = existing && !shownDirection && !hasStopped;
    if (needsRestore && !quoteFault && !requireQuote && fresh(quoteNow,selected,now,slot)) {
      shownDirection = existing;
      inspectLive(existing);
    }
    nextDirection = needsRestore && !shownDirection ? now+500 : slot+step+1000;
    return;
  }
  if (now >= slot+issueWindow) {
    nextDirection = slot+step+1000;
    forecastFault = "本根已过 90 秒登记窗口，等待下一根。";
    return;
  }
  if (now < slot+1000) {
    nextDirection = slot+1000;
    return;
  }
  directionJob = at;
  try {
    const [read,m,independent,local] = await Promise.all([
      directionMarket(selected), memo(models,selected,()=>loadDirection(selected)),
      memo(d6Models,selected,()=>loadD6(selected)),
      memo(localModels,selected,()=>loadLocal(selected)),
    ]);
    if (at !== generation || !active()) return;
    const prediction = direction(selected,read.bars,read.asOf,m);
    if (prediction.t !== slot || clock() >= slot+issueWindow) throw Error("收盘数据未在本根时限内就绪。");
    prediction.d6 = predictD6(selected,read.bars,read.asOf,independent);
    prediction.local = predictLocal(selected,read.bars,read.asOf,local);
    prediction.context = contextFor(read.bars);
    prediction.c1Window=read;
    prediction.hourSide = Math.sign(read.bars.at(-1).close-read.bars.at(-13).close);
    chartSnapshot(read.bars);
    forecastFault = "";
    pendingDirection = prediction;
    nextDirection = slot+step+1000;
    await tryAdmit();
  } catch (error) {
    if (at === generation) {
      forecastFault = error.message || "方向暂不可核验。";
      nextDirection = Math.min(clock()+2500,slot+issueWindow);
    }
  } finally {
    if (directionJob === at) directionJob = null;
    if (at === generation) drawDirections();
  }
}

async function tryAdmit() {
  const prediction = pendingDirection;
  const at = generation;
  if (admitJob === at || !prediction || !ledger || !active()) return;
  if (clock() >= prediction.t+issueWindow && !ledger.find(venue,prediction.t)) {
    pendingDirection = null;
    forecastFault = "错过收盘后 90 秒的登记窗口，等待下一根。";
    drawDirections();
    return;
  }
  syncDirectionDock();
  if (!directionsInView() && !ledger.find(venue,prediction.t)) {
    forecastFault = "方向还未完整进入可见区。";
    nextAdmit = clock()+500;
    return;
  }
  if (!fresh(quoteNow,venue,clock(),prediction.t) || requireQuote || quoteFault) {
    nextAdmit = clock()+500;
    void pollQuote();
    return;
  }
  admitJob = at;
  try {
    await admit(prediction,at);
    if (at === generation && ledger.find(venue,prediction.t)) pendingDirection = null;
  } catch (error) {
    if (at === generation) forecastFault = error.message || "暂缺方向起点成交。";
  } finally {
    if (admitJob === at) admitJob = null;
    if (at === generation) nextAdmit = clock()+1100;
  }
}

async function updateEntry(selected,read,at) {
  try {
    const m = await entryModel(selected);
    // Keep the heavier entry scan out of the two direction receipt frames.
    if (shownDirection?.painted) await shownDirection.painted;
    if (at !== generation || !active()) return;
    let next = latest(selected,read.bars,read.asOf,m);
    if (at !== generation || !active() || clock() >= next.valid_before) return;
    next = plansForVenue().find(r=>r.signal.t === next.t)?.signal || next;
    signal = next;
    if (!next.side || !ledger) return;
    pathPending = true;
    drawPlans();
    const q = await quote(selected);
    if (at !== generation || !active() || clock() >= next.valid_before) return;
    acceptQuote(q);
    const path = await planPath(selected,next,fetch,q);
    await serialize("plan/"+selected+"/"+next.t,()=>{
      if (at !== generation || !active() || clock() >= next.valid_before) return;
      const record = ledger.plan(next,clock());
      planRows.delete(selected);
      signal = record.signal;
      if (path.stopTouched) updatePlan(record,openingStates,{status:"wait_stop",pathTrade:path});
      pathPending = false;
    });
  } catch (error) {
    if (at === generation) entryFault = error.message || "暂缺等待期价格证据。";
  }
}

async function refresh() {
  const at = generation, selected = venue;
  if (marketJob === at || !active()) return;
  marketJob = at;
  $("refresh").disabled = true;
  accountForVenue();
  status("核验 "+(selected==="okx"?"OKX":"币安")+" 闭合行情");
  try {
    const read = await market(selected);
    if (at !== generation || !active()) return;
    const close = read.bars.at(-1);
    fullRead=read; nextFocus=0;
    chartSnapshot(read.bars);
    status("闭合行情已核验 · "+stamp(close.t), "ready");
    nextMarket = close.t+step+2800;
    entryFault = "";
    await updateEntry(selected,read,at);
    if (at !== generation || !active()) return;
    const entryRetry = !signal || (!!signal.side && pathPending);
    if (entryRetry && clock() < close.t+step) {
      nextMarket = Math.min(nextMarket,clock()+6500);
    }
    draw();
    drawAudit();
  } catch (error) {
    if (at !== generation) return;
    signal = null;
    status("条件行情暂缺 · "+(error.message || "闭合行情暂不可用"), "error");
    nextMarket = clock()+10000;
    draw();
  } finally {
    if (marketJob === at) marketJob = null;
    if (at === generation) $("refresh").disabled = false;
  }
}

async function pollQuote() {
  const at = generation, started = clock();
  if (quoteJob === at || !active()) return;
  quoteJob = at;
  try {
    const q = await quote(venue);
    if (at === generation && active()) acceptQuote(q);
  } catch (error) {
    if (at === generation && (!fresh(quoteNow,venue,clock()) || requireQuote)) {
      quoteFault = error.message || "行情连接中断";
      requireQuote = false;
    }
  } finally {
    if (quoteJob === at) quoteJob = null;
    if (at === generation) {
      nextQuote = Math.max(clock()+100,started+1700);
      draw();
      if (pendingDirection && !quoteFault && !requireQuote &&
          fresh(quoteNow,venue,clock(),pendingDirection.t)) void tryAdmit();
    }
  }
}

async function trackPlan(record) {
  const at=generation;
  const p = record.signal.plan, selected = record.signal.venue, now = clock();
  if(studyPlan(record)&&openingStates.includes(record.status)&&
    focusStopped(ledger.find(selected,record.signal.t))) {
    updatePlan(record,openingStates,{status:"guard_withdrawn"});
    return true;
  }
  if (openingStates.includes(record.status)) {
    if (now > p.entry_open_ms+grace) {
      updatePlan(record,openingStates,{status:"opening_window_elapsed"});
    } else if (now >= p.entry_open_ms) {
      try {
        const result = await opening(selected,record.signal);
        if(at!==generation||selected!==venue||!active()) return false;
        if(studyPlan(record)&&focusStopped(ledger.find(selected,record.signal.t))) {
          updatePlan(record,openingStates,{status:"guard_withdrawn"});
        } else if (clock() <= p.entry_open_ms+grace && result.status !== "pending_open") {
          updatePlan(record,openingStates,{status:result.status,openTrade:result.open_trade,
            ...(studyPlan(record)&&{candleOpen:result.candle_open,checkedAt:result.checked_ms})});
        }
      } catch {
        updatePlan(record,openingStates,{status:"awaiting_open_evidence"});
      }
    } else {
      if (!fresh(quoteNow,selected,now,p.wait_start) || requireQuote || quoteFault) return false;
      if (p.side*(quoteNow.price-p.stop) <= 0) {
        updatePlan(record,openingStates,{status:"wait_stop",pathTrade:quoteNow});
        return true;
      }
      try {
        const path = await planPath(selected,record.signal,fetch,quoteNow);
        if(at!==generation||!active()) return false;
        if(studyPlan(record)) checkReceipt(record,path,at);
        if (path.stopTouched||path.guardTouched) updatePlan(record,openingStates,
          {status:path.stopTouched?"wait_stop":"guard_touch",pathTrade:path});
      } catch {
        return false;
      }
    }
  } else if (record.status === "entry_confirmed") {
    if (now >= p.deadline_ms) {
      try {
        const end = await settlement(selected,p.deadline_ms);
        if (end) updatePlan(record,["entry_confirmed"],{status:"path_unverified",endTrade:end});
        else if (clock()>p.deadline_ms+grace) updatePlan(record,["entry_confirmed"],{status:"end_unverified"});
      } catch {
        if (clock()>p.deadline_ms+grace) updatePlan(record,["entry_confirmed"],{status:"end_unverified"});
      }
    } else if (fresh(quoteNow,selected,now,p.entry_open_ms) &&
               quoteNow.trade_id >= record.openTrade?.trade_id) {
      const stop = p.side*(quoteNow.price-p.stop) <= 0;
      const target = record.openTrade.price*(1+p.side*p.target_move_bp/10000);
      if (stop || p.side*(quoteNow.price-target) >= 0) {
        updatePlan(record,["entry_confirmed"],{
          status:stop ? "observed_stop" : "observed_target",pathTrade:quoteNow,
        });
      }
    }
  }
  return true;
}

async function pollPlans() {
  if (!ledger || planBusy || !active()) return;
  const at = generation;
  const pending = allPlans().filter(r=>openingStates.includes(r.status) || r.status==="entry_confirmed")
    .sort((a,b)=>Number(openingStates.includes(b.status))-Number(openingStates.includes(a.status)));
  if (!pending.length) { nextPlan = clock()+1200; return; }
  planBusy = true;
  try {
    for (const record of pending) {
      if (at !== generation || !active()) break;
      const verified = await trackPlan(record);
      if(at===generation&&studyPlan(record)&&!verified) checkReceipt(record,null,at);
      if(at===generation&&!studyPlan(record)&&signal?.t===record.signal.t) pathPending=!verified;
    }
  } finally {
    planBusy = false;
    if (at === generation) { nextPlan = clock()+1800; drawPlans(); drawDirections(); }
  }
}

async function pollAnswers() {
  if (!ledger || auditBusy || !active()) return;
  const checkedLedger = ledger, now = clock();
  const due = ["okx","bn"].flatMap(key=>checkedLedger.issues(key)).flatMap(issue =>
    issue.calls.filter(call=>now >= call.due+1000 && !checkedLedger.answer(issue,call))
      .map(call=>({issue,call,key:issue.id+"/"+call.minutes})),
  ).filter(row=>now >= (retry.get(row.key)?.at || 0))
    .sort((a,b)=>b.call.due-a.call.due).slice(0,6);
  if (!due.length) { nextAudit = now+1300; return; }
  auditBusy = true;
  try {
    await Promise.all(due.map(async ({issue,call,key}) => {
      if (!active()) return;
      try {
        const end = await settlement(issue.venue,call.due);
        if (end && active()) await serialize("end/"+key,()=>{
          if (!active()) return;
          try { checkedLedger.settle(issue,call,end,clock()); }
          catch { ledgerFault = "已取到到期成交，校验或本机保存失败，请检查存储空间。"; }
        });
      } catch {
        // An answer requires the two adjacent trades.
      } finally {
        const count = (retry.get(key)?.count || 0)+1;
        const delay = now > call.due+grace ? Math.min(7200000,60000*2**Math.min(count-1,7)) : 3000;
        retry.set(key,{count,at:clock()+delay});
      }
    }));
  } finally {
    auditBusy = false;
    nextAudit = clock()+1000;
    drawAudit();
  }
}

function switchVenue(selected) {
  if (venue === selected) return;
  venue = selected;
  generation++;
  for (const button of document.querySelectorAll("[data-venue]")) {
    button.setAttribute("aria-pressed",button.dataset.venue === selected);
  }
  $("instrument").textContent = selected==="okx"?"BTC-USDT-SWAP · OKX 永续":"BTCUSDT · 币安永续";
  $("dock-venue").textContent = selected==="okx"?"OKX":"币安";
  candles = []; signal = null; shownDirection = null; quoteNow = null; pathPending = false;
  fullRead=null; focusDecision=null; focusProof=null; focusChecking=false; focusFault=""; nextFocus=nextPrime=0;
  pendingDirection = null;
  requireQuote = false;
  forecastFault = ""; quoteFault = ""; entryFault = "";
  nextMarket = nextDirection = nextQuote = nextAudit = nextPlan = nextAdmit = 0;
  $("price").textContent = $("close-time").textContent = "—";
  $("next").textContent = "等待交易所时钟";
  accountForVenue();
  renderChart();
  draw();
  drawAudit();
  tick();
}

for (const button of document.querySelectorAll("[data-venue]")) {
  button.onclick = () => switchVenue(button.dataset.venue);
}
for (const button of document.querySelectorAll("[data-hours]")) {
  button.setAttribute("aria-pressed",Number(button.dataset.hours)===hours);
  button.onclick = () => {
    hours = Number(button.dataset.hours);
    for (const candidate of document.querySelectorAll("[data-hours]")) {
      candidate.setAttribute("aria-pressed",candidate===button);
    }
    renderChart();
  };
}
$("refresh").onclick = () => { nextMarket = nextDirection = nextQuote = nextAdmit = 0; tick(); };
$("export").onclick = () => {
  if (!ledger) return;
  const items = ["okx","bn"].map(key=>{
    const issues = ledger.issues(key);
    return {venue:key,trackingFrom:ledger.start(key),stats:summarize(ledger,key,clock()),
      confidence:{version:"V23-C1",stats:c1Summary(ledger,key,clock()),plans:focusPlans(key)},
      plans:ledger.plans(key),issues:issues.map(issue => ({...issue,
        withdrawal:ledger.withdrawal(issue),
        callWithdrawals:issue.calls.map(call=>ledger.callWithdrawal(issue,call)),
        outcomes:issue.calls.map((call,i)=>{
          const end = ledger.answer(issue,call);
          if (!end || !issue.guard) return end;
          return {...end,d1Correct:end.correct,
            shownCorrect:call.shown ? end.actual===call.shown : null,
            d6Correct:end.actual!==0 && Math.sign(issue.guard.d6.scores[i])===end.actual,
            localCorrect:issue.guard.local ?
              end.actual!==0 && Math.sign(issue.guard.local.scores[i])===end.actual : null};
        }),
      }))};
  });
  const payload = {schema:2,displayPolicy:"V23-G2",exportedAt:clock(),clock:"Browser UTC with exchange clock check; first visible frame receipt",
    markets:items};
  const blob = new Blob([JSON.stringify(payload,null,2)],{type:"application/json"});
  const href = URL.createObjectURL(blob), a = document.createElement("a");
  a.href = href; a.download = "V23-forward-"+new Date().toISOString().slice(0,10)+".json";
  a.click();
  setTimeout(()=>URL.revokeObjectURL(href),1000);
};
let viewFramePending = false;
function onViewChange() {
  if (viewFramePending || !active()) return;
  viewFramePending = true;
  requestAnimationFrame(()=>{
    viewFramePending = false;
    syncDirectionDock();
    drawDirections();
    if (pendingDirection && directionsInView()) void tryAdmit();
  });
}
window.addEventListener("resize",()=>{renderChart();onViewChange();});
window.addEventListener("scroll",onViewChange,{passive:true});
window.visualViewport?.addEventListener("resize",onViewChange);
window.visualViewport?.addEventListener("scroll",onViewChange);
window.addEventListener("online",()=>{
  nextMarket = nextDirection = nextQuote = nextAdmit = 0;
  tick();
});
window.addEventListener("storage",()=>{
  planRows.clear(); c1Rows.clear(); focusProof=null; nextPlan=0;
  nextAudit = 0;
  if (shownDirection?.id && ledger?.withdrawal(shownDirection)) {
    shownDirection = null;
    forecastFault = "本根已撤回，等待下一根重新判断。";
  }
  draw();
  drawAudit();
});
document.addEventListener("visibilitychange",()=>{
  if (active()) {
    nextMarket = nextDirection = nextQuote = nextAudit = nextPlan = nextAdmit = 0;
    tick();
  } else {
    generation++;
    focusProof=null; focusChecking=false;
    pendingDirection = null;
    if (shownDirection && !shownDirection.firstVisibleAt) shownDirection = null;
    requireQuote = true;
    syncDirectionDock();
    drawQuote();
    drawDirections();
    drawPlans();
  }
});
function tick() {
  if (!active()) return;
  const now = clock();
  accountForVenue();
  if(now>=nextPrime) prime(venue);
  if (now >= nextQuote) void pollQuote();
  if (now >= nextDirection) void pollDirection();
  if (now >= nextMarket) void refresh();
  if (now >= nextPlan) void pollPlans();
  if (now >= nextAudit) void pollAnswers();
  if (now >= nextAdmit) void tryAdmit();
  if(now>=nextFocus) void evaluateFocus();
  draw();
  const auditFrame = Math.floor(now/3000);
  if (auditFrame !== tick.lastAudit) {
    drawAudit();
    tick.lastAudit = auditFrame;
  }
}
setInterval(tick,650);
tick();
