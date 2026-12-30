import {market, directionMarket, opening, quote, settlement, planPath} from "./market.mjs";
import {latest} from "./model.mjs";
import {loadDirection, direction} from "./direction.mjs";
import {loadD5, predictD5, primaryModel, decision} from "./d5.mjs";
import {createLedger, fresh, summarize, horizons, step, issueWindow, grace} from "./ledger.mjs";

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
const outcomes = {pending_open:"等候开盘核验", awaiting_open_evidence:"暂缺开盘首笔成交证据",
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
const d5Models = new Map();

// Start the small optional file early. A late or failed load must not lose a D1 slot.
function prepareD5(key) {
  if (!d5Models.has(key)) {
    const state = {};
    d5Models.set(key,state);
    state.ready = loadD5(key).then(m=>{state.model=m;}).catch(()=>{d5Models.delete(key);});
  }
  return d5Models.get(key);
}
const retry = new Map();
const planRows = new Map();
let venue = "okx", generation = 0, hours = 4, candles = [], signal, shownDirection, quoteNow;
let nextMarket = 0, nextDirection = 0, nextQuote = 0, nextAudit = 0, nextPlan = 0, nextAdmit = 0, lastVenueStart;
let pendingDirection, pendingPaint;
let marketJob, directionJob, admitJob, quoteJob, planBusy = false, auditBusy = false, pathPending = false;
let requireQuote = false;
let quoteFault = "", forecastFault = "", entryFault = "", ledgerFault = "", ledger;

// In the single-file build the app's local fetch reads only entry weights.
// All exchange traffic (including the waiting bar) must use the public client.
const refused = new Map();
const exchangeFeed = key => async (url, options) => {
  if (refused.has(key)) throw Error(refused.get(key));
  let reply;
  try {
    reply = await globalThis.fetch(url, options);
  } catch (error) {
    if (error?.name === "TypeError") throw Error("浏览器未能读取公开行情，请检查网络。可先查看离线回放。");
    throw error;
  }
  if ([401,403,407,451].includes(reply.status)) {
    const label = key === "okx" ? "OKX" : "币安";
    refused.set(key,label+" 公开行情访问受限（HTTP "+reply.status+"），已停止该市场请求。可查看离线回放。");
  }
  if (refused.has(key)) throw Error(refused.get(key));
  return reply;
};

function accountForVenue() {
  if (!active() || lastVenueStart === venue) return;
  lastVenueStart = venue;
  prepareD5(venue);
  $("study-note").textContent = venue==="okx" ?
    "研究版 · OKX 20 小时前瞻中，D5 三个期限均落后。60 分钟 D1 命中 137/240，D5 命中 132/240。原站仍用 D1。" :
    "研究版 · 币安 180 日回放中，D1 三个期限均领先。20 小时前瞻仅覆盖 OKX。";
  $("selection-rule").textContent = venue==="okx" ?
    "OKX 由 D5 主判。只在 30、45 分钟标精选。近 11 天回放中，60 分钟筛选后命中率下降。若起止价都晚一分钟，45 分钟精选也低于全量（52.79% 对 53.74%）。" :
    "币安在较长回放里 D1 更准，沿用 D1 主判。三个期限都可标精选。";
  try {
    ledgerFault = "";
    ledger = createLedger(localStorage,()=>{ledgerFault = "发现损坏的浏览器记录，已排除。";});
    ledger.seenVenue(venue,clock());
  } catch {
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
  $("dot").className = kind;
}

function plansForVenue() {
  if (!planRows.has(venue)) planRows.set(venue,ledger?.plans(venue) || []);
  return planRows.get(venue);
}

function updatePlan(record,expected,next) {
  if (!ledger) return;
  try {
    if (ledger.updatePlan(record,expected,next)) planRows.delete(record.signal.venue);
  } catch {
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

function drawDirections(group = shownDirection) {
  const now = clock();
  const ok = active() && group && now < group.bar+step && fresh(quoteNow,venue,now) && !quoteFault && !requireQuote;
  const paired = ok && !!group.d5;
  const primary = ok && !paired ? "D1" : primaryModel(venue);
  const other = primary==="D1" ? "D5" : "D1";
  $("forecast-tag").textContent = ok && !paired ? "仅 D1" : primary+" 主判 · "+other+" 对照";
  $("dock-venue").textContent = (venue==="okx"?"OKX":"币安")+" · "+primary;
  for (let i=0;i<horizons.length;i++) {
    const call = ok ? group.calls[i] : null;
    const side = call?.shown?.direction ?? call?.direction ?? 0;
    const caption = side === 1 ? "看涨" : side === -1 ? "看跌" : "待核验";
    const pick = call?.shown?.highlight;
    const note = !ok ? "—" : !paired ? "仅 D1" : pick ? "精选 · 同向" :
      call.shown.same ? "同向" : other+(side===1 ? " 看跌" : " 看涨");
    $("card-"+horizons[i]).className = pick ? "picked" : "";
    for (const prefix of ["quality-","dock-quality-"]) {
      const node=$(prefix+horizons[i]);
      if (node.textContent!==note) node.textContent=note;
      node.className=pick ? "highlight" : "";
    }
    for (const prefix of ["dir-","dock-"]) {
      const node = $(prefix+horizons[i]);
      if (caption !== node.textContent) node.textContent = caption;
      node.className = side === 1 ? "up" : side === -1 ? "down" : "watch";
    }
  }
  $("dir-time").textContent = ok && group.firstVisibleAt ?
    "首次可见 "+preciseDate.format(group.firstVisibleAt) : "首次可见 —";
  $("dir-base").textContent = ok && group.quote ?
    "同所成交 "+amount(group.quote.price)+" · #"+group.quote.trade_id : "核验起点 —";
  const seconds=Math.ceil((step-now%step)/1000);
  $("next-direction").textContent=refused.has(venue) ? "实时行情已暂停" : "距下次收盘 "+Math.floor(seconds/60)+" 分 "+
    String(seconds%60).padStart(2,"0")+" 秒";
  const disagreement = paired ? group.calls.filter(c=>!c.shown.same).map(c=>c.minutes) : [];
  $("dir-note").textContent = ledgerFault || forecastFault || (!ok ?
    "等待新确认收盘和五秒内的同所成交。" : !paired ? "此时点仅登记 D1，不补算 D5。" :
    disagreement.length ? disagreement.join("、")+" 分钟方向不同，两版都按同一成交核验。" :
    "两版同向，仍可能判断错误。");
}

function pairedAudit(h,p) {
  const rate=(num,den)=>den ? (100*num/den).toFixed(2)+"%" : "—";
  const focus=p?.highlight;
  for (const key of ["d5","d1","focus"]) {
    const num=key==="focus"?focus?.correct:p?.[key], den=key==="focus"?focus?.verified:p?.verified;
    const excluded=key==="focus" && focus && !focus.enabled;
    $(key+"-rate-"+h).textContent = excluded?"—":rate(num,den);
    $(key+"-count-"+h).textContent = excluded?"不筛选":p?num+"/"+den:"—";
  }
  $("coverage-"+h).textContent = focus?.enabled && p.verified ?
    (100*focus.verified/p.verified).toFixed(1)+"%" : "—";
  $("pair-audit-"+h).textContent = p ? h+" 分钟 · 已发 "+p.issued+" · 待核 "+p.pending+
    " · 缺测 "+p.missing+" · 撤回 "+p.withdrawn+" · 改对 "+p.fixed+" · 改错 "+p.broken+
    (focus.enabled?" · 精选待核 "+focus.pending+"、缺测 "+focus.missing:"") : h+" 分钟 · 待核验";
}

function drawAudit() {
  const result = ledger ? summarize(ledger,venue,clock()) : [];
  for (const h of horizons) {
    const row = result.find(r=>r.minutes === h);
    pairedAudit(h,row?.paired);
    $("rate-"+h).textContent = row?.verified ? (100*row.correct/row.verified).toFixed(2)+"%" :
      row ? "待验证" : "—";
    for (const stat of ["correct","verified","pending","missing","missed","withdrawn"]) {
      $(stat+"-"+h).textContent = row ? row[stat] : "—";
    }
    const base = row?.paired.baseline;
    $("paired-baseline-"+h).textContent = base?.n ?
      h+" 分钟 · 同批 "+base.n+" 组 · D5 "+base.d5+" · D1 "+base.d1+" · 固定涨 "+base.up+" · 固定跌 "+base.down+
        " · 顺上小时 "+base.trend+" · 逆上小时 "+base.fade : h+" 分钟 · 待核验";
    const prior=row?.baseline;
    $("baseline-"+h).textContent = prior?.n ?
      h+" 分钟 · 已核 "+prior.n+" 组 · D1 "+prior.model+" · 固定涨 "+prior.up+" · 固定跌 "+prior.down+
        " · 顺上小时 "+prior.trend+" · 逆上小时 "+prior.fade : h+" 分钟 · 待核验";
  }
  const p=result[0]?.paired;
  $("pair-coverage").textContent = p ?
    "启用对照后，同批签发 "+p.issued+" 组，仅 D1 签发 "+p.d1Only+" 组，漏发 "+p.missed+" 组。" : "";
  $("audit-note").textContent = ledgerFault || (p?.issued ?
    "本浏览器同批已发 "+p.issued+" 组 · 待核 "+p.pending+" / "+result[1].paired.pending+
    " / "+result[2].paired.pending+"（30、45、60 分钟）" : "等待本浏览器首次可见的同批判断。");
  $("export").disabled = !ledger;
}

function draw() {
  syncDirectionDock();
  const denial = refused.get(venue);
  if (denial) {
    pendingDirection = null;
    signal = null;
    requireQuote = true;
    quoteFault = "访问受限";
    forecastFault = entryFault = denial;
    if ($("feed").textContent !== denial) status(denial,"error");
    $("refresh").disabled = true;
  }
  drawQuote();
  if (shownDirection && clock() >= shownDirection.bar+step) shownDirection = null;
  if ((quoteFault || !fresh(quoteNow,venue,clock())) && shownDirection?.firstVisibleAt) {
    try { ledger.withdraw(shownDirection,clock(),quoteFault || "成交超过五秒"); }
    catch { ledgerFault = "方向撤回状态保存失败。"; }
    shownDirection = null;
  }
  drawDirections();
  drawPlans();
}

function acceptQuote(update) {
  if (!quoteNow || (update.trade_id >= quoteNow.trade_id && update.t >= quoteNow.t)) {
    quoteNow = update;
    quoteFault = "";
    requireQuote = false;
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
    if (old) {
      if (!ledger.withdrawal(old)) shownDirection = old;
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
    const provisional = {bar:prediction.t,quote:startQuote,d5:prediction.d5,
      calls:horizons.map((minutes,i)=>({minutes,direction:prediction.directions[i],agreement:prediction.agreement[i],
        shown:decision(prediction.venue,i,prediction.directions[i],prediction.d5)}))};
    shownDirection = provisional;
    drawQuote();
    drawDirections();
    const paint = {at, ready:visibleFrame()};
    pendingPaint = paint;
    let painted;
    try { painted = await paint.ready; }
    finally { if (pendingPaint === paint) pendingPaint = null; }
    if (painted && at === generation) {
      try {
        if (shownDirection !== provisional || quoteFault || requireQuote) throw Error("显示前成交证据失效。");
        shownDirection = ledger.issue(prediction,startQuote,clock());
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
    const needsRestore = existing && !shownDirection && !ledger.withdrawal(existing);
    if (needsRestore && !quoteFault && !requireQuote && fresh(quoteNow,selected,now,slot)) {
      shownDirection = existing;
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
    const extra=prepareD5(selected);
    const [read,m] = await Promise.all([
      directionMarket(selected,exchangeFeed(selected)), memo(models,selected,()=>loadDirection(selected)),
      now+5000<slot+issueWindow ? extra.ready : undefined,
    ]);
    if (at !== generation || !active()) return;
    const prediction = direction(selected,read.bars,read.asOf,m);
    if (extra.model) {
      try { prediction.d5=predictD5(selected,read.bars,read.asOf,extra.model); }
      catch { d5Models.delete(selected); } // Keep the original forecast and mark it D1-only.
    }
    if (prediction.t !== slot || clock() >= slot+issueWindow) throw Error("收盘数据未在本根时限内就绪。");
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
    // A synchronous entry-history scan can otherwise block both direction frames.
    // Use the existing paint deadline. Never wait on an unrelated venue or generation.
    if (pendingPaint?.at === at) await pendingPaint.ready;
    if (at !== generation || !active() || refused.has(selected)) return;
    let next = latest(selected,read.bars,read.asOf,m);
    if (at !== generation || !active() || clock() >= next.valid_before) return;
    next = plansForVenue().find(r=>r.signal.t === next.t)?.signal || next;
    signal = next;
    if (!next.side || !ledger) return;
    pathPending = true;
    drawPlans();
    const q = await quote(selected,exchangeFeed(selected));
    if (at !== generation || !active() || clock() >= next.valid_before) return;
    acceptQuote(q);
    const path = await planPath(selected,next,exchangeFeed(selected),q);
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
    const read = await market(selected,exchangeFeed(selected));
    if (at !== generation || !active()) return;
    const close = read.bars.at(-1);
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
    if (at === generation) $("refresh").disabled = refused.has(selected);
  }
}

async function pollQuote() {
  const at = generation, started = clock();
  if (quoteJob === at || !active()) return;
  quoteJob = at;
  try {
    const q = await quote(venue,exchangeFeed(venue));
    if (at === generation && active()) acceptQuote(q);
  } catch (error) {
    if (at === generation && !fresh(quoteNow,venue,clock())) quoteFault = error.message || "行情连接中断";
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
  const p = record.signal.plan, selected = record.signal.venue, now = clock();
  if (openingStates.includes(record.status)) {
    if (now > p.entry_open_ms+grace) {
      updatePlan(record,openingStates,{status:"opening_window_elapsed"});
    } else if (now >= p.entry_open_ms) {
      try {
        const result = await opening(selected,record.signal,exchangeFeed(selected));
        if (active() && clock() <= p.entry_open_ms+grace && result.status !== "pending_open") {
          updatePlan(record,openingStates,{status:result.status,openTrade:result.open_trade});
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
        const path = await planPath(selected,record.signal,exchangeFeed(selected),quoteNow);
        if (path.stopTouched) updatePlan(record,openingStates,{status:"wait_stop",pathTrade:path});
      } catch {
        return false;
      }
    }
  } else if (record.status === "entry_confirmed") {
    if (now >= p.deadline_ms) {
      try {
        const end = await settlement(selected,p.deadline_ms,exchangeFeed(selected));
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

async function pollAnswers() {
  if (!ledger || auditBusy || !active()) return;
  const checkedLedger = ledger, now = clock();
  const due = ["okx","bn"].filter(key=>!refused.has(key)).flatMap(key=>checkedLedger.issues(key)).flatMap(issue =>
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
        const end = await settlement(issue.venue,call.due,exchangeFeed(issue.venue));
        if (end) await serialize("end/"+key,()=>checkedLedger.settle(issue,call,end,clock()));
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
    return {venue:key,trackingFrom:ledger.start(key),comparisonFrom:ledger.comparisonStart(key),
      stats:summarize(ledger,key,clock()),
      plans:ledger.plans(key),issues:issues.map(issue => ({...issue,
        withdrawal:ledger.withdrawal(issue),
        outcomes:issue.calls.map(call=>ledger.answer(issue,call)),
      }))};
  });
  const payload = {schema:2,exportedAt:clock(),clock:"Browser UTC with exchange clock check; first visible frame receipt",
    fields:{direction:"original D1",shown:"primary direction and agreement at issue",paired:"only simultaneous D1 and D5"},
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
  planRows.clear();
  nextAudit = 0;
  if (shownDirection?.id && ledger?.withdrawal(shownDirection)) shownDirection = null;
  draw();
  drawAudit();
});
document.addEventListener("visibilitychange",()=>{
  if (active()) {
    nextMarket = nextDirection = nextQuote = nextAudit = nextPlan = nextAdmit = 0;
    tick();
  } else {
    generation++;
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
  if (!refused.has(venue)) {
    if (now >= nextQuote) void pollQuote();
    if (now >= nextDirection) void pollDirection();
    if (now >= nextMarket) void refresh();
    if (now >= nextPlan) void pollPlans();
    if (now >= nextAdmit) void tryAdmit();
  }
  if (now >= nextAudit) void pollAnswers();
  draw();
  const auditFrame = Math.floor(now/3000);
  if (auditFrame !== tick.lastAudit) {
    drawAudit();
    tick.lastAudit = auditFrame;
  }
}
setInterval(tick,650);
tick();
