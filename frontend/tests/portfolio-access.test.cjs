const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync(require('node:path').join(__dirname,'../dist/portfolio.js'),'utf8');

function setup(api){
 const storage=new Map([['aqua-studio-v1','old shared cache']]);
 const ctx=vm.createContext({structuredClone,console,document:{addEventListener(){}},
  account:{user:{id:'member',role:'viewer',permissions:['projects.read']}},
  can:()=>false,projectGroups:{hidden:[{id:'secret',engineering_id:'hidden',name:'Private',_serverRevision:1}]},
  assetGroups:{hidden:[{id:'old-private-file',engineering_id:'hidden'}]},logGroups:{},
  STORY_CONTENT:{characters:[],projects:[]},activeEngineeringId:'hidden',state:{},
  localStorage:{getItem:key=>storage.get(key)||null,setItem:(key,value)=>storage.set(key,value),removeItem:key=>storage.delete(key)},
  api,$:()=>null,location:{hash:''},EngineeringList:{},
 });
 vm.runInContext(source,ctx);
 return {ctx,storage,read:expr=>JSON.parse(vm.runInContext('JSON.stringify('+expr+')',ctx))};
}

test('loading allowed engineering clears other account projects and local assets',async()=>{
 const {ctx,storage,read}=setup(async path=>({items:path==='/engineering-projects'?[{id:'allowed'}]:[{id:'visible',engineering_id:'allowed',name:'Visible',_serverRevision:1}]}));
 await vm.runInContext('loadPortfolio()',ctx);
 assert.deepEqual(read('engineeringProjects.map(e=>e.id)'),['allowed']);
 assert.deepEqual(read('allVideoProjects().map(p=>p.id)'),['visible']);
 assert.deepEqual(read('assetGroups'),{});
 assert.equal(ctx.activeEngineeringId,'allowed');
 assert.equal(storage.has('aqua-studio-v1'),false);
 assert.equal(storage.get('kaka-local-data:member').includes('Private'),false);
 vm.runInContext('clearPortfolioView()',ctx);
 assert.deepEqual(read('allVideoProjects()'),[]);
 assert.deepEqual(read('engineeringProjects'),[]);
});

test('no assigned engineerings yields no fallback aquarium content',async()=>{
 const {ctx,read}=setup(async()=>({items:[]}));
 await vm.runInContext('loadPortfolio()',ctx);
 assert.equal(ctx.activeEngineeringId,'');
 assert.deepEqual(read('allVideoProjects()'),[]);
 assert.deepEqual(read('STORY_CONTENT.characters'),[]);
});

test('a response from an old login is discarded after account switch',async()=>{
 let resolveProjects;
 const {ctx,read}=setup(path=>path==='/engineering-projects'?Promise.resolve({items:[{id:'allowed'}]}):new Promise(resolve=>{resolveProjects=resolve}));
 const pending=vm.runInContext('loadPortfolio()',ctx);
 await new Promise(resolve=>setImmediate(resolve));
 ctx.account.user={id:'another-user',role:'viewer',permissions:['projects.read']};
 vm.runInContext('clearPortfolioView()',ctx);
 resolveProjects({items:[{id:'old-user-project',engineering_id:'allowed'}]});
 await pending;
 assert.deepEqual(read('allVideoProjects()'),[]);
 assert.deepEqual(read('engineeringProjects'),[]);
});
