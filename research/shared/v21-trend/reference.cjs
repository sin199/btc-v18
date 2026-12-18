// Cross-check decisions against the fixed historical engine using only OHLCV and taker flow.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const {execFileSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const source = execFileSync('git',['show',
    '24c949d38e00ae6fd6a97fd3a777c15f384f30eb:versions/v16/src/trend.js'], {cwd:__dirname});
const oid = createHash('sha1').update('blob '+source.length+'\0').update(source).digest('hex');
assert.equal(oid,'d83d53d0fe754fa51950882390a7268fc0fcf15b');
const [base, first, rows] = process.argv.slice(2).map(Number);
const F=300000,H=12*F;
const bytes = fs.readFileSync(0);
const tape = new Float64Array(bytes.buffer,bytes.byteOffset,bytes.length/8);
assert.equal(tape.length,rows*6+rows/6);
function bars(n) {
  const result=[];
  for(let i=0; i<rows; i+=n) {
    let h=-Infinity,l=Infinity,v=0,buy=0;
    for(let k=6*i;k<6*(i+n);k+=6) {
      h=Math.max(h,tape[k+1]);l=Math.min(l,tape[k+2]);v+=tape[k+4];buy+=tape[k+5];
    }
    result.push({t:base+i*F,o:tape[6*i],c:tape[6*(i+n)-3],h,l,v,buy});
  }
  return result;
}
const spot=Array.from({length:rows/12},(_,j)=>({
  t:base+j*H,v:tape[6*rows+j*2],buy:tape[6*rows+j*2+1]}));
const input={start:first,cut:base+F*rows,quarter:bars(3),hour:bars(12),four:bars(48),day:bars(288),spot};
const denied = new Set();
for (let j=3;j<spot.length;j++) {
  const valid = xs=>xs.slice(j-3,j+1).every(x=>x.v>0&&x.buy>=0&&x.buy<=x.v);
  if(!valid(spot)||!valid(input.hour)) denied.add(base+(j+1)*H);
}
const results={};
for(const name of ['Trend','NoFlow']) {
  // No spot OHLC is used. Validate the four flow hours above, leaving
  // trend features, timers, exit order, triggers and stop rounding untouched.
  let code=source.toString();
  for(const [find,replace] of [
    ['[hour,H,true],[spot,H,true]','[hour,H]'],
    ['if(h.spot*s<=0||h.perp*s<=0)',name==='Trend'?
     'if(denied.has(h.t)||h.spot*s<=0||h.perp*s<=0)':'if(false)']
  ]){
    assert.equal(code.split(find).length,2);
    code=code.replace(find,replace);
  }
  const V16=new Function('denied',code+';return V16;')(denied);
  let previous=null;
  const updates=[];
  const {events,last}=V16.run(input,f=>{
    if(f.live && previous && f.live.stop!==previous.stop)
      updates.push([f.live.t,f.t,f.live.stop,f.live.best]);
    previous=f.live;
  });
  assert.equal(last.live,null);
  results[name]={events,updates};
}
process.stdout.write(JSON.stringify(results));
