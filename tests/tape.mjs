import {readFileSync} from 'node:fs'
import {gunzipSync} from 'node:zlib'
import assert from 'node:assert/strict'
import {Tape} from '../web/market.mjs'
import {predict} from '../web/engine.mjs'
const {rows,model}=JSON.parse(readFileSync(new URL('okx-archive.json',import.meta.url)))
const ticks=JSON.parse(gunzipSync(readFileSync(new URL('trades.json.gz',import.meta.url))))
const tape=new Tape(),row=rows[1]
for(const [tradeId,side,px,sz,ts] of ticks)tape.ingest({tradeId,side,px,sz,ts,instId:'BTC-USDT-SWAP'})
const {ready,extra}=tape.complete(row.bars)
assert.equal(ready,12)
for(const [j,n] of row.extra.entries())assert(Math.abs(n-extra[j])<1e-7,'feature '+j)
const y=predict(model,row.bars,row.htf,extra)
assert(Math.abs(y.long-row.full[0])<1e-9&&Math.abs(y.short-row.full[1])<1e-9)
console.log('PASS',ticks.length,'OKX trades replayed through 12 bars and R15')
