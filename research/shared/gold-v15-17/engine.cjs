const fs=require('node:fs')
const source=require('./legacy.cjs')+'\n'+fs.readFileSync(__dirname+'/model.js','utf8')
const Gold=new Function(source+';return Gold')()
module.exports={source,Gold}
if(require.main===module){
 const tape=JSON.parse(fs.readFileSync(process.argv[2]))
 const m=JSON.parse(fs.readFileSync(0,'utf8'))
 const features=[]
 const frames=Gold.run(tape,m,(t,j,x,sigma,s)=>features.push([t,sigma,s,...x]))
 console.log(JSON.stringify(m.v17?frames:features))
}
