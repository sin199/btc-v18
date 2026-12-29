import {decision, pairFor, hasHighlight} from "./d5.mjs";

export const horizons = [30, 45, 60];
export const step = 300000;
export const issueWindow = 90000;
export const quoteAge = 5000;
export const grace = 15000;

const prefix = 'v23-forward-v1/';
const groupId = (venue, bar) => venue + '/' + bar;
const check = (ok, message) => { if (!ok) throw new Error(message); };
const epoch = t => Number.isSafeInteger(t) && t > 0;
const price = p => Number.isFinite(p) && p > 0;
const tradeId = n => Number.isSafeInteger(n) && n > 0;
const supported = v => v === 'okx' || v === 'bn';

export function fresh(quote, venue, now, notBefore = 0) {
  return quote?.venue === venue && epoch(quote.t) && tradeId(quote.trade_id) && price(quote.price) &&
    epoch(quote.receivedAt) && quote.receivedAt <= now && quote.t >= notBefore &&
    quote.t <= quote.receivedAt && now - quote.t <= quoteAge;
}

export function directionGroup(prediction, quote, seenAt) {
  check(supported(prediction?.venue) && prediction.version === 'V23-D1' &&
    epoch(prediction.t) && prediction.t % step === 0 &&
    prediction.horizons?.join() === horizons.join() && prediction.directions?.length === horizons.length &&
    prediction.directions.every(d => d === 1 || d === -1) &&
    prediction.agreement?.length === horizons.length && prediction.agreement.every(a => typeof a === 'boolean'),
    '方向模型来源不符');
  check(epoch(seenAt) && seenAt >= prediction.t && seenAt < prediction.t + issueWindow &&
    fresh(quote, prediction.venue, seenAt, prediction.t), '首显超时或成交过期');
  const d5 = pairFor(prediction.venue,prediction.t,prediction.d5);
  return {
    id:groupId(prediction.venue, prediction.t), venue:prediction.venue, bar:prediction.t,
    version:prediction.version, firstVisibleAt:seenAt, quote:{...quote},
    ...(d5 ? {d5} : {}),
    hourSide:[-1,0,1].includes(prediction.hourSide) ? prediction.hourSide : null,
    calls:horizons.map((h,i) => ({
      minutes:h, direction:prediction.directions[i], agreement:prediction.agreement[i],
      ...(d5 ? {shown:decision(prediction.venue,i,prediction.directions[i],d5)} : {}),
      due:seenAt + h * 60000,
    })),
  };
}

export function verifyEnd(issue, call, trade, checkedAt) {
  check(trade?.venue === issue.venue && epoch(trade.previous_t) && epoch(trade.t) &&
    epoch(trade.receivedAt) && epoch(checkedAt) && trade.t <= trade.receivedAt && trade.receivedAt <= checkedAt &&
    trade.previous_t < call.due && call.due <= trade.t && trade.t <= call.due + grace &&
    tradeId(trade.previous_trade_id) && tradeId(trade.trade_id) &&
    trade.previous_trade_id + 1 === trade.trade_id && trade.trade_id > issue.quote.trade_id &&
    price(trade.price), '缺少同所相邻到期成交');
  const actual = Math.sign(trade.price - issue.quote.price);
  return {issue:issue.id, minutes:call.minutes, checkedAt, trade:{...trade},
    ...(call.shown ? {d5Correct:actual===call.shown.d5, shownCorrect:actual===call.shown.direction} : {}),
    actual, correct:actual === call.direction};
}

