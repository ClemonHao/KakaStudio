const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync(require('node:path').join(__dirname,'../dist/director-embed.js'),'utf8');
function setup(shotKey){
 const listeners=new Map(),sent=[],downloads=[];
 const buttons=['export-json','capture-png'].map(action=>({dataset:{directorCommand:action},disabled:true}));
 const frame={contentWindow:{postMessage:m=>sent.push(m)},remove(){this.removed=true;}};
 const status={textContent:''},select={},fullscreen={},preview={hidden:true},img={};
 const root={dataset:{shot:'0',...(shotKey?{shotKey}:{})},querySelector:s=>({'iframe':frame,'[data-director-status]':status,'[data-director-shot]':select,'[data-director-fullscreen]':fullscreen,'[data-director-preview]':preview,'[data-director-preview] img':img}[s]),querySelectorAll:()=>buttons};
 const ctx={window:{addEventListener:(t,f)=>listeners.set(t,f),removeEventListener:t=>listeners.delete(t)},document:{getElementById:()=>root,createElement:()=>({click(){downloads.push(this);}})},location:{origin:'http://local.test',hash:'#project/p/3D/0'},crypto:require('node:crypto').webcrypto,Blob,ArrayBuffer,Uint8Array,URL:{createObjectURL:()=> 'blob:test',revokeObjectURL(){}},setTimeout:()=>1,clearTimeout(){}};
 vm.runInNewContext(source,ctx);ctx.window.DirectorEmbed.mount({ownerId:'u1',projectId:'p'});
 const session=new URL(frame.src,'http://local.test').searchParams.get('session');
 const receive=(data,overrides={})=>listeners.get('message')?.({origin:ctx.location.origin,source:frame.contentWindow,data:{protocol:'kaka-director/v1',session,...data},...overrides});
 return {api:ctx.window.DirectorEmbed,frame,buttons,status,sent,downloads,receive,listeners};
}
test('director rejects foreign origins, other windows and stale sessions before initialization',()=>{
 const s=setup();s.receive({type:'ready'},{origin:'http://foreign.test'});s.receive({type:'ready'},{source:{}});s.receive({type:'ready',session:'old'});assert.equal(s.sent.length,0);assert.equal(s.buttons[0].disabled,true);
 s.receive({type:'ready'});assert.equal(s.sent[0].type,'init');assert.deepEqual(JSON.parse(s.sent[0].scope),['u1','p','0']);assert.equal(s.buttons[0].disabled,false);s.api.destroy();
});
test('exports require matching requests and kinds; destruction cancels late messages',()=>{
 const s=setup();s.receive({type:'ready'});s.buttons[0].onclick();const request=s.sent.at(-1);assert.equal(request.action,'export-json');assert.equal(s.buttons[1].disabled,true);
 s.receive({type:'artifact',kind:'json',requestId:'unknown',document:{}});assert.equal(s.downloads.length,0);
 s.receive({type:'artifact',kind:'json',requestId:request.requestId,document:{version:1,entities:[]}});assert.equal(s.downloads.length,1);assert.match(s.downloads[0].download,/p-shot-1-\d+\.json$/);
 s.api.destroy();assert.equal(s.frame.removed,true);assert.equal(s.listeners.size,0);s.receive({type:'ready'});assert.equal(s.downloads.length,1);
});


test('director scopes drafts to stable shot identity after renumbering',()=>{
 const s=setup('shot-stable-identity');s.receive({type:'ready'});
 assert.deepEqual(JSON.parse(s.sent[0].scope),['u1','p','shot-stable-identity']);s.api.destroy();
});
