// Run the frozen direction-site model on new closed data and use the same quote for each comparator.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFile} from 'node:fs/promises';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';
import {directionMarket, exchangeTime, quote} from '../supervised/live/market.mjs';
import {direction, loadDirection} from '../supervised/live/direction.mjs';
import {predictD6, loadD6} from '../supervised/live/d6.mjs';
import {predictLocal, loadLocal} from '../supervised/live/local.mjs';
import {contextFor, guardLocal} from '../supervised/live/guard.mjs';

const VENUE = 'okx';
const ASSET = 'BTC-USDT-SWAP';
const ROOT = 'https://www.okx.com/api/v5/';
const URLS = new Set([
  ROOT + 'public/time',
  ROOT + 'market/trades?instId=' + ASSET + '&limit=1',
  ROOT + 'market/trades?instId=' + ASSET + '&limit=5',
]);
const weights = new Map([
  ['d1-okx.json', '../forward/weights/okx.json'],
  ['d6-okx.json', '../d6/weights/okx.json'],
  ['local-okx.json', '../d6/local_weights/okx.json'],
]);
const sha = value => createHash('sha256').update(value).digest('hex');

const local = async (url) => {
  const name = url.pathname.split('/').at(-1);
  assert(weights.has(name));
  return new Response(await readFile(new URL(weights.get(name), import.meta.url)));
};

async function getWeights() {
  return Promise.all([loadDirection(VENUE, local), loadD6(VENUE, local), loadLocal(VENUE, local)]);
}

function derive(snapshot, start, models) {
  const {bars, asOf} = snapshot;
  const [m1, m6, ml] = models;
  const d1 = direction(VENUE, bars, asOf, m1);
  const d6 = predictD6(VENUE, bars, asOf, m6);
  const recent = predictLocal(VENUE, bars, asOf, ml);
  const context = contextFor(bars);
  const guard = guardLocal({...d1, d6, local: recent, context}, start);
  return {bar:d1.t, d1:d1.directions, g2:guard.shown, context, d1Scores:d1.scores,
    d6Scores:d6.scores, localScores:recent.scores, g2Reasons:guard.reasons,
    hourSide:Math.sign(context.hour)};
}

export async function issue(bar) {
  const requestSet = new Set([...URLS, candleURL(bar)]);
  const models = await getWeights();
  const pages = [];
  async function collect(url, options = {}) {
    assert(requestSet.has(url), 'unexpected source');
    const requested = Date.now();
    const response = await fetch(url, options);
    if (response.status !== 200 || response.redirected) {
      throw new Error('market HTTP ' + response.status);
    }
    const body = await response.text();
    const received = Date.now();
    assert(body.length < 140000 && requested < bar+90000);
    pages.push({url, requested, received, status:response.status, body, sha256:sha(body)});
    return new Response(body);
  }
  const snapshot = await directionMarket(VENUE, collect);
  assert.equal(snapshot.bars.at(-1).t, bar);
  // Validate that the models and closed series are ready before requesting the origin.
  direction(VENUE, snapshot.bars, snapshot.asOf, models[0]);
  const start = await quote(VENUE, collect);
  const baseline = derive(snapshot, start, models);
  const verifyAt = exchangeTime(VENUE, collect);
  assert(start.t >= bar && start.t <= start.receivedAt && start.receivedAt <= verifyAt &&
    start.trade_id > 0 && verifyAt - start.t <= 5_000 && verifyAt < bar+90_000);
  return {start, baseline, pages, quoteCheckedAt:verifyAt};
}

const candleURL = bar => ROOT+'market/candles?instId='+ASSET+'&bar=5m&after='+bar+'&limit=289';

function parsePage(p) {
  assert.equal(p.sha256, sha(p.body));
  assert(p.status===200 && p.requested<=p.received);
  const doc = JSON.parse(p.body);
  assert(doc.code === '0' && Array.isArray(doc.data));
  return doc.data;
}

export async function verify(item) {
  const {bar, issueAt, baseline, start, pages} = item;
  const [t1, candles, t2, ...origin] = pages;
  assert.equal(t1.url, ROOT+'public/time');
  assert.equal(candles.url, candleURL(bar));
  assert.equal(t2.url, t1.url);
  assert(origin.length>0 && pages.every((p,i) => p.requested>=bar &&
    p.received<=item.deviceIssueMs && (!i || p.requested>=pages[i-1].received)));
  const asOf = Number(parsePage(t2)[0].ts);
  assert(bar <= Number(parsePage(t1)[0].ts) && asOf>=bar && asOf<=start.receivedAt);
  const c = parsePage(candles);
  assert.equal(c.length,289);
  const bars = c.reverse().map((row,i) => {
    const [open,high,low,close] = row.slice(1,5).map(Number);
    const t = Number(row[0])+300000, volume = Number(row[6]);
    const mean = Number(row[7])/volume;
    assert(row[8]==='1' && t===bar+(i-288)*300000 &&
      [open,high,low,close,volume].every(x=>Number.isFinite(x)&&x>0) &&
      low<=Math.min(open,close) && high>=Math.max(open,close) && mean>=low-.01 && mean<=high+.01);
    return {t,open,high,low,close,volume};
  });
  const ticks = origin.flatMap(p=>{
    assert(URLS.has(p.url) && p.url.includes('market/trades'));
    return parsePage(p);
  });
  assert(ticks.length>=1 && ticks.every(t=>t.instId===ASSET));
  const last = ticks.reduce((a,b)=>+a.tradeId>=+b.tradeId?a:b);
  assert.equal(start.trade_id, +last.tradeId);
  assert.deepEqual([start.venue,start.t,start.price],[VENUE,+last.ts,+last.px]);
  assert(start.t>=bar && start.t<=start.receivedAt && start.receivedAt<=issueAt &&
    issueAt-start.t<=5000 && issueAt<bar+90000);
  const cal = start.clock;
  assert.equal(cal.serverAt,asOf);
  assert(cal.deviceClockSentAt<=t2.requested && cal.deviceClockReceivedAt>=t2.received &&
    cal.deviceClockReceivedAt<=cal.deviceReceivedAt &&
    cal.deviceReceivedAt<=item.deviceIssueMs && cal.roundTripMs>=0 && cal.roundTripMs<=2500);
  // The Python issue clock uses the recorded projection at quote receipt plus elapsed device time.
  assert.equal(issueAt,start.receivedAt+item.deviceIssueMs-cal.deviceReceivedAt);
  assert.deepEqual(derive({bars,asOf},start,await getWeights()),baseline);
}

if(process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    if(process.argv[2]==='verify') {
      for(const file of process.argv.slice(3)) {
        await verify(JSON.parse(await readFile(file,'utf8')));
      }
      console.log('OK frozen baselines, quotes and clock');
    } else {
      const bar = Number(process.argv[2]);
      assert(Number.isSafeInteger(bar) && bar%300000===0 && bar>Date.now()-90000);
      console.log(JSON.stringify(await issue(bar)));
    }
  } catch(e) {
    console.error(e.message);
    process.exitCode = /^market HTTP (401|403|418|451)$/.test(e.message) ? 3 : 1;
  }
}