export function createLedger(storage, onInvalid = () => {}) {
  function parse(text) {
    if (text === null) return null;
    try { return JSON.parse(text); }
    catch { onInvalid(); return null; }
  }
  const get = key => {
    return parse(storage.getItem(prefix + key));
  };
  const put = (key,value) => storage.setItem(prefix+key,JSON.stringify(value));
  const once = (key,value) => {
    const old = get(key);
    if (old !== null) return old;
    check(storage.getItem(prefix+key) === null,'浏览器已有损坏的同位置记录');
    put(key,value);
    return value;
  };
  function readIssue(record, venue, bar) {
    if (!record) return null;
    try {
      check(record.venue === venue && record.bar === bar && record.id === groupId(venue,bar),
        '原件索引不符');
      const saved = directionGroup({
        venue, t:bar, version:record.version, hourSide:record.hourSide, d5:record.d5,
        horizons:record.calls.map(c=>c.minutes),
        directions:record.calls.map(c=>c.direction), agreement:record.calls.map(c=>c.agreement),
      },record.quote,record.firstVisibleAt);
      check(saved.calls.every((c,i)=>c.due === record.calls[i].due),'原件期限不符');
      check(saved.calls.every((c,i)=>JSON.stringify(c.shown)===JSON.stringify(record.calls[i].shown)),
        '展示方向与原件不符');
      return saved;
    } catch { onInvalid(); return null; }
  }
  function readEnd(issue,call,end) {
    if (end===null) return null;
    try {
      check(end.issue===issue.id && end.minutes===call.minutes, "到期记录与签发原件不符");
      const result=verifyEnd(issue,call,end.trade,end.checkedAt);
      check(["actual","correct","shownCorrect","d5Correct"].every(key=>end[key]===result[key]),
        "到期记录与重新计算的方向不符");
      return result;
    } catch { onInvalid(); return null; }
  }
  function rows(type,venue) {
    const query = prefix + type + '/' + venue + '/';
    const selected = [];
    for (let i=0; i<storage.length; i++) {
      const key = storage.key(i);
      if (key?.startsWith(query)) {
        const raw = parse(storage.getItem(key));
        const value = type === 'issue' ? readIssue(raw,venue,Number(key.slice(query.length))) : raw;
        if (value !== null) selected.push(value);
      }
    }
    return selected;
  }
  return {
    issue:(prediction,quote,seenAt) => {
      const group = directionGroup(prediction,quote,seenAt);
      const saved=readIssue(once('issue/'+group.id,group),group.venue,group.bar);
      check(saved,"同一时点已有损坏的方向记录，已保留原件");
      return saved;
    },
    find:(venue,bar) => readIssue(get('issue/'+groupId(venue,bar)),venue,bar),
    issues:venue => rows('issue',venue).sort((a,b)=>a.bar-b.bar),
    answer:(issue,call) => readEnd(issue,call,get('end/'+issue.id+'/'+call.minutes)),
    settle:(issue,call,trade,at) => {
      const end=once('end/'+issue.id+'/'+call.minutes,verifyEnd(issue,call,trade,at));
      const saved=readEnd(issue,call,end);
      check(saved,"同一时点已有损坏的核验记录，已保留原件");
      return saved;
    },
    withdraw:(issue,at,reason) => once('withdraw/'+issue.id,{issue:issue.id,at,reason}),
    withdrawal:issue => get('withdraw/'+issue.id),
    seenVenue:(venue,now) => {
      const bar = Math.floor(now/step)*step;
      const start=now-bar >= issueWindow ? bar+step : bar;
      once('comparison-start/'+venue,start);
      return once('start/'+venue,start);
    },
    start:venue => get('start/'+venue),
    comparisonStart:venue => get('comparison-start/'+venue),
    plans:venue => rows('plan',venue).sort((a,b)=>a.signal.t-b.signal.t),
    plan:(signal,seenAt) => once('plan/'+groupId(signal.venue,signal.t),
      {signal,status:'pending_open',seenAt}),
    updatePlan:(record,expected,next) => {
      const key = 'plan/'+groupId(record.signal.venue,record.signal.t);
      const current = get(key);
      if (!current || !expected.includes(current.status)) return false;
      put(key,{...current,...next});
      return true;
    },
  };
}

export function summarize(ledger,venue,now) {
  const groups = ledger.issues(venue);
  const start = ledger.start(venue);
  const closed = Math.floor((now - issueWindow)/step)*step;
  const expired = start === null ? 0 : Math.max(0,(closed-start)/step+1);
  const issuedInClosedSlots = groups.filter(g => g.bar >= start && g.bar <= closed).length;
  const from = ledger.comparisonStart(venue);
  const tracked = from===null ? [] : groups.filter(g=>g.bar>=from);
  const d1Only = tracked.filter(g=>!g.d5).length;
  const missed = from===null ? 0 : Math.max(0,(closed-from)/step+1-tracked.filter(g=>g.bar<=closed).length);
  return horizons.map((minutes,index) => {
    const paired = {issued:0, verified:0, d1:0, d5:0, fixed:0, broken:0, pending:0, missing:0, withdrawn:0,
      from, d1Only, missed, baseline:{n:0,up:0,down:0,trend:0,fade:0,d1:0,d5:0},
      highlight:{enabled:hasHighlight(venue,index),issued:0,verified:0,correct:0,pending:0,missing:0}};
    const stat = {minutes,correct:0,verified:0,pending:0,missing:0,
      paired,
      missed:Math.max(0,expired-issuedInClosedSlots),withdrawn:0,
      baseline:{n:0,up:0,down:0,trend:0,fade:0,model:0}};
    for (const group of groups) {
      const call = group.calls.find(c => c.minutes === minutes);
      const end = ledger.answer(group,call);
      const withdrawn=!!ledger.withdrawal(group);
      if (withdrawn) stat.withdrawn++;
      if (call.shown) {
        const focus=paired.highlight;
        paired.issued++;
        if (withdrawn) paired.withdrawn++;
        const status=end ? 'verified' : now<=call.due+grace ? 'pending' : 'missing';
        paired[status]++;
        if (call.shown.highlight) {
          focus.issued++;
          focus[status]++;
          if (end?.shownCorrect) focus.correct++;
        }
        if (end) {
          if (end.correct) paired.d1++;
          if (end.d5Correct) paired.d5++;
          if (end.d5Correct && !end.correct) paired.fixed++;
          if (!end.d5Correct && end.correct) paired.broken++;
          if (group.hourSide!==null) {
            const b=paired.baseline;
            b.n++;
            b.d1+=+end.correct;
            b.d5+=+end.d5Correct;
            b.up+=+(end.actual>0);
            b.down+=+(end.actual<0);
            b.trend+=+(end.actual*group.hourSide>0);
            b.fade+=+(end.actual*group.hourSide<0);
          }
        }
      }
      if (end) {
        stat.verified++;
        if (end.correct) stat.correct++;
        if (group.hourSide !== null) {
          const base = stat.baseline;
          base.n++;
          if (end.correct) base.model++;
          if (end.actual > 0) base.up++;
          if (end.actual < 0) base.down++;
          if (end.actual * group.hourSide > 0) base.trend++;
          if (end.actual * group.hourSide < 0) base.fade++;
        }
      } else if (now <= call.due + grace) {
        stat.pending++;
      } else {
        stat.missing++;
      }
    }
    return stat;
  });
}
