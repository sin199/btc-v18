import {market, opening} from "./market.mjs";
import {latest} from "./model.mjs";

const $ = id => document.getElementById(id);
const hash = {
  bn: "fb6972247a12175b1d57902e637a1c57fe1a3240dc65a778199a5b0c7235e0df",
  okx: "e375a3756d5dd1f526a6482eacce448542790cd19d24233d51d460131c77cdb3",
};
const step = 300000;
const weights = new Map();
const records = new Map();
const date = new Intl.DateTimeFormat("sv-SE", {timeZone:"Asia/Shanghai",month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"});
const stamp = ms => date.format(ms);
const format = new Intl.NumberFormat("en-US", {minimumFractionDigits:1, maximumFractionDigits:2});
const amount = p => format.format(p);
const reasons = {below_or_tie:"未达到门槛或多空评分并列", cooldown:"同所预警仍在冷却期", quota:"已用完当日提醒额度", sent:"方向与可入场评分达到冻结门槛"};
const outcome = {pending_open:"等候开盘核验", opening_window_elapsed:"开盘核验窗口已结束", awaiting_open_evidence:"暂缺开盘首笔成交证据", entry_confirmed:"已满足模拟入场条件", wait_stop:"取消 · 等待期触及失效价", open_stop:"取消 · 开盘价已失效", deviation:"取消 · 开盘价超出价带"};
let venue = "okx", generation = 0, hours = 4, candles = [], signal, due = 0;
let marketBusy = false, openBusy = false;

async function modelFor(venue) {
  if (!weights.has(venue)) {
    const url = new URL("./" + venue + ".json", import.meta.url);
    const resp = await fetch(url);
    if (!resp.ok) throw new Error("冻结权重暂不可用");
    const data = await resp.arrayBuffer();
    const sum = [...new Uint8Array(await crypto.subtle.digest("SHA-256", data))]
      .map(n => n.toString(16).padStart(2, "0")).join("");
    if (sum !== hash[venue]) throw new Error("冻结权重核验失败");
    weights.set(venue, JSON.parse(new TextDecoder().decode(data)));
  }
  return weights.get(venue);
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

function status(msg, kind="") {
  $("feed").textContent = msg;
  $("dot").className = kind;
}

function renderPlan() {
  const p = signal?.plan;
  const record = records.get(venue);
  $("plan").hidden = !p;
  $("previous").hidden = !record || record.signal.t === signal?.t;
  if (record) {
    $("previous-time").textContent = stamp(record.signal.t);
    const result = outcome[record.status] || record.status;
    const text = result+(record.price != null ? " · "+amount(record.price)+" USDT" : "");
    $("opening").textContent = text;
    $("previous-result").textContent = (record.signal.side===1 ? "条件多 · " : "条件空 · ")+text;
  }
  if (!p) return;
  $("band").textContent = (p.lower_open?"(":"[")+amount(p.lower)+" – "+amount(p.upper)+(p.upper_open?")":"]");
  $("stop").textContent = amount(p.stop)+" USDT";
  $("open").textContent = stamp(p.entry_open_ms);
  $("expiry").textContent = stamp(p.deadline_ms);
}

function drawDecision() {
  const fresh = signal && Date.now() < signal.valid_before;
  $("signal-time").textContent = signal ? stamp(signal.t)+" 收盘" : "等候行情";
  $("action").textContent = !fresh ? "等候核验" : signal.side === 1 ? "条件多" : signal.side === -1 ? "条件空" : "观望";
  $("action").className = "action "+(!fresh ? "" : signal.side === 1 ? "up" : signal.side === -1 ? "down" : "watch");
  $("reason").textContent = !fresh ? "等待下一根已确认的五分钟线。" : reasons[signal.reason] || signal.reason;
  for (const side of ["long","short"]) {
    const item = fresh && signal.scores[side];
    $(side).textContent = item ? item.joint.toFixed(4)+" / "+item.cut.toFixed(4) : "—";
  }
  renderPlan();
}

async function refresh() {
  if (marketBusy || document.hidden) return;
  marketBusy = true;
  $("refresh").disabled = true;
  const at = generation, requestedVenue = venue;
  status("正在核验 "+(requestedVenue==="okx"?"OKX":"币安")+" 闭合行情");
  try {
    const [snapshot, model] = await Promise.all([market(requestedVenue), modelFor(requestedVenue)]);
    if (at !== generation || document.hidden) return;
    candles = snapshot.bars;
    const close = candles.at(-1);
    $("price").textContent = amount(close.close);
    $("next").textContent = "下次收盘 "+stamp(close.t+step);
    renderChart();
    const next = latest(requestedVenue, candles, snapshot.asOf, model);
    if (Date.now() >= next.valid_before) throw new Error("已跨过开盘窗口，等下一根");
    signal = next;
    if (signal.plan && records.get(venue)?.signal.t !== signal.t) {
      records.set(venue, {signal, status:"pending_open", retryAt:0});
    }
    status("已核验 · "+stamp(close.t)+" 收盘","ready");
    drawDecision();
    due = close.t+step+2800;
  } catch (err) {
    if (at !== generation) return;
    signal = null;
    drawDecision();
    status(err.message || "公开行情暂不可用","error");
    due = Date.now()+11000;
  } finally {
    marketBusy = false;
    $("refresh").disabled = false;
  }
}

async function verifyOpening() {
  const record = records.get(venue);
  if (!record || openBusy || document.hidden) return;
  if (!["pending_open","awaiting_open_evidence"].includes(record.status)) return;
  const now = Date.now(), opened = record.signal.plan.entry_open_ms;
  if (now < opened || now < record.retryAt) return;
  if (now > opened+15000) {
    record.status = "opening_window_elapsed";
    renderPlan();
    return;
  }
  openBusy = true;
  try {
    const result = await opening(record.signal.venue, record.signal);
    if (!document.hidden && Date.now() <= opened+15000) {
      record.status = result.status;
      record.price = result.open_trade?.price;
    }
  } catch {
    record.status = "awaiting_open_evidence";
  } finally {
    record.retryAt = Date.now()+1100;
    openBusy = false;
    renderPlan();
  }
}

for (const button of document.querySelectorAll("[data-venue]")) {
  button.onclick = () => {
    if (venue === button.dataset.venue) return;
    venue = button.dataset.venue; generation++;
    for (const candidate of document.querySelectorAll("[data-venue]")) candidate.setAttribute("aria-pressed",candidate===button);
    $("instrument").textContent = venue==="okx"?"BTC-USDT-SWAP · OKX 永续":"BTCUSDT · 币安永续";
    candles = []; signal = null; due = 0;
    $("price").textContent = "—"; $("next").textContent = "等待交易所时钟";
    renderChart(); drawDecision(); void refresh();
  };
}
for (const button of document.querySelectorAll("[data-hours]")) {
  button.setAttribute("aria-pressed",Number(button.dataset.hours)===hours);
  button.onclick = () => {
    hours = Number(button.dataset.hours);
    for (const candidate of document.querySelectorAll("[data-hours]")) candidate.setAttribute("aria-pressed",candidate===button);
    renderChart();
  };
}
$("refresh").onclick = () => void refresh();
window.addEventListener("resize",renderChart);
document.addEventListener("visibilitychange",() => { if (!document.hidden) { due = 0; void tick(); } });
async function tick() {
  if (document.hidden) return;
  await verifyOpening();
  if (signal && Date.now() >= signal.valid_before) {
    signal = null;
    status("前一根已到期 · 等待新收盘");
    drawDecision();
  }
  if (Date.now() >= due) void refresh();
}
setInterval(tick,700);
void refresh();
