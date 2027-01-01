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
const vector = (values, valid) => Array.isArray(values) && values.length === horizons.length &&
  horizons.every((_,i) => valid(values[i],i));

export function fresh(quote, venue, now, notBefore = 0) {
  return quote?.venue === venue && epoch(quote.t) && tradeId(quote.trade_id) && price(quote.price) &&
    epoch(quote.receivedAt) && quote.receivedAt <= now && quote.t >= notBefore &&
    quote.t <= quote.receivedAt && now - quote.t <= quoteAge;
}

function guardSnapshot({guard,venue,t,directions}) {
  const d6 = guard?.d6, local = guard?.local;
  const context = guard?.context;
  const g2 = guard?.version === 'V23-G2';
  check((g2 ? local?.version === 'V23-L1' && local.venue === venue && local.t === t &&
    vector(local.scores,Number.isFinite) : guard?.version === 'V23-G1' && local === undefined) &&
    d6?.version === 'V23-D6' && d6.venue === venue && d6.t === t &&
    vector(d6.scores,Number.isFinite) && vector(d6.cuts,price) && price(guard.limitBp) &&
    guard.limitBp >= 15 && guard.limitBp <= 45 &&
    (context === undefined || (context?.t===t && price(context.close) && context.limitBp===guard.limitBp &&
      [context.last,context.quarter,context.hour].every(Number.isFinite))) &&
    vector(guard.reasons,s => typeof s === 'string' && s.trim().length > 0 && s.length <= 160) &&
    vector(guard.shown,(side,i) => {
      if (side === 0) return true;
      const sameD1 = side === directions[i], sameD6 = side === Math.sign(d6.scores[i]);
      return g2 ? side === Math.sign(local.scores[i]) && (sameD1 || sameD6) : sameD1 && sameD6;
    }), '方向筛选原件不符');
  const protection = guard.protection;
  if (protection !== undefined) {
    const {side,start,end,pivot,trigger,original} = protection;
    check(g2 && protection.venue===venue && [1,-1].includes(side) && epoch(start) &&
      start%step===0 && start<=t && end===start+12*step && t<end && price(pivot) && price(trigger) &&
      side*(trigger-pivot)>0 && side*(context?.close-pivot)>0 &&
      vector(original,(call,i)=>[0,Math.sign(local.scores[i])].includes(call) &&
        (!call || call===directions[i] || call===Math.sign(d6.scores[i])) &&
        guard.shown[i]===(call*side<0?0:call) && (call*side<0)===(guard.reasons[i]==="conflict")) &&
      original.some(call=>call*side<0), '方向冲突证据不符');
  }
  return {
    version:guard.version, limitBp:guard.limitBp,
    ...(protection && {protection:{venue,side:protection.side,start:protection.start,
      end:protection.end,pivot:protection.pivot,trigger:protection.trigger,
      original:protection.original.slice()}}),
    ...(context && {context:{...context}}),
    d6:{version:d6.version,venue,t,scores:d6.scores.slice(),cuts:d6.cuts.slice()},
    ...(g2 && {local:{version:local.version,venue,t,scores:local.scores.slice()}}),
    shown:guard.shown.slice(), reasons:guard.reasons.slice(),
  };
}

