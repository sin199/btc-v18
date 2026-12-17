import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
const load=name=>readFileSync('src/'+name,'utf8');
const v15=load('muse-v15.txt');
const pick=(s,a,b)=>{
 const start=s.indexOf(a),end=s.indexOf(b,start+1);
 if(start<0||end<=start)throw Error('Cannot isolate '+a);
 return s.slice(start,end)
}
const cut=(a,b)=>pick(v15,a,b);
const seed=load('binance-volume.json');
if(createHash('sha256').update(seed).digest('hex')!=='43044a92b20ef441c3026200d8586b9ca8a1b796b90bdfdd676c92cf83bceb68')throw Error('Binance volume seed mismatch');
const tools=load('display.js');
const formulas=[
 cut('const KEY=','const MARKET='),"const MARKET='BTCUSDT',TTL=90000,NK=16;",
 cut('const MODEL=','const SEED='),'const SEED='+seed+';',
 cut('function shortDmi','const PATHS='),cut('function parseTime','function candles'),
 cut('function combine','function ofiFor'),cut('function safeBook','async function snapshot').replaceAll(' 张',' BTC'),
 cut('const mean=a=>','async function attachShadow'),
 load('binance.js')
].join('\n');
const render=[
 pick(tools,'const $=','let source='),
 pick(tools,'function inspect','function clearView')
  .replace('why:a.why,price:b.c','why:a.why,sweep:swing(xs,i),price:b.c')
  .replace("fact('触发收盘价',money(r.price)+' USDT')+fact('波动参考'", "'<div data-pair=\"'+r.t+'\">'+pairDetails(r)+'</div>'+fact('触发收盘价',money(r.price)+' USDT')+fact('波动参考'")
  .replace("const review=cut+F+15000","const review=cut+F+1300")
  .replace("bj(q.at).slice(5)","bj(q.at)"),
 load('daily.js')
  .replace("read('hist-'+kind+'-'+end)","read('hist-'+kind+'-'+end+'-'+n)")
  .replace("v14.checked." ,"v15.binance.checked.").replaceAll('readOKX','readBinance')
  .replace('return {left,stop,rows:', 'return {left,stop,xs,rows:')
  .replace('dailyList(list);','dailyList(list);pairedStats();'),
 load('v17.js'),load('v17-book.js'),'const pullModel='+load('v17-bn.json')+';',load('v17-ui.js'),
 load('trend.js'),load('trend-feed.js'),load('trend-ui.js'),load('v15-ui.js')
].join('\n');
export const binance=load('v15.html')
 .replace('<!--TREND_CARD-->',()=>load('trend-card.html'))
 .replace('<!--TREND_BODY-->',()=>load('trend-body.html').replace('<!--HISTORY-->',load('trend-history.html')))
  .replace('<!--CONFIRM_BODY-->',()=>load('v17-body.html'))
 .replace('<!--CONFIRM_CARD-->',()=>load('v17-card.html'))
 .replace('/*THEME*/',()=>load('style.css')+load('v15.css')+load('v17.css'))
 .replace('/*CODE*/',()=>formulas+'\n'+render);
export const kronosWorker=[
 "'use strict';",cut('const WASMDOT=','const fixture='),cut('const smallSpec=','function weights('),
 cut('function denseKernel()','const {Worker,isMainThread').replace("Buffer.from(WASMDOT,'base64')","Uint8Array.from(atob(WASMDOT),c=>c.charCodeAt(0))"),
 load('k-worker.js')
].join('\n')
