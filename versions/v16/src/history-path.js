// Only closed historical slices of the same OKX markets used by V14.
function historyPath(key,now=Date.now()){
 const match=/^hist-(swap|hour|idx|mark)-(\d{13})$/.exec(key);
 if(!match)return null;
 const [,kind,end]=match,t=Number(end),hour=kind==='hour';
 if(t%(hour?3600000:300000)||t<now-31*86400000||t>now+5000)return null;
 const feed=kind==='idx'?'index-':kind==='mark'?'mark-price-':'';
 const pair=kind==='idx'?'BTC-USDT':'BTC-USDT-SWAP';
 return 'market/history-'+feed+'candles?instId='+pair+'&bar='+(hour?'1H':'5m')+'&limit=300&after='+end
}
