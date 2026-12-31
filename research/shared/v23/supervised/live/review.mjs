import {grace, horizons, emptyGuard, countGuard} from './ledger.mjs?v=g2r1';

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

export function review(ledger, venue, now) {
  const issues = ledger.issues(venue)
    .filter(issue => issue.venue === venue && issue.guard?.version === 'V23-G2')
    .sort((a,b) => a.firstVisibleAt - b.firstVisibleAt);
  const rows = horizons.map(minutes => ({minutes, all:empty(), separate:empty()}));
  const nextTrade = horizons.map(() => 0);
  const recent = [];
  for (const [index, issue] of issues.entries()) {
    // Select from the original clock first, including abstentions and unresolved calls.
    const selected = issue.calls.map((call,i) => {
      if (issue.quote.t < nextTrade[i]) return false;
      nextTrade[i] = call.due + grace;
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
      return item;
    });
    if (index >= issues.length - 20) recent.push({issue, withdrawal, calls});
  }
  return {recent:recent.reverse(), horizons:rows};
}
