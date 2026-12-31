import {grace, horizons, emptyGuard, countGuard} from './ledger.mjs?v=timing1';

function empty() {
  return {...emptyGuard(), total:0, sameD1:0, upCalls:0, downCalls:0};
}

function count(stats, call, issue, index, groupWithdrawal, now) {
  stats.total++;
  if (call.shown) {
    stats[call.shown > 0 ? 'upCalls' : 'downCalls']++;
    if (call.end?.actual === call.d1) stats.sameD1++;
  }
  // "d1" counts the full sample including abstentions, "sameD1" only G2 votes.
  countGuard(stats, issue, index, call.end, groupWithdrawal || call.withdrawal, now);
}

function emptySide() {
  return {issued:0, correct:0, verified:0, pending:0, missing:0, withdrawn:0, d1:0};
}

function split() {
  return {long:emptySide(), short:emptySide()};
}

function countSide(sides, call, withdrawal) {
  const row = call.shown > 0 ? sides.long : sides.short;
  row.issued++;
  if (withdrawal || call.withdrawal) row.withdrawn++;
  row[call.state]++;
  if (call.end?.actual === call.shown) row.correct++;
  if (call.end?.actual === call.d1) row.d1++;
}

export function review(ledger, venue, now, {bySide=false}={}) {
  const issues = ledger.issues(venue)
    .filter(issue => issue.venue === venue && issue.guard?.version === 'V23-G2')
    .sort((a,b) => a.firstVisibleAt - b.firstVisibleAt);
  const rows = horizons.map(minutes => ({
    minutes, all:empty(), separate:empty(),
    ...(bySide && {receipts:{all:split(), spaced:split()}}),
  }));
  const nextDisplay = horizons.map(() => 0);
  const nextTrade = horizons.map(() => 0);
  const recent = [];
  for (const [index, issue] of issues.entries()) {
    // Select from the original clock first, including abstentions and unresolved calls.
    const selected = issue.calls.map((call,i) => {
      if (issue.quote.t < nextTrade[i]) return false;
      nextTrade[i] = call.due + grace;
      return true;
    });
    // Unlike the all-slot comparison, only an actual call starts this clock.
    // Choose before inspecting any outcomes. Opposing calls share the cooldown.
    const spaced = bySide && issue.calls.map((call,i) => {
      if (!call.shown || issue.firstVisibleAt < nextDisplay[i]) return false;
      nextDisplay[i] = issue.firstVisibleAt + 3600000;
      return true;
    });
    const withdrawal = ledger.withdrawal(issue);
    const calls = issue.calls.map((call,i) => {
      const end = ledger.answer(issue, call);
      const item = {
        minutes:call.minutes, shown:call.shown, d1:call.direction,
        d6:Math.sign(issue.guard.d6.scores[i]), local:Math.sign(issue.guard.local.scores[i]),
        due:call.due, withdrawal:ledger.callWithdrawal(issue, call), end,
        state:end ? 'verified' : now <= call.due + grace ? 'pending' : 'missing',
      };
      count(rows[i].all, item, issue, i, withdrawal, now);
      if (selected[i]) count(rows[i].separate, item, issue, i, withdrawal, now);
      if (bySide && item.shown) {
        countSide(rows[i].receipts.all, item, withdrawal);
        if (spaced[i]) countSide(rows[i].receipts.spaced, item, withdrawal);
      }
      return item;
    });
    if (index >= issues.length - 20) recent.push({issue, withdrawal, calls});
  }
  return {recent:recent.reverse(), horizons:rows};
}
