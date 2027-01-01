import {exchangeTime, market, directionMarket, opening, quote, priorQuotes, settlement, planPath} from "./market.mjs?v=watch1";
import {createAnswerQueue} from "./answers.mjs";
import {latest} from "./model.mjs";
import {loadDirection, direction} from "./direction.mjs";
import {loadD6, predictD6} from "./d6.mjs";
import {loadLocal, predictLocal} from "./local.mjs";
import {contextFor, guardLocal, invalidated} from "./guard.mjs";
import {createTracker} from "./trend.mjs?v=t9";
import {confidenceReference} from "./confidence-data.mjs?v=c1";
import {createLedger, fresh, summarize, horizons, step, issueWindow, grace} from "./ledger.mjs?v=risk1";
import {review} from "./review.mjs?v=timing1";
import {createStorage} from "./storage.mjs";
import {createPaperDesk} from "./paper-desk.mjs?v=risk1";
import {createTimingDesk} from "./timing-desk.mjs?v=timing1";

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
const shortClock = new Intl.DateTimeFormat("en-GB",{
  timeZone:"Asia/Shanghai",hourCycle:"h23",hour:"2-digit",minute:"2-digit",
}).format;
const amount = new Intl.NumberFormat("en-US", {minimumFractionDigits:1, maximumFractionDigits:2}).format;
const reasons = {below_or_tie:"未达到门槛或多空评分并列", cooldown:"同所预警仍在冷却期",
  quota:"已用完当日提醒额度", sent:"提前方向与入场路径达到冻结门槛"};
const outcomes = {pending_open:"等候开盘核验", awaiting_open_evidence:"暂缺开盘首笔成交证据",
  opening_window_elapsed:"错过开盘核验窗口", entry_confirmed:"开盘满足模拟入场，追踪至到期",
  wait_stop:"已撤回 · 等待期触及失效价", open_stop:"已撤回 · 开盘价已失效",
  deviation:"已撤回 · 开盘价超出价带",
  observed_stop:"已停止追踪 · 观察成交触及失效价", observed_target:"已结束追踪 · 观察成交触及目标价",
  path_unverified:"已到期 · 中途路径未完整核验", end_unverified:"已到期 · 暂缺到期成交",
};
const openingStates = ["pending_open","awaiting_open_evidence"];
const paperDesk = createPaperDesk({storage:()=>localStorage,byId:$,settlement,stamp});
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
const clock = (selected=venue) => exchangeTime(selected) ?? Date.now();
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
    blocked.set(key,{issue:issue.id,...(call && {minutes:call.minutes}),at,reason,trade});
    ledgerFault = "方向已在本页撤回，但本机存储失败。请导出并检查可用空间。";
  }
  invalidateAudit();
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
const answerQueue = createAnswerQueue(grace);
const planRows = new Map();
let structure = null;
let venue = "okx", generation = 0, hours = 4, candles = [], signal, shownDirection, quoteNow;
let nextMarket = 0, nextDirection = 0, nextQuote = 0, nextAudit = 0, nextPlan = 0, nextAdmit = 0, lastVenueStart;
let pendingDirection, pausedIssue, lastRecheck;
let marketJob, directionJob, admitJob, quoteJob, planBusy = false, pathPending = false;
let requireQuote = false;
let quotePage = null, quoteCheckedAt = null, feedKind = "";
let quoteBusy = false;
const quoteHolds = new Map();
function quoteHold(selected=venue) {
  const hold = quoteHolds.get(selected);
  return hold && hold.until>Date.now() ? hold : null;
}
const quoteDepth = () => shownDirection?.calls?.some(c=>c.shown) ||
  plansForVenue().some(r=>openingStates.includes(r.status)) ? 100 : 20;
let quoteFault = "", forecastFault = "", entryFault = "", ledgerFault = "", ledger, store;

let pendingAnswers = 0;
const timingDesk = createTimingDesk({byId:$, settlement, clock:exchangeTime, active,
  find:(key,bar)=>ledger?.find(key,bar)});

