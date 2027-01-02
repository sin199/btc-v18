const paths={
  board:'<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  history:'M3 11a9 9 0 1 1 2 7M3 4v7h6m3-4v5l3 2',
  validation:'M4 19V9m5 10V4m5 15v-7m5 7V6',
  live:'M2 12h5l3-9 4 18 3-9h5',
  replay:'M3 12a9 9 0 1 0 3-6.6L3 8m0-5v5h5m3 0v8l5-4z',
  clock:'<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.4 2.2"/>',
  moon:'M21 13a9 9 0 1 1-10-10 8 8 0 0 0 10 10Z',
  sun:'<circle cx="12" cy="12" r="4"/><path d="M12 1v3m11 8h-3M1 12h3m8 11v-3M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2"/>',
  info:'<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-9v.5"/>',
  help:'<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 1 1 4.5 2.6q-1.5.7-1.5 2.2m0 3v.1"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="2.5"/><path d="M7 3v4m10-4v4M3 10h18"/>',
  chart:'M5 3v3m0 10v4m7-18v9m0 6v5m7-18v4m0 6v5M3 6h4v10H3zm7 5h4v6h-4zm7-3h4v6h-4z',
  layers:'M4 7h7m5 0h4M4 17h3m5 0h8M12 5h4v4h-4zM7 15h4v4H7z',
  expand:'M3 9V3h6m6 0h6v6m0 6v6h-6M3 15v6h6',
  shrink:'M9 3v6H3m18 0h-6V3M9 21v-6H3m12 6v-6h6',
  prev:'M19 5 8 12l11 7zM5 5v14',next:'M5 5l11 7-11 7zM19 5v14',
  play:'<path d="M7 4v16l13-8Z" fill="currentColor" stroke="currentColor"/>',
  pause:'M8 5v14m8-14v14',
  target:'<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  list:'M9 5h12M9 12h12M9 19h12M3 5h1M3 12h1M3 19h1',
  down:'M3 6l6 6 4-4 8 9m-6 0h6v-6',up:'M3 17l6-6 4 4 8-9m-6 0h6v6',
  quiet:'M4 9h16M4 15h16',
  check:'M4 12l5 5L20 6',close:'M6 6l12 12M6 18 18 6',
  tick:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  cross:'<circle cx="12" cy="12" r="9"/><path d="m9 9 6 6m-6 0 6-6"/>',
  radio:'<circle cx="12" cy="12" r="2"/><path d="M8 7a6.5 6.5 0 0 0 0 10m8-10a6.5 6.5 0 0 1 0 10M5 4a11 11 0 0 0 0 16M19 4a11 11 0 0 1 0 16"/>',
  save:'M3 15v4a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-4M12 3v12m-5-5 5 5 5-5',
  book:'M6 3h14v18H6a3 3 0 0 1-3-3V6a3 3 0 0 1 3-3Zm-3 15a3 3 0 0 1 3-3h14M8 8h7',
  shield:'M12 2 4 5v6q0 7 8 11 8-4 8-11V5zM8 11l3 3 5-6',
  alert:'M12 3 2 21h20zM12 10v4m0 3v.1',
  swap:'M6 5h12l-3-3m3 17H6l3 3M3 9v6m18-6v6',
  coin:'<circle cx="12" cy="12" r="12" fill="#fa9420" stroke="none"/><path transform="rotate(14 12 12)" d="M7 6.8h6.7c4.6 0 4.6 4.8 0 4.8H9m0 0h5c5.6 0 5.6 5.6 0 5.6H7M9 7v10M10.7 4.5v2m3-2v2m-3 11v2m3-2v2" stroke="white" stroke-width="1.8"/>'
};
const icon=(key,size=18)=>`<svg class="ico" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${key==='pause'?4:1.85}" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">${paths[key]?.startsWith('<')?paths[key]:'<path d="'+paths[key]+'"/>'}</svg>`;
const $=id=>document.getElementById(id);
function fill(id,html) { const e=$(id); if(e._value!==html) {e.innerHTML=html;e._value=html;} }
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(n,d=1)=>n==null||!Number.isFinite(+n)?'—':Number(n).toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d});
const sign=(n,d=2)=>(n>0?'+':'')+fmt(n,d);
const pct=(x,d=2)=>Number.isFinite(x)?fmt(100*x,d)+'%':'—';
const bj=t=>new Date(t+28800000).toISOString();
const time=(t,sec=false)=>t?bj(t).slice(11,sec?19:16):'—';
const day=t=>t?bj(t).slice(0,10):'—';
const stamp=t=>t?day(t)+' '+time(t,true):'—';
const dir=v=>v===1?'偏多':v===-1?'偏空':'观望';
const tone=v=>v>0?'pos':v<0?'neg':'neutral';
const trend=v=>v>0?'up':v<0?'down':'quiet';
const badge=(v,compact=false)=>`<span class="side ${tone(v)}">${compact?'':icon(trend(v),16)}${dir(v)}</span>`;
const action=(key,name,cls='',other='')=>`<button data-do="${key}" class="${cls}" ${other}>${name}</button>`;
const tool=(key,svg,name,cls='icon',other='')=>action(key,icon(svg,19),cls,`aria-label="${name}" title="${name}" ${other}`);
const select=(id,label,items,value)=>`<select id="${id}" aria-label="${label}">${items.map(([k,s])=>`<option value="${k}" ${String(k)===String(value)?'selected':''}>${s}</option>`).join('')}</select>`;
