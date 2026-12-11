/* Click-to-save role defaults; personal permission overrides remain independent. */
(function(root,factory){
  if(typeof module==='object'&&module.exports)module.exports=factory();
  else root.RolePermissionMatrix=factory();
})(typeof window==='undefined'?this:window,()=>{
 'use strict';
 const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 let generation=0,timer=null,activeSync=null;
 function destroy(){generation++;clearInterval(timer);timer=null;activeSync=null;}
 function editable(catalog,role,permission){
  const definition=catalog.roles[role];
  return Boolean(catalog.can_edit_roles&&definition.editable&&!definition.locked_permissions?.includes(permission));
 }
 function controlState(catalog,role,permission,modifying=false){
  const definition=catalog.roles[role],allowed=definition.permissions.includes(permission);
  const canChange=modifying&&editable(catalog,role,permission);
  const action=(allowed?'取消':'授予')+' '+definition.label+' · '+catalog.permissions[permission];
  const reason=role==='admin'?'管理员固定拥有完整权限':definition.locked_permissions?.includes(permission)?'工程管理仅向管理员开放':!catalog.can_edit_roles?'当前账号不能修改角色组权限':'当前为只读模式，请先进入修改模式';
  return {allowed,disabled:!canChange,label:canChange?action:definition.label+' · '+catalog.permissions[permission]+'，'+reason,title:canChange?action:reason};
 }
 function mergeCatalog(current,incoming){
  const roles={...incoming.roles};
  for(const [role,definition] of Object.entries(current?.roles||{})){
   if(roles[role]&&definition.revision>roles[role].revision)roles[role]=definition;
  }
  return {...incoming,roles};
 }
 function render(catalog){
  const entries=Object.entries(catalog.roles);
  return `<section id="role-permissions" class="panel" data-editing="false"><div class="panel-heading"><h2>角色权限矩阵</h2><div class="role-permission-actions"><span id="role-permission-mode" class="badge">只读模式</span>${catalog.can_edit_roles?'<button type="button" id="role-permission-mode-toggle" class="btn" aria-pressed="false" aria-controls="role-permission-table">进入修改模式</button>':''}</div></div><p id="role-permission-feedback" class="role-permission-feedback" role="status" aria-live="polite">${catalog.can_edit_roles?'当前为只读模式。需要调整权限时，请先点击“进入修改模式”。':'当前账号可查看角色权限；修改角色组权限需要管理员身份。'}</p><div class="table-wrap"><table id="role-permission-table" class="role-permission-matrix"><thead><tr><th scope="col">业务权限</th>${entries.map(([,definition])=>`<th scope="col">${esc(definition.label)}</th>`).join('')}</tr></thead><tbody>${Object.entries(catalog.permissions).map(([permission,label])=>`<tr><th scope="row">${esc(label)}<div class="meta">${esc(permission)}</div></th>${entries.map(([role])=>{
   const state=controlState(catalog,role,permission);
   return `<td><button type="button" class="role-permission-toggle ${state.allowed?'is-allowed':''}" data-role-permission="${esc(permission)}" data-permission-role="${esc(role)}" aria-pressed="${state.allowed}" aria-label="${esc(state.label)}" title="${esc(state.title)}" disabled>${state.allowed?'允许':'—'}</button></td>`;
  }).join('')}</tr>`).join('')}</tbody></table></div><div class="role-permission-note">修改会立即影响该角色组中“跟随角色默认权限”的账号，个人自定义权限保持独立。管理员固定拥有完整权限，工程管理仍仅限管理员。修改结果会记录到操作审计。</div></section>`;
 }
 function sync(catalog){if(activeSync)activeSync(catalog);}
 async function mount({api,getCatalog,setCatalog,isCurrent,onSaved}){
  const root=document.querySelector('#role-permissions'),token=generation,busy=new Set();
  let modifying=false,entering=false;
  const alive=()=>token===generation&&root?.isConnected&&isCurrent();
  const feedback=(message,error=false)=>{if(!alive())return;const target=root.querySelector('#role-permission-feedback');target.textContent=message;target.classList.toggle('is-error',error);};
  function paint(catalog){
   if(!alive())return;
   if(!catalog.can_edit_roles)modifying=false;
   root.dataset.editing=String(modifying);
   const mode=root.querySelector('#role-permission-mode'),modeButton=root.querySelector('#role-permission-mode-toggle');
   mode.textContent=modifying?'修改模式 · 点击自动保存':'只读模式';
   mode.classList.toggle('orange',modifying);
   if(modeButton){
    modeButton.hidden=!catalog.can_edit_roles;
    modeButton.disabled=entering||(!modifying&&(loading||busy.size>0));
    modeButton.textContent=entering?'正在读取权限…':modifying?'退出修改模式':'进入修改模式';
    modeButton.setAttribute('aria-pressed',String(modifying));
   }
   root.querySelectorAll('[data-role-permission]').forEach(button=>{
    const role=button.dataset.permissionRole,permission=button.dataset.rolePermission,definition=catalog.roles[role];
    const state=controlState(catalog,role,permission,modifying);
    button.classList.toggle('is-allowed',state.allowed);
    button.disabled=state.disabled||busy.has(role);
    button.setAttribute('aria-pressed',String(state.allowed));
    button.setAttribute('aria-busy',String(busy.has(role)));
    button.textContent=busy.has(role)&&button.dataset.saving==='true'?'保存中…':state.allowed?'允许':'—';
    button.setAttribute('aria-label',state.label);button.title=state.title;
   });
  }
  activeSync=paint;
  let loading=false;
  async function refresh(){
   if(!alive()||loading)return false;
   loading=true;paint(getCatalog());
   try{const incoming=await api('/permissions');if(!alive())return false;const merged=mergeCatalog(getCatalog(),incoming);setCatalog(merged);paint(merged);return true;}
   catch(error){feedback(error.message,true);return false;}
   finally{loading=false;if(alive())paint(getCatalog());}
  }
  root.addEventListener('click',async event=>{
   const modeButton=event.target.closest('#role-permission-mode-toggle');
   if(modeButton&&root.contains(modeButton)){
    if(entering||!getCatalog().can_edit_roles)return;
    if(modifying){
     modifying=false;paint(getCatalog());
     feedback(busy.size?'已退出修改模式，正在完成已提交的修改。':'已退出修改模式，当前仅查看权限。');
    }else{
     if(loading||busy.size)return;
     entering=true;paint(getCatalog());
     const refreshed=await refresh();if(!alive())return;
     entering=false;modifying=Boolean(refreshed&&getCatalog().can_edit_roles);paint(getCatalog());
     feedback(modifying?'修改模式已开启，点击权限块会立即保存；完成后请退出修改模式。':'无法进入修改模式，当前保持只读，请稍后重试。',!modifying);
    }
    return;
   }
   const button=event.target.closest('[data-role-permission]');if(!button||!root.contains(button))return;
   const role=button.dataset.permissionRole,permission=button.dataset.rolePermission,catalog=getCatalog();
   if(!modifying||busy.has(role)||!editable(catalog,role,permission))return;
   const definition=catalog.roles[role],enabled=!definition.permissions.includes(permission);
   busy.add(role);button.dataset.saving='true';paint(catalog);
   feedback('正在保存 '+definition.label+' · '+catalog.permissions[permission]+'…');
   try{
    const result=await api('/roles/'+encodeURIComponent(role)+'/permissions',{method:'PATCH',body:JSON.stringify({revision:definition.revision,permission,enabled})});
    if(!alive())return;
    const latest=getCatalog(),incoming={...latest,roles:{...latest.roles,[role]:result.definition}};
    const merged=mergeCatalog(latest,incoming);setCatalog(merged);
    feedback('已'+(enabled?'授予':'取消')+' '+definition.label+' 的“'+catalog.permissions[permission]+'”权限，'+result.affected_users+' 个跟随角色的账号已更新。'+(modifying?'':' 当前为只读模式。'));
    onSaved?.();
   }catch(error){
    if(!alive())return;
    const refreshed=await refresh();
    feedback(error.status===409?(refreshed?'角色组权限已被其他操作更新，已刷新当前状态，请重新点击。':'角色组权限已更新，请刷新页面后重试。'):error.message+(refreshed?' 已重新读取服务器状态。':' 请刷新页面后确认当前状态。'),true);
   }finally{
    busy.delete(role);delete button.dataset.saving;if(alive())paint(getCatalog());
   }
  });
  await refresh();
  if(alive())timer=setInterval(()=>{if(!document.hidden)refresh();},15000);
 }
 return {render,mount,destroy,sync,editable,controlState,mergeCatalog};
});
