// Only the self-contained page is served. No asset listing or API proxy.
const http=require('node:http')
const fs=require('node:fs')
const port=Number(process.argv[2]||3000)
const page=__dirname+'/BTC-Plus.html'
fs.accessSync(page,fs.constants.R_OK)
http.createServer((req,res)=>{
  if(!['GET','HEAD'].includes(req.method)||!['/','/index.html','/BTC-Plus.html'].includes(req.url.split('?')[0])){
    res.writeHead(404);res.end();return
  }
  fs.readFile(page,(err,html)=>{
    if(err){res.writeHead(503);res.end();return}
    res.writeHead(200,{'content-type':'text/html; charset=utf-8','cache-control':'no-store',
      'x-content-type-options':'nosniff','referrer-policy':'no-referrer'})
    res.end(req.method==='HEAD'?undefined:html)
  })
}).listen(port,'0.0.0.0')
