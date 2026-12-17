function inspect(z){
 const {xs,hs,cut}=z,hh=trends(hs,18),from=xs.length-72,all=tape14(xs,hh,from-6,MODEL),last=all.at(-1),rows=[],warnings=[];
 for(let i=from;i<xs.length;i++){
  const a=all[i],b=xs[i];
  if(a.radar&&!a.call&&!all.slice(i-6,i).some(v=>v.call)){
   let lead=0;
   for(let j=i+1;j<=i+6&&j<xs.length;j++)if(episode(xs,j)===a.radar&&crossed(xs,i,j,a.radar)){lead=5*(j-i);break}
   warnings.unshift({t:a.t,due:a.t+6*F,s:a.radar,price:b.c,lead,seen:cut>=a.t+6*F})
  }
  if(!a.call)continue;
  const s=a.call,{limit,band}=levels(b,a,.1,s),finish=xs[i+6]?.c;
  const risk=monitor(xs,i,xs.length-1,s,limit,j=>all[j].raw);
  rows.unshift({t:a.t,due:a.t+6*F,s,why:a.why,price:b.c,limit,band,finish,...risk})
 }
 const r=rows[0],active=r&&r.due>cut&&!r.lost?r:null;
 const hourly=hh.get(Math.floor(cut/H)*H);
 const w=warnings[0],watch=w&&w.due>cut&&!w.lead&&(!r||w.t>r.t)?w:null;
 return {last,rows,active,hourly,watch,warnings}
}
