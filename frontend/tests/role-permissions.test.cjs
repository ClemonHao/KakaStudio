const test=require('node:test');
const assert=require('node:assert/strict');
const matrix=require('../dist/role-permissions.js');
const catalog=()=>({can_edit_roles:true,permissions:{'projects.write':'编辑项目'},roles:{
 viewer:{label:'只读成员',permissions:[],revision:1,editable:true,locked_permissions:['engineering.manage']},
 operator:{label:'制作人员',permissions:['projects.write'],revision:1,editable:true,locked_permissions:[]},
 admin:{label:'管理员',permissions:['projects.write'],revision:1,editable:false,locked_permissions:['projects.write']}
}});

test('a delayed catalog read cannot undo a newer successful role change',()=>{
 const current=catalog(),incoming=catalog();
 current.roles.viewer={...current.roles.viewer,revision:3,permissions:['projects.write']};
 incoming.roles.operator={...incoming.roles.operator,revision:2,permissions:[]};
 const merged=matrix.mergeCatalog(current,incoming);
 assert.equal(merged.roles.viewer.revision,3);
 assert.deepEqual(merged.roles.viewer.permissions,['projects.write']);
 assert.equal(merged.roles.operator.revision,2);
 assert.deepEqual(merged.roles.operator.permissions,[]);
 assert.equal(incoming.roles.viewer.revision,1);
 assert.equal(current.roles.operator.revision,1);
});

test('permission controls respect administrator and per-role locked cells',()=>{
 const data=catalog();
 assert.equal(matrix.editable(data,'viewer','projects.write'),true);
 assert.equal(matrix.editable(data,'viewer','engineering.manage'),false);
 assert.equal(matrix.editable(data,'admin','projects.write'),false);
 data.can_edit_roles=false;
 assert.equal(matrix.editable(data,'operator','projects.write'),false);
});

test('matrix buttons identify role and permission and expose their toggled state',()=>{
 const html=matrix.render(catalog());
 assert.match(html,/data-role-permission="projects.write" data-permission-role="viewer" aria-pressed="false"/);
 assert.match(html,/data-role-permission="projects.write" data-permission-role="operator" aria-pressed="true"/);
 assert.match(html,/aria-label="只读成员 · 编辑项目，当前为只读模式，请先进入修改模式"/);
 assert.match(html,/aria-label="制作人员 · 编辑项目，当前为只读模式，请先进入修改模式"/);
 assert.match(html,/id="role-permission-mode-toggle"[^>]*aria-pressed="false"/);
 const controls=[...html.matchAll(/<button[^>]*data-role-permission=[^>]+>/g)];
 assert.equal(controls.length,3);
 assert.ok(controls.every(([markup])=>markup.includes(' disabled')));
 assert.match(html,/scope="row"/);
});

function fakeNode(dataset={}){
 return {dataset,attributes:{},isConnected:true,hidden:false,disabled:false,textContent:'',
  classList:{toggle(){}},setAttribute(name,value){this.attributes[name]=value;},
  closest(selector){if(selector==='#role-permission-mode-toggle')return this.kind==='mode'?this:null;
   if(selector==='[data-role-permission]')return this.dataset.rolePermission?this:null;return null;}};
}
async function mounted(t,patchHandler){
 matrix.destroy();
 const previous=global.document,mode=fakeNode();mode.kind='mode';
 const feedback=fakeNode(),badge=fakeNode(),viewer=fakeNode({permissionRole:'viewer',rolePermission:'projects.write'}),operator=fakeNode({permissionRole:'operator',rolePermission:'projects.write'});
 let current=catalog(),server=catalog();const calls=[];
 const root={dataset:{},isConnected:true,querySelector(selector){return {'#role-permission-mode':badge,'#role-permission-mode-toggle':mode,'#role-permission-feedback':feedback}[selector];},
  querySelectorAll(){return [viewer,operator];},contains(node){return [mode,viewer,operator].includes(node);},
  addEventListener(type,handler){this.click=target=>handler({target});}};
 global.document={querySelector(){return root;},hidden:false};
 t.after(()=>{matrix.destroy();global.document=previous;});
 const api=async(path,options)=>{
  calls.push({path,...options});
  if(!options)return structuredClone(server);
  if(patchHandler)return patchHandler(path,options);
  const data=JSON.parse(options.body),role=path.split('/')[2];
  const permissions=new Set(server.roles[role].permissions);
  if(data.enabled)permissions.add(data.permission);else permissions.delete(data.permission);
  server.roles[role]={...server.roles[role],revision:server.roles[role].revision+1,permissions:[...permissions]};
  return {role,definition:structuredClone(server.roles[role]),affected_users:2};
 };
 const mount=()=>matrix.mount({api,getCatalog:()=>current,setCatalog:value=>{current=value;},isCurrent:()=>true});
 await mount();
 return {root,mode,feedback,badge,viewer,operator,calls,mount,getCatalog:()=>current};
}

test('read-only clicks never write; explicit modification mode enables writes and exit locks them',async t=>{
 const ui=await mounted(t);
 const writes=()=>ui.calls.filter(call=>call.method==='PATCH');
 assert.equal(ui.root.dataset.editing,'false');
 assert.equal(ui.viewer.disabled,true);
 // Even a synthetic event bypassing the disabled button cannot trigger a write.
 await ui.root.click(ui.viewer);
 assert.equal(writes().length,0);
 await ui.root.click(ui.mode);
 assert.equal(ui.root.dataset.editing,'true');
 assert.equal(ui.viewer.disabled,false);
 await ui.root.click(ui.viewer);
 assert.equal(writes().length,1);
 assert.equal(JSON.parse(writes()[0].body).enabled,true);
 assert.equal(ui.viewer.attributes['aria-pressed'],'true');
 await ui.root.click(ui.mode);
 assert.equal(ui.root.dataset.editing,'false');
 await ui.root.click(ui.operator);
 assert.equal(writes().length,1);
 assert.equal(ui.operator.disabled,true);
});

test('exiting while saving prevents more writes and stays read-only after the pending result',async t=>{
 let resolve;
 const pendingResponse=new Promise(done=>{resolve=done;});
 const ui=await mounted(t,()=>pendingResponse);
 await ui.root.click(ui.mode);
 const pending=ui.root.click(ui.viewer);
 assert.equal(ui.viewer.disabled,true);
 assert.equal(ui.mode.disabled,false);
 await ui.root.click(ui.mode);
 assert.equal(ui.root.dataset.editing,'false');
 await ui.root.click(ui.operator);
 assert.equal(ui.calls.filter(call=>call.method==='PATCH').length,1);
 resolve({role:'viewer',definition:{...catalog().roles.viewer,revision:2,permissions:['projects.write']},affected_users:2});
 await pending;
 assert.equal(ui.root.dataset.editing,'false');
 assert.equal(ui.viewer.attributes['aria-pressed'],'true');
 assert.equal(ui.viewer.disabled,true);
 assert.equal(ui.operator.disabled,true);
 assert.equal(ui.badge.textContent,'只读模式');
});

test('returning to the matrix starts read-only instead of remembering modification mode',async t=>{
 const ui=await mounted(t);
 await ui.root.click(ui.mode);
 assert.equal(ui.root.dataset.editing,'true');
 matrix.destroy();
 await ui.mount();
 assert.equal(ui.root.dataset.editing,'false');
 assert.equal(ui.viewer.disabled,true);
});
