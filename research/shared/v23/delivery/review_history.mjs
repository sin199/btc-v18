// No browser, storage or market connection. Close times proxy for first display.
import {readFileSync} from "node:fs";
import {review} from "../supervised/live/review.mjs";

const {venue, series, minutes, end} = JSON.parse(readFileSync(0, "utf8"));
const data = series.map(([t,prior,base,d6,local,shown,move,late]) => ({
  venue, firstVisibleAt:t, hourSide:prior, quote:{t},
  guard:{version:"V23-G2", d6:{scores:d6}, local:{scores:local}},
  calls:minutes.map((h,i)=>({
    minutes:h, direction:base[i], shown:shown[i], due:t+h*60000,
    move:move[i], late:late[i],
  })),
}));
const result = {};
for (const field of ["move","late"]) {
  const ledger = {
    issues:()=>data, withdrawal:()=>null, callWithdrawal:()=>null,
    answer:(_,call) => call[field]===null ? null : {
      actual:call[field], correct:call[field]===call.direction,
    },
  };
  result[field] = review(ledger,venue,end+60000,{bySide:true}).horizons.map(row=>row.receipts);
}
process.stdout.write(JSON.stringify(result));