function accountForVenue() {
  if (!active() || lastVenueStart === venue) return;
  try {
    if (!ledger) {
      let tab = null;
      try { tab = sessionStorage; } catch { /* Tab backup unavailable. */ }
      store ??= createStorage(localStorage,tab,msg=>{ledgerFault = msg;});
      ledger = createLedger(store,()=>{ledgerFault = "发现损坏的浏览器记录，已排除。";});
    }
    const now = exchangeTime(venue);
    if (now !== null) {
      ledger.seenVenue(venue,now);
      lastVenueStart = venue;
      invalidateAudit();
      invalidateQueue();
    }
  } catch {
    lastVenueStart = venue;
    ledger = null;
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
  feedKind = kind;
  $("dot").className = kind==="ready" && !usableQuote(null,clock()) ? "error" : kind;
}

function plansForVenue() {
  if (!planRows.has(venue)) planRows.set(venue,ledger?.plans(venue) || []);
  return planRows.get(venue);
}

function updatePlan(record,expected,next) {
  if (!ledger) return false;
  try {
    if (ledger.updatePlan(record,expected,next)) {
      planRows.delete(record.signal.venue);
      return true;
    }
  } catch {
    ledgerFault = "条件计划状态写入失败。";
  }
  return false;
}

// Both cards must show the same first tick that crosses the G2 guard.
function directionStop(issue,side) {
  const threshold = issue.quote.price*(1-side*issue.guard.limitBp/10000);
  return side>0 ? Math.floor(threshold*10+1e-7)/10 : Math.ceil(threshold*10-1e-7)/10;
}

function assessStructure(selected, read) {
  if (read.venue !== selected) throw Error("价格结构与交易所不符");
  const bars = read.bars.slice(-289);
  const track = createTracker(selected);
  let event = null;
  for (const bar of bars) event = track({...bar,venue:selected},read.asOf);
  return {venue:selected,bar:bars.at(-1).t,event};
}

function structureFor(at) {
  return structure?.venue===venue && structure.bar===Math.floor(at/step)*step ? structure : null;
}

function currentStructure(at) {
  return structureFor(at)?.event;
}

function conflicts(side, event) {
  return Boolean(event && side*event.side<0);
}

function protect(guard,event) {
  if (!guard.shown.some(side=>conflicts(side,event))) return guard;
  return {...guard, protection:{...event, original:guard.shown.slice()},
    shown:guard.shown.map(side=>conflicts(side,event)?0:side),
    reasons:guard.reasons.map((reason,i)=>conflicts(guard.shown[i],event)?"conflict":reason)};
}

function structureNote(event) {
  const release = event.side<0?"达到或高于":"达到或低于";
  return (event.side<0?"反弹已回吐至少一半":"回调已收复至少一半")+"。"+
    shortClock(event.start)+" 确认 · 收盘"+release+" "+amount(event.pivot)+
    " USDT 解除 · 最迟 "+shortClock(event.end)+" 重评。";
}

function directionPreview(now) {
  const issue = shownDirection;
  if (!ledger || !issue?.id || issue.guard?.version!=="V23-G2" || issue.venue!==venue ||
      !issue.firstVisibleAt || issue.firstVisibleAt>now || now>=issue.bar+step) return null;
  if (!structureFor(now) && !issue.guard.protection) return {status:"paused"};
  const event = currentStructure(now) || issue.guard.protection;
  if (issue.calls.some(c=>conflicts(c.shown,event)) || issue.guard.protection) return {status:"conflict"};
  const given = issue.calls.filter(c=>c.shown);
  if (!given.length) return null;
  const live = withdrawn(issue) ? [] : given.filter(c=>!withdrawn(issue,c));
  if (!live.length) return {status:"withdrawn"};
  if (!usableQuote(issue,now)) return {status:"paused"};
  const side = live[0].shown;
  if (live.some(c=>c.shown!==side)) return {status:"split"};
  const stop = directionStop(issue,side);
  if (side*(quoteNow.price-stop)<=0) return {status:"paused"};
  // A read-only scenario has no opening time or fill. Its anchor is never
  // replaced by a later trade, even after a pause or page reload.
  const entry = issue.quote.price, startTicks = Math.round(entry*10);
  const move = startTicks-Math.round(stop*10);
  return {status:"preview",side,entry,stop,tp1:(startTicks+move)/10,tp2:(startTicks+2*move)/10,
    minutes:live.map(c=>c.minutes),reviewAt:shortClock(issue.bar+step)};
}

function drawPlans() {
  const now = clock(), recent = plansForVenue().at(-1);
  const conditionFresh = active() && signal?.venue===venue && signal.t<=now && now < signal.valid_before;
  const tracked = active() && recent?.signal.t===Math.floor(now/step)*step ? recent : null;
  const current = conditionFresh && tracked?.signal.t === signal.t ? tracked : null;
  const event = currentStructure(now);
  const outlook = directionPreview(now);
  const held = conditionFresh && conflicts(signal.side,event);
  const holdNote = event ? structureNote(event) : "当前方向与价格结构冲突，等下一根复核。";
  const canShowPlan = !held && current && openingStates.includes(current.status) &&
    now < current.signal.plan.entry_open_ms && usableQuote(null,now) && !pathPending;
  const tag = $("action");
  tag.className = "action watch";
  if (held) {
    tag.textContent = "方向冲突 · 暂缓";
    $("reason").textContent = holdNote;
  } else if (!conditionFresh) {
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
  const awaitingOpen = recent && openingStates.includes(recent.status) &&
    now >= recent.signal.plan.entry_open_ms && now <= recent.signal.plan.entry_open_ms+grace;
  const close = candles.at(-1);
  const reference = usableQuote(null,now) ? {price:quoteNow.price,t:quoteNow.t,label:"最新成交"} :
    close ? {price:close.close,t:close.t,label:"最近已确认收盘"} : null;
  // A failed refresh must not replace a pending or cancelled same-bar entry with a G2 preview.
  const cancelled = tracked && !openingStates.includes(tracked.status);
  paperDesk.render({venue,now,signal:conditionFresh ? signal : tracked?.signal,ready:canShowPlan,reference,
    outlook,cancelled,locked:awaitingOpen,hold:held || (!canShowPlan && outlook?.status==="conflict"),holdNote,
    note:awaitingOpen ? "正在核验下一根开盘首笔成交。" : cancelled ? outcomes[tracked.status] : $("reason").textContent});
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
  const now = exchangeTime(venue);
  const ok = active() && now !== null && !quoteFault && !requireQuote && fresh(quoteNow,venue,now);
  const label = venue==="bn" ? "币安" : "OKX";
  const limited = /HTTP (403|429|451)/.test(quoteFault);
  const left = Math.max(0,Math.ceil(((quoteHold()?.until||0)-Date.now())/1000));
  $("dot").className = !ok && (quoteFault || quoteNow || feedKind==="ready") ? "error" : feedKind;
  $("trade").textContent = ok ? amount(quoteNow.price) : "—";
  $("trade-price").hidden = !ok;
  $("trade-status").hidden = ok;
  $("trade-status").textContent = ok ? "" : !active() ? "已暂停" :
    limited ? (quoteFault.includes("429") ? "请求限流" : "访问受限") :
    navigator.onLine===false ? "网络已断开" :
    quoteNow ? "正在恢复逐笔" : quoteFault ? "尚未取得成交" : "正在连接"+label;
  $("trade-time").textContent = ok ? preciseDate.format(quoteNow.t) : "—";
  $("trade-time-row").hidden = !ok;
  $("trade-age").className = ok ? "ready" : "stale";
  $("trade-age").textContent = ok ? "价龄 "+((now-quoteNow.t)/1000).toFixed(1)+" 秒" :
    quoteFault || (now === null ? "正在校对交易所时间" :
      requireQuote ? "正在重新核验成交" : quoteNow ? "成交已过期" : "等待同所成交");
  $("trade-last").hidden = ok || !quoteNow;
  $("trade-last").textContent = !ok && quoteNow ?
    "上次核验 "+amount(quoteNow.price)+" USDT · "+preciseDate.format(quoteNow.t)+"（已停用）" : "";
  $("trade-help").hidden = ok || (!quoteNow && !quoteFault);
  $("trade-help").textContent = ok ? "" : limited ?
    (left ? left+" 秒后重试。":"正在重试。")+"只使用"+label+"永续逐笔。" :
    "逐笔恢复前暂停方向，不用收盘价代替。";
  $("trade-id").textContent = label+"永续 · "+(quoteNow ? "成交 #"+quoteNow.trade_id : "暂无已核成交");
  $("trade-received").textContent = quoteNow ? "接收 "+preciseDate.format(quoteNow.receivedAt)+
    (quoteNow.clock ? " · 校时往返 "+quoteNow.clock.roundTripMs+" 毫秒" : "") : "";
  $("trade-checked").textContent = quoteCheckedAt===null ? "等待同所校时" :
    "最近请求完成 "+preciseDate.format(quoteCheckedAt);
  $("trade-page").textContent = quotePage ? "本轮核对 "+quotePage.count+" 笔新鲜成交"+
    (quotePage.gap>0 ? " · 相邻刷新间有 "+quotePage.gap+" 个编号未覆盖" : "") : "";
  $("refresh").disabled = quoteBusy || left>0;
  return ok;
}

const rationale = {conflict:"方向冲突 · 暂缓",quote:"起价反向",trend:"走势冲突",split:"模型分歧",agree:"两版同向"};
const percent = (a,b) => b ? (100*a/b).toFixed(1)+"%" : "—";

function usableQuote(issue,now) {
  if (!active() || requireQuote || quoteFault || exchangeTime(venue) === null ||
      !fresh(quoteNow,venue,now,issue?.bar || 0)) return false;
  if (!issue?.quote) return true;
  // After a reload the ticker may briefly lag the original. Never approve a
  // direction using a trade older than its evidence or an inconsistent replay.
  const a = issue.quote, q = quoteNow;
  return q.trade_id===a.trade_id ? q.t===a.t && q.price===a.price :
    q.trade_id>a.trade_id && q.t>=a.t && (q.t>=issue.firstVisibleAt || !issue.firstVisibleAt);
}

function confidenceRate(hits,count) {
  return (100*hits/count).toFixed(1)+"%";
}

function drawConfidence(h, i, side) {
  const rate = $("confidence-"+h), detail = $("confidence-evidence-"+h);
  const format = row => confidenceRate(row.hits,row.n)+"（"+row.hits+" / "+row.n+"）";
  const source = side ? confidenceReference[venue]?.[h]?.[side] : null;
  const recent = source?.recent;
  const enough = recent && recent.n>=100 && recent.days>=10 &&
    Number.isFinite(recent.low) && Number.isFinite(recent.high);
  rate.hidden = !side;
  detail.hidden = !side;
  if (!side) {
    rate.textContent = "";
    detail.textContent = "";
    return;
  }
  if (!enough) {
    rate.textContent = "历史样本不足";
    detail.textContent = h+" 分钟"+directionName(side)+" · 样本不足";
    return;
  }
  const label = "历史 "+confidenceRate(recent.hits,recent.n);
  if (rate.textContent!==label) rate.textContent=label;
  const local = audit?.venue===venue ?
    audit.horizons[i].receipts.spaced[side>0?"long":"short"] : null;
  const live = local?.verified ?
    local.correct+" / "+local.verified+" 已判对"+(local.missing ? " · 缺测 "+local.missing : "") :
    "暂无已核验结果";
  const lower = confidenceRate(recent.low,1), upper = confidenceRate(recent.high,1);
  const reference = source["90d"];
  const text = h+" 分钟"+directionName(side)+" · 近期 "+format(recent)+
    "，95% 区间 "+lower+"–"+upper+"。90 天 "+format(reference)+"。"+
    "近期非重叠 "+recent.spacedHits+" / "+recent.spaced+"。本机 "+live+"。";
  if (detail.textContent!==text) detail.textContent=text;
}

function drawDirections(group = shownDirection) {
  const now = clock(), slot = Math.floor(now/step)*step;
  if (group?.bar !== slot) group = null;
  const event = currentStructure(now) || group?.guard?.protection;
  const structurePending = group?.guard && !group.guard.protection && !structureFor(now);
  const current = !structurePending && usableQuote(group,now);
  const stopped = group && withdrawn(group);
  const registered = Boolean(group?.firstVisibleAt);
  const late = !group && now>=slot+issueWindow;
  const seconds = Math.ceil((slot+step-now)/1000);
  const next = "下一根 "+shortClock(slot+step)+" · "+Math.floor(seconds/60)+
    ":"+String(seconds%60).padStart(2,"0");
  const quoteReason = quoteFault || (requireQuote ? "重连中" : quoteNow && !fresh(quoteNow,venue,now) ?
    "成交超过五秒" : "等待新成交");
  let idle, reason, note;
  if (!ledger) {
    idle = "未登记"; reason = "存储异常"; note = ledgerFault;
  } else if (late) {
    idle = "本根未发"; reason = "已过窗口"; note = "已过收盘后 90 秒登记窗口，下一根自动判断。";
  } else if (forecastFault) {
    idle = forecastFault.includes("损坏") ? "未登记" : "重试中";
    reason = idle==="未登记" ? "原件损坏" : "自动重试"; note = forecastFault;
  } else if (!current) {
    idle = quoteFault ? "重连中" : "取价中"; reason = "同所逐笔"; note = quoteReason+"，自动刷新。";
  } else {
    idle = "计算中"; reason = "确认收盘"; note = "正在核对本根已收盘行情与三个期限的模型。";
  }
  const cleared = [];
  let paused = false, held = false, hasConfidence = false;
  for (let i=0;i<horizons.length;i++) {
    const h = horizons[i], call = group?.calls[i];
    const revoked = call?.shown && withdrawn(group,call);
    const stoppedHere = call?.shown && (revoked || stopped);
    const original = group?.guard?.protection?.original[i] ?? call?.shown;
    const conflict = conflicts(original,event) && !stoppedHere;
    const side = current && !conflict && !stoppedHere && group?.guard ? call.shown : 0;
    let caption = idle, detail = reason;
    if (group && !group.guard) {
      caption = "旧版记录"; detail = "下根更新";
    } else if (group?.guard) {
      if (conflict) {
        caption = "暂缓"; detail = "原判"+directionName(original); held = true;
      } else if (!call.shown) {
        caption = "观望"; detail = rationale[group.guard.reasons[i]] || "未确认";
      } else if (stoppedHere) {
        caption = "已撤回"; detail = revoked ? "逆向触线" : "原件已撤";
        cleared.push(h);
      } else if (!current) {
        caption = "已暂停"; detail = structurePending ? "核对价格结构" : "刷新成交"; paused = true;
      } else {
        caption = directionName(side);
        detail = group.guard.local ?
          (side === call.direction && side === Math.sign(group.guard.d6.scores[i]) ? "模型同向" :
            side === call.direction ? "局部 + D1" : "局部 + D6") : "两版同向";
      }
    }
    drawConfidence(h,i,side);
    hasConfidence ||= Boolean(side);
    const limit = side ? (side>0?"≤ ":"≥ ")+amount(directionStop(group,side)) :
      revoked?.trade ? amount(revoked.trade.price)+" 撤" : "";
    for (const [prefix,value] of [["why-",detail],["limit-",limit],["dir-",caption],["dock-",caption]]) {
      const node = $(prefix+h);
      if (node.textContent !== value) node.textContent = value;
      if (prefix==="dir-" || prefix==="dock-") node.className = side===1 ? "up" : side===-1 ? "down" : "watch";
    }
  }
  $("confidence-empty").hidden = hasConfidence;
  $("dir-time").textContent = registered ? "首次可见 "+preciseDate.format(group.firstVisibleAt) :
    group ? "正在记录首显" : late ? "本根无首显记录" : "尚未登记";
  $("dir-base").textContent = group?.quote ? "起价 "+amount(group.quote.price)+" · #"+group.quote.trade_id : "";
  if (group && !group.guard) note = "本根按旧版登记，下一根启用新版。";
  else if (group?.guard) {
    const activeCount = group.guard.shown.filter(Boolean).length;
    const names = cleared.length ? cleared.join("、")+" 分钟已撤回。" : "";
    if (!activeCount) note = "三期均观望，已记录模型判断。"+(!current ? "报价刷新中。" : "下一根重新评估。");
    else if (stopped) note = names+stopped.reason+"。保留原始记录，下一根重新判断。";
    else if (cleared.length === activeCount) note = names+"触线后本根不恢复。";
    else if (structurePending) note = "正在核对本根价格结构。";
    else if (paused) note = names+quoteReason+"，暂时隐藏方向。新成交到达后自动检查撤回价。";
    else note = names+(lastRecheck===group.id && registered ? "已用新成交复核。" : "")+
      "触及上方界限即撤回（逆向 "+(group.guard.limitBp/100).toFixed(3)+"%）。";
  }
  if (event) note = (held ? "冲突方向已暂缓。同一次形态只计一组。 " : "")+structureNote(event);
  else if (group?.calls.filter(c=>c.shown).length>1)
    note += " 多个期限共享模型依据。";
  $("dir-note").textContent = ledgerFault || note;
  $("dir-note").className = held ? "dim risk-note" : "dim";
  $("dir-next").textContent = next;
  const dockText = ledgerFault || (held ? "方向冲突 · 暂缓 · "+shortClock(event.start)+" 形态" : structurePending ? "核对价格结构" : paused ? "成交暂缺 · 自动重连" : registered ?
    timeOfDay(group.firstVisibleAt)+" 首显 · 起价 "+amount(group.quote.price) :
    late ? "本根未登记 · "+shortClock(slot+step)+" 自动更新" :
    forecastFault || (group ? "正在登记" : note));
  if ($("dock-status").textContent !== dockText) $("dock-status").textContent = dockText;
  $("dock-status").className = ledgerFault || paused || held ? "warning" : "dim";
}

// Only refresh a completed snapshot when the ledger or a deadline changes.
let audit, sample = "all", selectedReceipt = null;
function invalidateAudit() { audit = null; }
function auditSnapshot(now) {
  if (audit && audit.venue === venue && now >= audit.at && now < audit.expires) return audit;
  let expires = (Math.floor((now-issueWindow)/step)+1)*step+issueWindow;
  const groups = ledger.issues(venue);
  const ends = new Map(), stops = new Map();
  const readStop = (issue,call) => {
    const key = issue.id+(call ? "/"+call.minutes : "");
    if (!stops.has(key)) stops.set(key,withdrawn(issue,call));
    return stops.get(key);
  };
  const source = {start:ledger.start, issues:()=>groups, withdrawal:readStop, callWithdrawal:readStop,
    answer:(issue,call)=>{
      const key = issue.id+"/"+call.minutes;
      if (!ends.has(key)) ends.set(key,ledger.answer(issue,call));
      if (!ends.get(key) && call.due+grace >= now) expires = Math.min(expires,call.due+grace+1);
      return ends.get(key);
    }};
  const history = summarize(source,venue,now);
  audit = {venue,at:now,expires,history,timingSource:{issues:groups,answer:source.answer},
    ...review(source,venue,now,{bySide:true})};
  return audit;
}

const directionName = side => side>0 ? "看涨" : side<0 ? "看跌" : "观望";
const timeOfDay = new Intl.DateTimeFormat("en-GB",{
  timeZone:"Asia/Shanghai",hourCycle:"h23",hour:"2-digit",minute:"2-digit",second:"2-digit",fractionalSecondDigits:3,
}).format;
function drawReceipt(rows) {
  const index = Math.max(0,rows.findIndex(r=>r.issue.id === selectedReceipt));
  if (!index) selectedReceipt = null;
  $("newer").disabled = !index;
  $("older").disabled = index+1 >= rows.length;
  $("position").textContent = rows.length ? (index+1)+" / "+rows.length : "0 组";
  $("receipt-body").hidden = !rows.length;
  $("recent-bias").hidden = !rows.length;
  if (!rows.length) {
    $("receipt").textContent = ledger ? "本浏览器暂无该市场的 G2 首显。请保持页面在前台，等待下一根五分钟收盘。" : "无法读取本机账本。";
    return;
  }
  $("bias-size").textContent = "最近 "+rows.length+" 组";
  for (const [i,h] of horizons.entries()) {
    const signs = rows.map(r=>r.calls[i].shown);
    const n = side => signs.filter(d=>d===side).length;
    $("bias-"+h).textContent = h+" 分 · 涨 "+n(1)+" / 跌 "+n(-1)+" / 观望 "+n(0);
  }
  const {issue,calls,withdrawal} = rows[index], q = issue.quote;
  $("receipt").textContent = (venue==="okx"?"OKX":"币安")+" · "+preciseDate.format(issue.firstVisibleAt)+
    " 首显 · 起价 "+amount(q.price)+" USDT";
  $("receipt-source").textContent = "起点成交 #"+q.trade_id+" · "+timeOfDay(q.t)+" 成交 · "+timeOfDay(q.receivedAt)+
    " 收到。最近 20 组按首显倒序，含观望与撤回。";
  for (const [i,c] of calls.entries()) {
    const h = c.minutes, t = c.end?.trade, actual = c.end?.actual;
    const hit = t && c.shown && c.shown === actual;
    const stop = c.shown && (c.withdrawal || withdrawal);
    const prior = issue.guard?.protection?.original[i];
    $("given-"+h).textContent = prior && !c.shown ? "暂缓 · 原判"+directionName(prior) : directionName(c.shown);
    $("given-"+h).className = c.shown>0 ? "up" : c.shown<0 ? "down" : "watch";
    $("verdict-"+h).textContent = !t ? c.state==="missing" ? "缺测" : "待核" :
      !c.shown ? "不计分" : hit ? "正确" : actual === 0 ? "持平计错" : "错误";
    $("verdict-"+h).className = !t || !c.shown ? "dim" : hit ? "up" : "down";
    $("ending-"+h).textContent = timeOfDay(c.due)+" 到期"+(t ? " · "+amount(t.price)+" · "+
      (actual>0?"涨":actual<0?"跌":"平")+" "+Math.abs((t.price/q.price-1)*100).toFixed(3)+"%" :
      c.state==="missing" ? " · 暂缺相邻成交" : "");
    $("revocation-"+h).textContent = stop ? timeOfDay(stop.at)+" 撤回 · "+stop.reason+
      (c.withdrawal ? " · "+amount(stop.trade.price)+" #"+stop.trade.trade_id : "") : "";
    $("votes-"+h).textContent = "局部 "+directionName(c.local)+" · D1 "+directionName(c.d1)+" · D6 "+directionName(c.d6)+
      (c.shown ? "" : " · "+(rationale[issue.guard.reasons[i]] || "未确认"));
    $("pair-"+h).textContent = t ? "前笔 #"+t.previous_trade_id+" "+timeOfDay(t.previous_t)+
      " → 首笔 #"+t.trade_id+" "+timeOfDay(t.t)+"。"+preciseDate.format(c.end.checkedAt)+" 核验。" :
      "须取得同所到期后 15 秒内的首笔和到期前的相邻成交。";
  }
}

let sideMinutes = 30;

function drawSides(data) {
  const rows = data?.horizons.find(row=>row.minutes === sideMinutes)?.receipts;
  const rate = row => row?.verified ? percent(row.correct,row.verified) : "—";
  const fraction = row => row?.verified ? row.correct+"/"+row.verified : "—";
  $("side-glance").textContent = sideMinutes+" 分 · 判对 / 已核　多 "+fraction(rows?.all.long)+"　空 "+fraction(rows?.all.short);
  for (const side of ["long","short"]) {
    for (const mode of ["all","spaced"]) {
      const row = rows?.[mode][side];
      const id = "side-"+side+"-"+mode;
      $(id).textContent = rate(row);
      $(id+"-n").textContent = row ? row.correct+" / "+row.verified : "—";
      $(id+"-d1").textContent = row?.verified ? row.d1+" / "+row.verified : "—";
      $(id+"-states").textContent = row ? row.pending+" / "+row.missing+" / "+row.withdrawn : "—";
      // Extreme outcomes for outstanding expired calls only. Future calls stay out.
      const due = row && row.verified+row.missing;
      $(id+"-range").textContent = row?.missing ?
        percent(row.correct,due)+"–"+percent(row.correct+row.missing,due) : "—";
    }
  }
  $("side-caption").textContent = !rows ? "本机记录不可用" :
    (venue === "bn" ? "币安" : "OKX")+" · "+sideMinutes+" 分钟 · 初次显示 "+
      (rows.all.long.issued+rows.all.short.issued)+" 次，间隔筛选后 "+
      (rows.spaced.long.issued+rows.spaced.short.issued)+" 次";
}

for (const minutes of horizons) {
  $("side-"+minutes).onclick = () => {
    sideMinutes = minutes;
    for (const h of horizons) $("side-"+h).setAttribute("aria-pressed",h===minutes);
    drawSides(ledger ? auditSnapshot(clock()) : null);
  };
}

function drawAudit() {
  const data = ledger ? auditSnapshot(clock()) : null;
  const n = data?.horizons[0].all.total || 0;
  $("sample-size").textContent = "本机共 "+n+" 组 G2";
  $("missed-30").textContent = data?.history[0].missed ?? "—";
  for (const [i,h] of horizons.entries()) {
    const all = data?.history[i], row = data?.horizons[i][sample];
    $("rate-"+h).textContent = row?.verified ? (100*row.correct/row.verified).toFixed(2)+"%" :
      row ? "待验证" : "—";
    for (const stat of ["correct","verified","pending","missing","skipped","withdrawn"]) {
      $(stat+"-"+h).textContent = row ? row[stat] : "—";
    }
    $("coverage-"+h).textContent = h+" 分 "+(row ? percent(row.issued,row.total) : "—");
    const diff = row ? row.correct-row.sameD1 : 0;
    $("delta-"+h).textContent = h+" 分 "+(row?.verified ? (diff>0?"+":"")+diff+" 次" : "—");
    $("delta-"+h).className = !row?.verified || !diff ? "" : diff>0 ? "up" : "down";
    $("baseline-"+h).textContent = h+" 分钟 · "+(row ? "判涨 "+row.upCalls+" · 判跌 "+row.downCalls : "—")+
      (row?.verified ? " · 同批 "+row.verified+" 组 · G2 对 "+row.correct+" · D1 对 "+row.sameD1+" · 固定涨 "+row.up+" · 固定跌 "+row.down+
        " · 顺上小时 "+row.trend+" · 逆上小时 "+row.fade : " · 待核验");
    $("all-"+h).textContent = row?.sample ?
      "含观望已核 "+row.sample+" 组 · D1 对 "+row.d1+" · D6 对 "+row.d6+" · 局部对 "+row.local+"/"+row.localN+" · 逆势对 "+row.fullFade+
      "。确认方向识别上涨 "+row.caughtUp+"/"+row.actualUp+"、下跌 "+row.caughtDown+"/"+row.actualDown+
      "。相比 D1 改对 "+row.changedRight+" 次，改错 "+row.changedWrong+" 次。观望拦下 "+row.blockedWrong+" 次错误，放弃 "+row.blockedRight+" 次正确判断。" : "";
    $("history-"+h).textContent = h+" 分钟 · "+(all ?
      "正确 "+all.correct+" / 已核 "+all.verified+" · 待核 "+all.pending+" · 缺测 "+all.missing : "—");
  }
  $("audit-note").textContent = ledgerFault || (sample==="all" ? "各组可能重叠" : "按期限分别选取不重叠样本")+
    " · 观望不算漏发 · 撤回仍计分 · 小样本仅供观察";
  $("export").disabled = !ledger;
  drawSides(data);
  drawReceipt(data?.recent ?? []);
  timingDesk.bind(venue,data?.timingSource,sample,exchangeTime(venue));
}

for (const mode of ["all","separate"]) {
  $("sample-"+mode).onclick = () => {
    sample = mode;
    for (const id of ["all","separate"]) $("sample-"+id).setAttribute("aria-pressed",id===sample);
    drawAudit();
  };
}
for (const [id,stepBy] of [["older",1],["newer",-1]]) {
  $(id).onclick = () => {
    const rows = audit?.recent || [];
    const index = Math.max(0,rows.findIndex(r=>r.issue.id===selectedReceipt));
    if (rows[index+stepBy]) selectedReceipt = rows[index+stepBy].issue.id;
    drawReceipt(rows);
  };
}

function draw() {
  syncDirectionDock();
  drawQuote();
  if (shownDirection && clock() >= shownDirection.bar+step) shownDirection = null;
  // Quote freshness controls temporary visibility only. A price stop is
  // permanent for the remainder of the bar. Never change an issued origin.
  if (shownDirection?.id && active() && !usableQuote(shownDirection,clock())) pausedIssue = shownDirection.id;
  inspectLive(shownDirection);
  drawDirections();
  drawPlans();
}

function acceptQuote(update) {
  const now = exchangeTime(venue);
  if (now===null || !fresh(update,venue,now)) return false;
  const prior = priorQuotes(update).filter(t=>fresh(t,venue,now));
  const before = quoteNow;
  if (before) {
    if (update.trade_id<before.trade_id || update.t<before.t) return false;
    const conflict = t => t.trade_id===before.trade_id ? t.t!==before.t || t.price!==before.price :
      t.trade_id<before.trade_id ? t.t>before.t : t.t<before.t;
    if (conflict(update) || prior.some(conflict)) {
      requireQuote = true;
      throw Error("逐笔记录冲突，等待重新核验");
    }
  }
  const changes = prior.filter(t=>!before || t.trade_id>before.trade_id);
  // Process actual ticks chronologically. A final rebound cannot cancel a
  // previously observed touch, including a touch during the first paint.
  for (const q of changes) acceptTrade(q);
  acceptTrade(update);
  if (quoteNow!==update) return false;
  const ticks=[...prior,update];
  if (fresh(before,venue,now) && before.trade_id+1===ticks[0].trade_id) ticks.unshift(before);
  timingDesk.receive(venue,ticks,now);
  quotePage = {count:1+prior.length,gap:before ?
    Math.max(0,update.trade_id-before.trade_id-changes.length-1) : null};
  return true;
}

function acceptTrade(update) {
  const now = exchangeTime(venue);
  if (now === null || !fresh(update,venue,now)) return;
  if (!quoteNow || (update.trade_id >= quoteNow.trade_id && update.t >= quoteNow.t)) {
    if (update.trade_id === quoteNow?.trade_id && (update.t !== quoteNow.t || update.price !== quoteNow.price)) return;
    if (shownDirection?.painted && !shownDirection.id &&
        update.trade_id>shownDirection.quote.trade_id &&
        shownDirection.guard.shown.some(side=>side &&
          side*(update.price/shownDirection.quote.price-1)*10000 <= -shownDirection.guard.limitBp+1e-8))
      shownDirection.crossed = true;
    quoteNow = update;
    quoteFault = "";
    requireQuote = false;
    accountForVenue();
    // The first trade on reload can cross a stop before the next scheduled tick.
    const slot = Math.floor(clock()/step)*step;
    if (ledger && shownDirection?.bar !== slot) {
      const item = ledger.find(venue,slot);
      if (item) {
        shownDirection = item;
        forecastFault = "";
      }
    }
    inspectLive(shownDirection);
    if (pausedIssue && pausedIssue===shownDirection?.id && usableQuote(shownDirection,clock())) {
      lastRecheck = pausedIssue;
      pausedIssue = null;
    }
    for (const record of plansForVenue()) {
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
    if (!old && ledger.hasIssue(prediction.venue,prediction.t)) {
      pendingDirection = null;
      nextDirection = prediction.t+step;
      forecastFault = "本根原件损坏，停止重复登记。";
      return;
    }
    if (old) {
      shownDirection = old;
      forecastFault = "";
      inspectLive(old);
      drawDirections();
      drawPlans();
      return;
    }
    syncDirectionDock();
    if (!directionsInView()) return;
    const startQuote = quoteNow;
    if (clock() >= prediction.t+issueWindow || !usableQuote({bar:prediction.t},clock())) {
      forecastFault = "未取得登记窗口内的同所新成交。";
      drawDirections();
      return;
    }
    // The second foreground animation frame records a browser paint receipt.
    const guard = protect({...guardLocal(prediction,startQuote),context:prediction.context},
      prediction.structure.event);
    const provisional = {bar:prediction.t,quote:startQuote,guard,
      calls:horizons.map((minutes,i)=>({minutes,direction:prediction.directions[i],shown:guard.shown[i],agreement:prediction.agreement[i]}))};
    shownDirection = provisional;
    forecastFault = "";
    drawQuote();
    drawDirections();
    provisional.painted = visibleFrame();
    if (await provisional.painted && at === generation) {
      try {
        const seenAt = exchangeTime(prediction.venue);
        if (seenAt === null || shownDirection !== provisional || quoteFault || requireQuote)
          throw Error("显示前成交证据失效。");
        if (provisional.crossed || (quoteNow.trade_id !== startQuote.trade_id && guard.shown.some(side=>
            side && side*(quoteNow.price/startQuote.price-1)*10000 <= -guard.limitBp+1e-8)))
          throw Error("首显前价格已反向触线，重新核对起点。");
        shownDirection = ledger.issue({...prediction,guard,timingVersion:1},startQuote,seenAt);
        invalidateQueue(shownDirection);
        invalidateAudit();
        inspectLive(shownDirection);
        forecastFault = "";
      } catch (error) {
        shownDirection = null;
        forecastFault = error.message || "首显登记失败。";
      }
    } else if (shownDirection === provisional) {
      shownDirection = null;
    }
    if (at === generation) { drawDirections(); drawPlans(); drawAudit(); }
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
  if (shownDirection && shownDirection.bar !== slot) shownDirection = null;
  const existing = ledger.find(selected,slot);
  if (!existing && ledger.hasIssue(selected,slot)) {
    pendingDirection = null;
    nextDirection = slot+step;
    forecastFault = "本根原件损坏，停止重复登记。";
    return;
  }
  if (existing || pendingDirection?.t === slot) {
    if (existing) {
      shownDirection = existing;
      forecastFault = "";
      inspectLive(existing);
    }
    nextDirection = slot+step+1000;
    if (existing?.guard && !existing.guard.protection && !structureFor(now)) {
      directionJob = at;
      try {
        const read = await directionMarket(selected);
        if (at!==generation || !active()) return;
        if (read.bars.at(-1).t!==slot) throw Error("等待本根收盘");
        structure = assessStructure(selected,read);
      } catch {
        if (at===generation) nextDirection = Math.min(clock()+4500,slot+step+1000);
      } finally {
        if (directionJob===at) directionJob = null;
        if (at===generation) { drawDirections(); drawPlans(); }
      }
    }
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
    prediction.structure = assessStructure(selected,read);
    structure = prediction.structure;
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
    if (at === generation) { drawDirections(); drawPlans(); }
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
  if (!usableQuote({bar:prediction.t},clock())) {
    nextAdmit = clock()+500;
    if (clock() >= nextQuote) void pollQuote();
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
    if (!next.side || !ledger || conflicts(next.side,currentStructure(clock()))) {
      pathPending = false;
      return;
    }
    pathPending = true;
    drawPlans();
    if (quoteHold(selected)) return;
    const q = await quote(selected,fetch,100);
    if (at !== generation || !active() || clock() >= next.valid_before || quoteHold(selected)) return;
    if (!acceptQuote(q)) throw Error("入场逐笔已过期或倒退");
    const path = await planPath(selected,next,fetch,q);
    await serialize("plan/"+selected+"/"+next.t,()=>{
      if (at !== generation || !active() || clock() >= next.valid_before) return;
      if (conflicts(next.side,currentStructure(clock()))) {
        pathPending = false;
        return;
      }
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
  accountForVenue();
  status("核验 "+(selected==="okx"?"OKX":"币安")+" 闭合行情");
  try {
    const read = await market(selected);
    if (at !== generation || !active()) return;
    const close = read.bars.at(-1);
    structure = assessStructure(selected,read);
    chartSnapshot(read.bars);
    paperDesk.observe(selected,read.bars);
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
  }
}

async function pollQuote() {
  const at = generation, started = Date.now();
  if (quoteJob === at || !active() || quoteHold()) return;
  quoteJob = at;
  quoteBusy = true;
  try {
    const q = await quote(venue,fetch,quoteDepth());
    if (at === generation && active() && !acceptQuote(q) && !usableQuote(null,clock()))
      throw Error("成交已失效或编号倒退，正在重试");
  } catch (error) {
    const message = error.message || "行情连接中断";
    if (at === generation && (/HTTP (403|429|451)/.test(message) || !usableQuote(null,clock()))) {
      quoteFault = message.includes("HTTP 451") ? "当前网络无法访问该交易所（HTTP 451）" :
        message.includes("HTTP 403") ? "交易所拒绝了访问（HTTP 403）" :
        message.includes("HTTP 429") ? "交易所正在限流（HTTP 429）" :
        error.name === "AbortError" ? "逐笔请求超时，正在重试" :
        error.name === "TypeError" ? "逐笔连接失败，正在重试" : message;
      if (/HTTP (403|429|451)/.test(quoteFault))
        quoteHolds.set(venue,{until:Date.now()+(message.includes("429") ? 60000 : 120000),reason:quoteFault});
      requireQuote = false;
    }
  } finally {
    if (quoteJob === at) quoteJob = null;
    if (at === generation) {
      quoteBusy = false;
      quoteCheckedAt = exchangeTime(venue);
      // Leave time for another round trip before the 5 s cutoff. A slow
      // response alone must not consume the remaining quote lifetime.
      const now = clock();
      const earliest = now+Math.max(100,800-(Date.now()-started));
      const paced = now+Math.max(100,1600-(Date.now()-started));
      const retryAt = quoteNow && usableQuote(null,now) ? quoteNow.t+3000 : now+700;
      const hold = quoteHold();
      nextQuote = hold ? now+Math.max(100,hold.until-Date.now()) :
        Math.max(earliest,Math.min(paced,retryAt));
      draw();
      if (pendingDirection && !quoteFault && !requireQuote &&
          fresh(quoteNow,venue,clock(),pendingDirection.t)) void tryAdmit();
    }
  }
}

async function trackPlan(record) {
  const p = record.signal.plan, selected = record.signal.venue, now = clock();
  if (openingStates.includes(record.status)) {
    if (now > p.entry_open_ms+grace) {
      updatePlan(record,openingStates,{status:"opening_window_elapsed"});
    } else if (now >= p.entry_open_ms) {
      try {
        const result = await opening(selected,record.signal);
        if (result.status !== "pending_open") {
          await serialize("plan/"+selected+"/"+record.signal.t,()=>{
            if (!active() || selected !== venue || clock(selected)>p.entry_open_ms+grace) return;
            const saved = updatePlan(record,openingStates,{status:result.status,openTrade:result.open_trade});
            if (saved && result.status==="entry_confirmed") paperDesk.add(record.signal,result.open_trade);
          });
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
        if (path.stopTouched) updatePlan(record,openingStates,{status:"wait_stop",pathTrade:path});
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
  const pending = plansForVenue().filter(r=>openingStates.includes(r.status) || r.status==="entry_confirmed")
    .sort((a,b)=>Number(openingStates.includes(b.status))-Number(openingStates.includes(a.status)));
  if (!pending.length) { nextPlan = clock()+1200; return; }
  planBusy = true;
  try {
    for (const record of pending) {
      if (at !== generation || !active()) break;
      const verified = await trackPlan(record);
      if (at === generation && signal?.t === record.signal.t) pathPending = !verified;
    }
  } finally {
    planBusy = false;
    if (at === generation) { nextPlan = clock()+1800; drawPlans(); }
  }
}

function invalidateQueue(issue) {
  answerQueue.invalidate(issue);
  nextAudit = 0;
}

async function pollAnswers() {
  if (!ledger || !active()) return;
  const checkedLedger = ledger;
  const {jobs,next} = answerQueue.take(checkedLedger,clock());
  nextAudit = next;
  let changed = false;
  pendingAnswers += jobs.length;
  await Promise.all(jobs.map(async job => {
    const {issue,call,key} = job;
    let done = false;
    try {
      const end = await settlement(issue.venue,call.due);
      if (end && active()) await serialize("end/"+key,()=>{
        if (!active()) return;
        try {
          // A reset or a second tab must not create an orphan outcome.
          const saved = checkedLedger.find(issue.venue,issue.bar);
          if (saved?.firstVisibleAt === issue.firstVisibleAt) {
            if (!checkedLedger.answer(issue,call)) checkedLedger.settle(issue,call,end,clock(issue.venue));
          }
          done = true;
        } catch {
          ledgerFault = "已取到到期成交，校验或本机保存失败，请检查存储空间。";
        }
        changed = true;
        invalidateAudit();
      });
    } catch {
      // Retry when adjacent trades or the write lock are unavailable.
    } finally {
      pendingAnswers--;
      answerQueue.finish(job,clock(),done,!active());
      // Release capacity without waiting for other jobs or delaying an earlier deadline.
      nextAudit = Math.min(nextAudit,clock()+1000);
    }
  }));
  if (changed && active()) drawAudit();
}

function switchVenue(selected) {
  if (venue === selected) return;
  venue = selected;
  selectedReceipt = pausedIssue = lastRecheck = null;
  quotePage = quoteCheckedAt = null;
  quoteBusy = false;
  feedKind = "";
  generation++;
  for (const button of document.querySelectorAll("[data-venue]")) {
    button.setAttribute("aria-pressed",button.dataset.venue === selected);
  }
  $("instrument").textContent = selected==="okx"?"BTC-USDT-SWAP · OKX 永续":"BTCUSDT · 币安永续";
  $("dock-venue").textContent = selected==="okx"?"OKX":"币安";
  structure = null;
  candles = []; signal = null; shownDirection = null; quoteNow = null; pathPending = false;
  pendingDirection = null;
  requireQuote = false;
  forecastFault = ""; quoteFault = ""; entryFault = "";
  if (quoteHold()) quoteFault = quoteHolds.get(venue).reason;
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
  const exportedAt = clock();
  const items = ["okx","bn"].map(key=>{
    const issues = ledger.issues(key);
    return {venue:key,trackingFrom:ledger.start(key),stats:summarize(ledger,key,exportedAt),
      g2:review(ledger,key,exportedAt).horizons,
      timing:timingDesk.exportTiming(key,issues,ledger.answer,exchangeTime(key)??exportedAt),
      plans:ledger.plans(key),paper:paperDesk.exportRows(key),issues:issues.map(issue => ({...issue,
        withdrawal:withdrawn(issue),
        callWithdrawals:issue.calls.map(call=>withdrawn(issue,call)),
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
  const payload = {schema:2,displayPolicy:"V23-G2",quotePolicy:"pause-until-fresh-v1",exportedAt,storage:store.status(),clock:"Exchange-calibrated browser UTC; first visible frame receipt",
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
function syncLedger() {
  store?.invalidate();
  paperDesk.sync();
  planRows.clear();
  invalidateAudit();
  invalidateQueue();
  nextDirection = 0;
  if (shownDirection?.id && !ledger?.find(venue,shownDirection.bar)) shownDirection = null;
}
window.addEventListener("storage",()=>{
  syncLedger();
  if (active()) draw(); // The next tick batches history changes. Stops apply immediately.
});
document.addEventListener("visibilitychange",()=>{
  if (active()) {
    // Frozen tabs can miss storage events. Rebuild the due queue before polling.
    syncLedger();
    nextMarket = nextDirection = nextQuote = nextAudit = nextPlan = nextAdmit = 0;
    tick();
  } else {
    generation++;
    pendingDirection = null;
    if (shownDirection && !shownDirection.firstVisibleAt) shownDirection = null;
    requireQuote = true;
    quoteBusy = false;
    syncDirectionDock();
    drawQuote();
    drawDirections();
    drawPlans();
  }
});
function tick() {
  if (!active()) return;
  const now = clock();
  const slot = Math.floor(now/step)*step;
  if (tick.slot !== slot) {
    tick.slot = slot;
    forecastFault = "";
    pausedIssue = lastRecheck = null;
    if (pendingDirection?.t !== slot) pendingDirection = null;
    nextDirection = 0;
  }
  accountForVenue();
  if (now >= nextQuote && !quoteHold()) void pollQuote();
  if (now >= nextDirection) void pollDirection();
  if (now >= nextMarket) void refresh();
  if (now >= nextPlan) void pollPlans();
  paperDesk.tick(venue,exchangeTime(venue));
  if (now >= nextAudit) void pollAnswers();
  if (now >= nextAdmit) void tryAdmit();
  draw();
  if (!audit || now >= audit.expires || now < audit.at || ledgerFault !== tick.lastFault) {
    drawAudit();
    tick.lastFault = ledgerFault;
  }
  // Optional lookups yield to current prices, primary settlement and first paint.
  const idle = !quoteBusy && !quoteHold() && !quoteFault && !requireQuote &&
    admitJob!==generation && directionJob!==generation && !pendingDirection &&
    !planBusy && !pendingAnswers && marketJob!==generation && now-slot>=3500 &&
    slot+step-now>2500 && fresh(quoteNow,venue,now);
  timingDesk.pulse(venue,exchangeTime(venue),idle);
}
setInterval(tick,650);
tick();
