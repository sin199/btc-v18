import http from 'node:http';
import site from '../worker/index.js';
const port=Number(process.env.PORT||process.argv[process.argv.indexOf('--port')+1]);
if(!Number.isInteger(port)||port<1)throw Error('Specify a port for the Sites preview');
http.createServer(async(req,res)=>{
 try {
  const reply=await site.fetch(new Request(new URL(req.url,'http://localhost:'+port),{method:req.method}));
  res.writeHead(reply.status,Object.fromEntries(reply.headers));
  res.end(new Uint8Array(await reply.arrayBuffer()));
 } catch {res.writeHead(503);res.end()}
}).listen(port,'127.0.0.1');
