// Post-freeze diagnostic. Run node native.cjs [output directory] [onset directory].
// Native Radar asks about crossing a rolling 1h threshold, not the time of a pivot.
// The same event on V15 is an extra diagnostic. V15 itself scores T -> T+30 direction.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {createHash} = require('node:crypto');
const {gunzipSync} = require('node:zlib');
const dir = path.resolve(process.argv[3] || __dirname);
const output = path.resolve(process.argv[2] || path.join(dir, 'results'));
const step = 300000, origin = Date.UTC(2025, 11, 16);
function read(name, digest) {
  const buf = fs.readFileSync(path.join(dir, name));
  assert.equal(createHash('sha256').update(buf).digest('hex'), digest, name);
  return name.endsWith('.gz') ? gunzipSync(buf) : buf;
}
const src = read('../../v21-board/public/legacy.mjs',
  '0e94941b5ed66869680571950cd8ee1a06040d3b9337a97c8c8d25fcfbb40439').toString();
const defs = src.slice(src.indexOf('function shock('), src.indexOf('function swing('));
const {shock,episode,crossed} = new Function('sign', defs+'\nreturn {shock,episode,crossed}')(Math.sign);
const frozen = read('locked.csv.gz',
  '0df1168a045868408ac30d1bac4d25eb593b08fdd696146a9c1443f8ae6e5a0e').toString().trim().split(/\r?\n/);
const header = frozen.shift().split(',');
const keys = ['venue','period','t','Radar','V15','trend'].map(k => header.indexOf(k));
assert(keys.every(n => n >= 0));

function candles(venue) {
  const bn = venue === 'bn';
  const buf = bn ? read('../../../binance.bin',
    'b6459caaea1f3a2dd162b1b13cc083129e080229901d9a81e201bd9b0fa3ee5f')
    : read('../../../okx.bin','5c453132c79422a9dd58ff3800177fc7affdaddfd93f758fbc6e97681c538e82');
  const width = bn ? 10 : 9;
  const xs = [];
  function append(t, c) {
    assert.equal(t, origin + step * (xs.length+1));
    assert(Number.isFinite(c) && c > 0);
    xs.push({t,c});
  }
  for (let off = 0; off < buf.length; off += width*8)
    append(buf.readDoubleLE(off)+step, buf.readDoubleLE(off+32));
  const csv = read('../d8/flow/inputs/'+venue+'.csv.gz', bn ?
    'dc34ad9dfac6a45aac854294ec487ce710efadba669325c015efbed3b1cff490' :
    'a58de07eed551a3a5255f8642ec55ec467cf68fd357a6156a2951c919aee041d').toString().trim().split(/\r?\n/);
  assert.equal(csv.shift(), 't,open,high,low,close,volume,quote,buy,index,mark');
  for (const line of csv) {
    const [t,,,,c] = line.split(',');
    append(+t,+c);
  }
  return xs;
}

// Original settleLaunch: both tests must hold on the same bar. No T+2/T+5 delay.
function launch(xs, i, s) {
  assert(i >= 24 && i+6 < xs.length);
  for (let j = i+1; j <= i+6; j++)
    if (episode(xs,j) === s && crossed(xs,i,j,s)) return j;
  return null;
}
for (const s of [-1,1]) {
  const xs = Array.from({length:32}, () => ({c:10000}));
  xs[30].c += s*100;
  assert.equal(launch(xs,24,s),30); // exactly 1%, last allowed bar
  assert.equal(launch(xs,24,-s),null);
  xs[24].c += s*81;
  assert.equal(launch(xs,24,s),null); // new shock but too little beyond T
  xs[24].c = 10000;
  xs[18].c += s*100;
  assert.equal(launch(xs,24,s),null); // another shock exactly 12 bars earlier
}

const detail = [], groups = [];
for (const venue of ['bn','okx']) {
  const xs = candles(venue);
  for (const period of ['90d','recent']) {
    let last = null, n = 0;
    for (const line of frozen) {
      const cells = line.split(',');
      const [v,p,stamp,radar,v15,trend] = keys.map(k => cells[k]);
      if (v !== venue || p !== period) continue;
      const t = +stamp, i = (t-origin)/step-1;
      assert.equal(xs[i].t,t);
      if (last !== null) assert.equal(t,last+step);
      last = t;
      n++;
      const price = xs[i].c;
      assert.equal(Math.sign(price-xs[i-12].c) === +trend,true);
      if (!+radar && !+v15) continue;
      assert(!(+radar && +v15));
      const model = +radar ? 'Radar' : 'V15', s = +radar || +v15;
      assert(Math.abs(s) === 1);
      if (+radar) {
        assert.equal(shock(xs,i),0);
        for (let k = i-12; k < i; k++) assert.notEqual(shock(xs,k),s);
      }
      const j = launch(xs,i,s);
      const bp = (a,b) => s*10000*(xs[b].c-xs[a].c)/xs[a].c;
      const end30_bp = bp(i,i+6);
      detail.push({venue,period,model,t,s,price,pre30_bp:bp(i-6,i),pre60_bp:bp(i-12,i),
        end30_bp,launch_hit:+(j!==null),launch_t:j ? xs[j].t : null,
        lead_min:j ? 5*(j-i) : null,launch_price:j ? xs[j].c : null,
        // At the eventual threshold bar j, the rolling base is j-12, not i-12.
        // This field depends on j and is only available after settlement.
        base_to_T_bp:j ? bp(j-12,i) : null,T_to_launch_bp:j ? bp(i,j) : null,
        launch_1h_bp:j ? bp(j-12,j) : null,
        native_hit:model === 'Radar' ? +(j!==null) : +(end30_bp>0)});
    }
    assert.equal(n, period === '90d' ? 25891 : 4164);
    for (const model of ['Radar','V15']) for (const side of [0,1,-1]) {
      const a = detail.filter(r => r.venue === venue && r.period === period &&
        r.model === model && (!side || r.s === side));
      const h = a.filter(r => r.launch_hit);
      const g = {venue,period,model,side,alerts:a.length,native_hits:a.filter(r => r.native_hit).length,
        launch_hits:h.length,launch_pct:100*h.length/a.length};
      for (const field of ['lead_min','pre30_bp','pre60_bp','base_to_T_bp','T_to_launch_bp']) {
        const b = h.map(r => r[field]).sort((x,y) => x-y);
        g['hit_median_'+field] = b.length ? (b[(b.length-1)>>1]+b[b.length>>1])/2 : null;
        if (field !== 'lead_min') g['hit_positive_'+field] = b.filter(x => x>0).length;
      }
      g.hit_both_positive = h.filter(r => r.pre30_bp>0 && r.pre60_bp>0).length;
      g.hit_base_ge50bp = h.filter(r => r.base_to_T_bp>=50-1e-9).length;
      groups.push(g);
    }
  }
}

function write(name,rows) {
  const cols = Object.keys(rows[0]);
  const csv = [cols.join(',')];
  for (const row of rows) csv.push(cols.map(k => {
    const value = row[k];
    if (value === null) return '';
    if (typeof value === 'string') return value;
    assert(Number.isFinite(value));
    return Number.isInteger(value) ? value : +value.toFixed(8);
  }).join(','));
  fs.mkdirSync(output, {recursive:true});
  fs.writeFileSync(path.join(output,name),csv.join('\n')+'\n');
}
write('native-detail.csv', detail);
write('native-summary.csv', groups);
