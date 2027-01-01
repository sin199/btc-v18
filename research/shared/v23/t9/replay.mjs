import {readFileSync} from 'node:fs';
import {createTracker,compare} from './trend.mjs';
const {venue,rows}=JSON.parse(readFileSync(0,'utf8'));
const next=createTracker(venue),events=[],locked=[];
for (const [t,high,low,close,volume,...votes] of rows){
  const signal=next({t,high,low,close,volume,venue},t);
  if(signal?.start===t) events.push(signal);
  if(votes.length){
    if(votes.length!==3) throw Error('horizons');
    locked.push([t,signal?.start??0,signal?.side??0,...votes.flatMap(side=>{
      const {g2,t9,w}=compare(side,signal);
      return [g2,t9,w];
    })]);
  }
}
process.stdout.write(JSON.stringify({events,locked}));