export function directionGroup(prediction, quote, seenAt) {
  check(supported(prediction?.venue) && prediction.version === 'V23-D1' &&
    epoch(prediction.t) && prediction.t % step === 0 &&
    vector(prediction.horizons,(h,i) => h === horizons[i]) &&
    vector(prediction.directions,d => d === 1 || d === -1) &&
    vector(prediction.agreement,a => typeof a === 'boolean'),
    '方向模型来源不符');
  check(epoch(seenAt) && seenAt >= prediction.t && seenAt < prediction.t + issueWindow &&
    fresh(quote, prediction.venue, seenAt, prediction.t), '首显超时或成交过期');
  const guard = prediction.guard === undefined ? null : guardSnapshot(prediction);
  return {
    id:groupId(prediction.venue, prediction.t), venue:prediction.venue, bar:prediction.t,
    version:prediction.version, firstVisibleAt:seenAt, quote:{...quote},
    hourSide:[-1,0,1].includes(prediction.hourSide) ? prediction.hourSide : null,
    ...(guard && {guard}),
    ...(guard?.version === 'V23-G2' && prediction.timingVersion === 1 && {timingVersion:1}),
    calls:horizons.map((h,i) => ({
      minutes:h, direction:prediction.directions[i], agreement:prediction.agreement[i],
      ...(guard && {shown:guard.shown[i]}),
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
    actual, correct:actual === call.direction};
}

function validateWithdrawal(record,issue,call) {
  const {at,reason,trade} = record;
  check(record.issue === issue.id && record.minutes === call?.minutes && epoch(at) && at >= issue.firstVisibleAt &&
    typeof reason === 'string' && reason.trim().length > 0, '撤回原件不符');
  if (call) {
    const original = issue.calls.find(c => c.minutes === call.minutes);
    check(original?.shown && issue.guard && call.shown === original.shown &&
      call.due === original.due && at < issue.bar + step &&
      fresh(trade,issue.venue,at,issue.firstVisibleAt) && trade.trade_id > issue.quote.trade_id &&
      original.shown * (issue.quote.price - trade.price) * 10000 / issue.quote.price >= issue.guard.limitBp - 1e-8,
      '缺少本期限同所逆向触线成交');
  } else if (trade != null) {
    // A feed outage may leave only a stale last trade. Preserve its original timestamp.
    check(fresh(trade,issue.venue,trade.receivedAt,issue.quote.t) &&
      trade.receivedAt <= at && trade.trade_id >= issue.quote.trade_id, '撤回成交不符');
  }
  return record;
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
    if (record === null) return null;
    try {
      check(record.venue === venue && record.bar === bar && record.id === groupId(venue,bar),
        '原件索引不符');
      const saved = directionGroup({
        venue, t:bar, version:record.version, hourSide:record.hourSide, guard:record.guard, timingVersion:record.timingVersion,
        horizons:record.calls.map(c=>c.minutes),
        directions:record.calls.map(c=>c.direction), agreement:record.calls.map(c=>c.agreement),
      },record.quote,record.firstVisibleAt);
      check(saved.calls.every((c,i)=>c.due === record.calls[i].due && c.shown === record.calls[i].shown),
        '原件期限或展示方向不符');
      return saved;
    } catch { onInvalid(); return null; }
  }
  const withdrawalKey = (issue,call) => 'withdraw/'+issue.id+(call ? '/'+call.minutes : '');
  function readWithdrawal(issue,call) {
    const record = get(withdrawalKey(issue,call));
    if (record === null) return null;
    try { return validateWithdrawal(record,issue,call); }
    catch { onInvalid(); return null; }
  }
  function withdraw(issue,call,at,reason,trade) {
    const record = {issue:issue.id,at,reason,...(call && {minutes:call.minutes}),
      ...(trade != null && {trade:{...trade}})};
    const stored = once(withdrawalKey(issue,call),validateWithdrawal(record,issue,call));
    return stored === record ? record : validateWithdrawal(stored,issue,call);
  }
  function rows(type,venue) {
    const query = prefix + type + '/' + venue + '/';
    const selected = [];
    for (let i=0, length=storage.length; i<length; i++) {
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
      const stored = once('issue/'+group.id,group);
      if (stored === group) return group;
      const old = readIssue(stored,group.venue,group.bar);
      check(old,'浏览器已有损坏的同位置记录');
      return old;
    },
    hasIssue:(venue,bar) => storage.getItem(prefix+"issue/"+groupId(venue,bar)) !== null,
    find:(venue,bar) => readIssue(get('issue/'+groupId(venue,bar)),venue,bar),
    issues:venue => rows('issue',venue).sort((a,b)=>a.bar-b.bar),
    answer:(issue,call) => {
      const end = get('end/'+issue.id+'/'+call.minutes);
      if (!end) return null;
      try {
        check(end.issue === issue.id && end.minutes === call.minutes,'到期原件索引不符');
        return verifyEnd(issue,call,end.trade,end.checkedAt);
      }
      catch { onInvalid(); return null; }
    },
    settle:(issue,call,trade,at) => once('end/'+issue.id+'/'+call.minutes,verifyEnd(issue,call,trade,at)),
    withdraw:(issue,at,reason,trade=null) => withdraw(issue,null,at,reason,trade),
    withdrawal:issue => readWithdrawal(issue,null),
    withdrawCall:(issue,call,at,reason,trade) => {
      check(horizons.includes(call?.minutes),'缺少撤回期限');
      return withdraw(issue,call,at,reason,trade);
    },
    callWithdrawal:(issue,call) => horizons.includes(call?.minutes) ? readWithdrawal(issue,call) : null,
    seenVenue:(venue,now) => {
      const bar = Math.floor(now/step)*step;
      return once('start/'+venue,now-bar >= issueWindow ? bar+step : bar);
    },
    start:venue => get('start/'+venue),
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

export function emptyGuard() {
  return {issued:0,skipped:0,verified:0,correct:0,pending:0,missing:0,withdrawn:0,
    up:0,down:0,trend:0,fade:0,sample:0,d1:0,d6:0,fullFade:0,actualUp:0,caughtUp:0,actualDown:0,caughtDown:0,
    local:0,localN:0,blockedWrong:0,blockedRight:0,changedRight:0,changedWrong:0};
}

export function countGuard(stat, group, index, end, withdrawn, now) {
  const call = group.calls[index];
  // Full comparisons include abstentions. D6 uses the raw sign, including below-cut scores.
  if (end) {
    stat.sample++;
    if (end.correct) stat.d1++;
    if (end.actual !== 0 && end.actual === Math.sign(group.guard.d6.scores[index])) stat.d6++;
    if (group.guard.local) {
      stat.localN++;
      if (end.actual !== 0 && end.actual === Math.sign(group.guard.local.scores[index])) stat.local++;
    }
    if (end.actual * group.hourSide < 0) stat.fullFade++;
    if (end.actual > 0) stat.actualUp++;
    if (end.actual < 0) stat.actualDown++;
  }
  if (call.shown === 0) {
    stat.skipped++;
    if (end) {
      if (end.correct) stat.blockedRight++;
      else stat.blockedWrong++;
    }
    return;
  }
  stat.issued++;
  if (withdrawn) stat.withdrawn++;
  if (end) {
    stat.verified++;
    if (end.actual > 0) stat.up++;
    if (end.actual < 0) stat.down++;
    if (end.actual * group.hourSide < 0) stat.fade++;
    if (end.actual * group.hourSide > 0) stat.trend++;
    if (call.shown !== call.direction && end.actual !== 0) {
      if (end.actual === call.shown) stat.changedRight++;
      else stat.changedWrong++;
    }
    if (end.actual === call.shown) {
      stat.correct++;
      if (end.actual > 0) stat.caughtUp++;
      else stat.caughtDown++;
    }
  } else if (now <= call.due + grace) {
    stat.pending++;
  } else {
    stat.missing++;
  }
}

export function summarize(ledger,venue,now) {
  const groups = ledger.issues(venue);
  const start = ledger.start(venue);
  const closed = Math.floor((now - issueWindow)/step)*step;
  const expired = start === null ? 0 : Math.max(0,(closed-start)/step+1);
  const issuedInClosedSlots = groups.filter(g => g.bar >= start && g.bar <= closed).length;
  return horizons.map((minutes,index) => {
    const stat = {minutes,correct:0,verified:0,pending:0,missing:0,
      missed:Math.max(0,expired-issuedInClosedSlots),withdrawn:0,
      guard:emptyGuard(),
      baseline:{n:0,up:0,down:0,trend:0,fade:0,model:0}};
    for (const group of groups) {
      const call = group.calls[index];
      const end = ledger.answer(group,call);
      const withdrawn = ledger.withdrawal(group) || (call.shown && ledger.callWithdrawal(group,call));
      if (withdrawn) stat.withdrawn++;
      if (group.guard) countGuard(stat.guard,group,index,end,withdrawn,now);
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
