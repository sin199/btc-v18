// The last scheduled funding instant is outside the forecast intake. Fees only.
import {createHash} from 'node:crypto';
import {existsSync,writeFileSync} from 'node:fs';
import {resolve,join} from 'node:path';
import assert from 'node:assert/strict';
const event=Date.parse('2027-01-01T08:00:00Z');
const limit=Date.parse('2027-01-01T08:20:00Z');
const url='https://www.okx.com/api/v5/market/mark-price-candles?instId=BTC-USDT-SWAP&bar=5m&after='+event+'&limit=1';
assert.equal(process.argv.length,3,'Use node --use-env-proxy mark.mjs <bundle>');
const folder=resolve(process.argv[2]);
const file=join(folder,'final-funding-mark.json');
const requested=Date.now();
assert(requested>=event+90000 && requested<limit-10000,'Outside final funding check');
assert(!existsSync(file) && !existsSync(join(folder,'settlement-stop.json')) && !existsSync(join(folder,'public-api-stop.json')));
const r=await fetch(url,{cache:'no-store',credentials:'omit',redirect:'error',referrerPolicy:'no-referrer',
  signal:AbortSignal.timeout(8000)});
assert.equal(r.status,200,'No funding mark available');
const body=await r.text(), received=Date.now();
const parsed=JSON.parse(body);
assert(parsed.code==='0' && parsed.data.length===1 && received<limit);
const row=parsed.data[0];
assert(row.length===6 && Number(row[0])===event-300000 && row[5]==='1' &&
  row.slice(1,5).every(s=>Number.isFinite(+s) && +s>0) &&
  +row[3]<=Math.min(+row[1],+row[4]) && +row[2]>=Math.max(+row[1],+row[4]));
const sha256=createHash('sha256').update(body).digest('hex');
writeFileSync(file,JSON.stringify({purpose:'fees only',event,url,status:r.status,requested,received,sha256,body})+'\n',
              {flag:'wx',mode:0o600,flush:true});
console.log('final fee mark verified',event,row[4],sha256);
