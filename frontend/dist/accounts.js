/* Real accounts and generation contracts. Existing project editing is still browser-local. */
let account = {loading: true, user: null, csrf: '', catalog: null, unavailable: false};
const ADMIN_SURFACE = document.documentElement.dataset.surface === 'admin';
const can = permission => !!account.user?.permissions.includes(permission);
const accountLabels = {pending:'待审批', active:'已启用', rejected:'已拒绝', disabled:'已停用'};
let userRecords = [];
let userSearch = '', userStatus = 'all', viewSequence = 0;
const originalRender = render;
const originalBindForms = bindForms;
const roleLabel = r => account.catalog?.roles[r]?.label || r;

async function api(path, options={}) {
  const headers = {...options.headers};
  if (options.body) headers['Content-Type'] = 'application/json';
  if (account.csrf) headers['X-CSRF-Token'] = account.csrf;
  const response = await fetch('/api' + path, {...options, headers, credentials:'same-origin'});
  let data;
  try { data = await response.json(); } catch { throw Error('本地后端未启动或返回格式不正确'); }
  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/login') { account.user=null; account.csrf=''; clearPortfolioView(); render(); }
    const detail = data.detail;
    const error=Error(typeof detail === 'string' ? detail : Array.isArray(detail) ? '输入不符合要求，请检查用户名、密码和必填项' : '请求失败，请重试');error.status=response.status;throw error;
  }
  return data;
}
const pendingDeliveryRequests=new Map();

function newDeliveryRequestId(){
  const bytes=crypto.getRandomValues(new Uint8Array(16));
  bytes[6]=(bytes[6]&15)|64;
  bytes[8]=(bytes[8]&63)|128;
  const hex=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
  return [hex.slice(0,8),hex.slice(8,12),hex.slice(12,16),hex.slice(16,20),hex.slice(20)].join('-');
}

function rememberDelivery(storageKey,requestId){
  if(requestId)pendingDeliveryRequests.set(storageKey,requestId);
  else pendingDeliveryRequests.delete(storageKey);
  try{
    if(requestId)sessionStorage.setItem(storageKey,requestId);
    else sessionStorage.removeItem(storageKey);
  }catch{/* In-memory recovery remains available. */}
}

async function deliveryApi(path,options={}){
  const controller=new AbortController();
  const timer=setTimeout(()=>controller.abort(),10000);
  try{return await api(path,{...options,signal:controller.signal,cache:'no-store'});}
  finally{clearTimeout(timer);}
}

function showDeliveryStatus(result){
  const states=result.statuses||{};
  const labels={sent:'接口已接受',mock_sent:'模拟成功',pending:'排队中',sending:'发送中',retry:'等待重试',failed:'失败',uncertain:'结果待核实'};
  const counts=Object.entries(states).map(([key,count])=>`${labels[key]||key} ${count}`).join(' · ');
  const message=`已入队 ${result.queued} 条${counts?' · '+counts:''}${result.unavailable?' · 配置不可用 '+result.unavailable+' 条':''}`;
  const status=$('#delivery-notification-status');
  if(status){status.textContent=message;status.hidden=false;}
  return message;
}

async function sendDeliveryNotification(button){
  if(button.disabled||!account.user)return;
  const storageKey='kaka.delivery.pending.'+account.user.id;
  let requestId=pendingDeliveryRequests.get(storageKey);
  try{requestId=requestId||sessionStorage.getItem(storageKey);}catch{/* Storage may be unavailable. */}
  const recovering=Boolean(requestId);
  if(!recovering&&!confirm('向所有已添加的收件人发送任务完成通知？此操作也包含未启用测试通知的收件人。'))return;
  requestId=requestId||newDeliveryRequestId();
  rememberDelivery(storageKey,requestId);
  const endpoint='/notifications/delivery-test';
  const lookup=()=>deliveryApi(endpoint+'/'+encodeURIComponent(requestId));
  const submit=()=>deliveryApi(endpoint,{method:'POST',headers:{'Idempotency-Key':requestId}});
  const definitive=error=>error.status>=400&&error.status<500;
  button.disabled=true;
  try{
    let result;
    if(recovering){
      try{result=await lookup();}
      catch(error){if(error.status!==404)throw error;}
    }
    if(!result){
      try{result=await submit();}
      catch(error){
        if(definitive(error))throw error;
        console.warn('Delivery notification response interrupted',requestId,error.name);
        await new Promise(resolve=>setTimeout(resolve,700));
        try{result=await lookup();}
        catch(lookupError){
          if(lookupError.status!==404)throw lookupError;
          result=await submit(); // Same key even if the first request is still running.
        }
      }
    }
    rememberDelivery(storageKey,null);
    button.textContent='发送通知';
    toast(showDeliveryStatus(result));
    if(result.statuses?.pending||result.statuses?.sending||result.statuses?.retry){
      setTimeout(async()=>{
        if(!button.isConnected)return;
        try{const latest=await lookup();if(button.isConnected)showDeliveryStatus(latest);}
        catch(error){console.warn('Delivery notification status lookup failed',requestId,error.name);}
      },2500);
    }
  }catch(error){
    if(definitive(error)&&error.status!==404){
      rememberDelivery(storageKey,null);
      button.textContent='发送通知';toast(error.message);
    }else{
      button.textContent='查询发送状态';
      toast('暂时无法确认是否已入队。请点击「查询发送状态」，系统会复用本次请求。');
      console.warn('Delivery notification status uncertain',requestId,error.name,error.status||'network');
    }
  }finally{button.disabled=false;}
}

async function refreshAccount() {
  const r = await fetch('/api/auth/me', {credentials:'same-origin'});
  if (r.status===401) { account.user=null; account.csrf=''; clearPortfolioView(); return; }
  if (!r.ok) throw Error('无法读取登录状态');
  const data=await r.json();
  if (!data.user) throw Error('后端未连接');
  const changed=account.user?.id!==data.user.id||JSON.stringify(account.user?.engineering_ids)!==JSON.stringify(data.user.engineering_ids)||JSON.stringify(account.user?.permissions)!==JSON.stringify(data.user.permissions);
  account.user=data.user; account.csrf=data.csrf_token;
  account.catalog=await api('/permissions');
  window.RolePermissionMatrix?.sync(account.catalog);
  if(changed){$('#modal')?.close();clearPortfolioView();}
  if(!portfolioReady&&(can('projects.read')||can('engineering.manage')))await loadPortfolio();
}
function inlineError(form, message) {
  const box=form.querySelector('.form-error');
  if (box) {box.textContent=message;box.hidden=false;}
}
function authScreen(apply=false) {
  return `<div class="auth-layout"><div class="auth-intro"><img src="assets/kaka-logo-official-v3.png" alt="卡卡工坊 Logo"><h1>Kaka Studio</h1><p>${ADMIN_SURFACE?'卡卡工坊 · 管理后台':'卡卡工坊 · 让创作有序发生'}</p><p class="auth-description">${ADMIN_SURFACE?'统筹不同主题的工程，查看视频项目进展，管理团队与权限。':'使用个人账号协作。新成员提交申请后，由管理员审批并分配权限。'}</p></div><div class="panel auth-panel"><div class="detail-body"><h2>${apply?'申请新用户':ADMIN_SURFACE?'登录管理后台':'登录卡卡工坊'}</h2><form id="account-auth-form" data-mode="${apply?'apply':'login'}"><div class="fields"><label class="field full">用户名<input name="username" required minlength="3" maxlength="40" pattern="[a-zA-Z0-9_.-]{3,40}" autocomplete="username" placeholder="3–40 位字母、数字、点、下划线或连字符"></label>${apply?'<label class="field full">显示名称<input name="display_name" required maxlength="60" autocomplete="name" placeholder="填写你的姓名或工作名称"></label>':''}<label class="field full">密码<input name="password" type="password" required minlength="${apply?'10':'1'}" maxlength="128" autocomplete="${apply?'new-password':'current-password'}" placeholder="${apply?'至少 10 个字符':'输入密码'}"></label>${apply?'<label class="field full">确认密码<input name="confirm_password" type="password" required minlength="10" maxlength="128" autocomplete="new-password"></label><label class="field full">申请说明<textarea name="reason" required minlength="2" maxlength="500" placeholder="说明所属团队、参与项目及需要的权限"></textarea></label>':''}</div><p class="form-error" role="alert" hidden></p><button class="btn primary auth-submit">${apply?'提交申请':'登录'}</button><p class="auth-switch">${ADMIN_SURFACE?'仅限被授权的管理人员登录':apply?'已有账号？ <a href="#login">返回登录</a>':'还没有账号？ <a href="#apply">申请加入</a>'}</p></form>${!apply?`<p class="help">${ADMIN_SURFACE?'首次管理员凭证由部署人员在服务器本地初始化。':'忘记密码请联系管理员。'}</p>`:''}</div></div></div>`;
}
function userRows() {
  const items=userRecords.filter(u=>(userStatus==='all'||u.status===userStatus)&&(!userSearch||[u.username,u.display_name,u.reason].join(' ').toLowerCase().includes(userSearch.toLowerCase())));
  return `<div class="table-wrap"><table><thead><tr><th>用户</th><th>状态</th><th>角色与权限</th><th>申请时间</th><th>操作</th></tr></thead><tbody>${items.map(u=>`<tr><td><strong>${esc(u.display_name)}</strong><div class="meta">@${esc(u.username)}</div></td><td><span class="badge ${u.status==='active'?'teal':u.status==='pending'?'orange':'red'}">${accountLabels[u.status]}</span></td><td>${esc(roleLabel(u.role))}<div class="meta">${u.permission_mode==='custom'?'自定义权限':'跟随角色'} · ${u.permissions.length} 项</div></td><td>${esc(new Date(u.created_at).toLocaleDateString('zh-CN'))}</td><td><button class="table-link" data-edit-user="${u.id}">${u.status==='pending'?'审批申请':'管理权限'}</button></td></tr>`).join('')||'<tr><td colspan="5" class="empty">暂无符合条件的用户</td></tr>'}</tbody></table></div>`;
}
async function loadUsers(sequence) {
  try {
    const data=await api('/users');
    if (sequence!==viewSequence||!$('#users-body')) return;
    userRecords=data.items;
    $('#users-summary').textContent=`${userRecords.length} 个账号 · ${userRecords.filter(u=>u.status==='pending').length} 个申请待审批`;
    $('#users-body').innerHTML=userRows();
  } catch(e) { if(sequence===viewSequence&&$('#users-body')) $('#users-body').innerHTML=`<div class="empty" role="alert">${esc(e.message)}</div>`; }
}
function userManagement() {
  return title('用户管理','审批新成员申请，保存角色、权限和账号状态。',btn('刷新列表','data-account-action="refresh-users"'))+`<div class="stats account-stats"><div class="stat"><strong>申请</strong><small>新成员通过登录页提交申请</small></div><div class="stat"><strong>审批</strong><small>管理员核对身份及业务需求</small></div><div class="stat"><strong>授权</strong><small>选择角色或逐项设置权限</small></div></div><div class="panel"><div class="panel-heading"><h2>成员与申请</h2><span class="text-button" id="users-summary">正在读取数据库…</span></div><div class="toolbar"><input class="search" id="user-search" placeholder="搜索姓名、用户名或申请说明" aria-label="搜索用户" value="${esc(userSearch)}"><select id="user-status" aria-label="筛选用户状态"><option value="all">全部状态</option>${Object.entries(accountLabels).map(([v,n])=>`<option value="${v}" ${v===userStatus?'selected':''}>${n}</option>`).join('')}</select></div><div id="users-body"><div class="empty">正在加载用户…</div></div></div>`;
}
function permissionChoices(permissions) {
  return `<div class="permission-grid">${Object.entries(account.catalog.permissions).map(([key,label])=>`<label class="permission-choice"><input type="checkbox" name="permissions" value="${key}" ${permissions.includes(key)?'checked':''}><span>${esc(label)}<small>${key}</small></span></label>`).join('')}</div>`;
}
function editUser(uid) {
  const u=userRecords.find(x=>x.id===uid); if(!u)return;
  openModal(u.status==='pending'?'审批新用户':'管理用户与权限',`<form id="user-edit-form" data-user-id="${u.id}"><div class="modal-body"><p class="help" style="margin:0 0 18px">@${esc(u.username)} · ${esc(accountLabels[u.status])}</p><div class="notice"><strong>申请说明</strong><p>${esc(u.reason||'部署时初始化的管理员账号')}</p></div><div class="fields"><label class="field full">显示名称<input name="display_name" required maxlength="60" value="${esc(u.display_name)}"></label><label class="field">账号状态<select name="status">${(u.status==='pending'?['active','rejected']:['active','disabled']).map(v=>`<option value="${v}" ${v===u.status?'selected':''}>${accountLabels[v]}</option>`).join('')}</select></label><label class="field">角色<select name="role" id="user-role">${Object.entries(account.catalog.roles).map(([v,r])=>`<option value="${v}" ${v===u.role?'selected':''}>${esc(r.label)}</option>`).join('')}</select></label><label class="field full">权限模式<select name="permission_mode" id="permission-mode"><option value="role" ${u.permission_mode==='role'?'selected':''}>跟随角色默认权限</option><option value="custom" ${u.permission_mode==='custom'?'selected':''}>自定义权限（以勾选项为准）</option></select></label></div><div id="permission-choices" style="margin:18px 0">${permissionChoices(u.permissions)}</div><label class="field">审批或调整备注<textarea name="admin_note" maxlength="500" placeholder="记录授权依据或拒绝原因">${esc(u.admin_note)}</textarea></label><p class="help">停用立即撤销登录会话。角色和自定义权限均保存在服务器，至少保留一名启用的管理员。</p><p class="form-error" role="alert" hidden></p></div><div class="modal-footer"><button class="btn" type="button" data-action="close">取消</button><button class="btn primary" type="submit">${u.status==='pending'?'保存审批结果':'保存权限'}</button></div></form>`);
  function syncChoices(reset=false) {
    const role=$('#user-role').value;
    if(role==='admin')$('#permission-mode').value='role';
    $('#permission-mode').disabled=role==='admin';
    const custom=$('#permission-mode').value==='custom';
    if(reset||!custom)$('#permission-choices').innerHTML=permissionChoices(account.catalog.roles[role].permissions);
    $('#permission-choices').querySelectorAll('input').forEach(el=>el.disabled=!custom);
  }
  $('#user-role').onchange=()=>syncChoices(true);$('#permission-mode').onchange=()=>syncChoices(false);syncChoices();
  $('#user-edit-form').onsubmit=async e=>{
    e.preventDefault();const form=e.target, button=form.querySelector('[type=submit]');button.disabled=true;
    const f=new FormData(form);const body={revision:u.revision,display_name:f.get('display_name'),status:f.get('status'),role:f.get('role'),permissions:$('#permission-mode').value==='custom'?f.getAll('permissions'):null,admin_note:f.get('admin_note')};
    try {await api('/users/'+u.id,{method:'PATCH',body:JSON.stringify(body)});$('#modal').close();await refreshAccount();toast('审批结果与权限已保存到服务器');render();}
    catch(err){inlineError(form,err.message);button.disabled=false;}
  };
}
function accountSettings() {
  const u=account.user;
  return title('个人账号','查看个人资料和已分配权限，管理登录密码。')+`<div class="panel"><div class="panel-heading"><h2>${esc(u.display_name)}</h2><span class="badge teal">${esc(roleLabel(u.role))}</span></div><div class="detail-body"><p>@${esc(u.username)} · ${u.permission_mode==='custom'?'自定义权限':'跟随角色权限'}</p><div class="permission-tags">${u.permissions.map(x=>`<span class="badge">${esc(account.catalog.permissions[x]||x)}</span>`).join('')||'暂无业务权限'}</div><button class="btn" data-account-action="password">修改密码</button></div></div>`;
}
function adminSystem() {
  return title('系统配置','查看后端与视频生成服务的接入状态。')+`<div class="panel"><div class="panel-heading"><h2>后端与 ComfyUI 接入</h2><span class="badge">本地管理端</span></div><div class="detail-body"><div id="integration-state">正在读取连接状态…</div><p class="help">账号、权限和任务草稿已保存到 SQLite。ComfyUI 的真实执行仍需导入工作流与节点映射。</p><div class="inline-buttons"><a class="btn" href="/api/docs" target="_blank" rel="noopener">API 接口文档</a></div></div></div><div class="notice">服务地址等配置由服务器环境变量管理。当前页面仅展示接入状态，不会启动视频生成。</div>`;
}
function adminPermissions() {
  return title('权限配置','默认只读；进入修改模式后，点击角色组权限块自动保存。',`<a class="btn" href="#users">配置成员个人权限</a>`)+RolePermissionMatrix.render(account.catalog);
}

async function adminAudit(sequence) {
  try {const r=await api('/audit');if(sequence!==viewSequence)return;$('#main').innerHTML=title('操作审计','查询最近 100 条账号、权限和任务操作记录。',btn('刷新','data-account-action="refresh-users"'))+`<div class="panel"><div class="table-wrap"><table><thead><tr><th>操作</th><th>操作人</th><th>时间</th><th>对象</th></tr></thead><tbody>${r.items.map(a=>`<tr><td>${esc(a.action)}</td><td>${esc(a.actor_name||'申请人')}</td><td>${esc(new Date(a.created_at).toLocaleString('zh-CN'))}</td><td>${esc(a.target||'—')}</td></tr>`).join('')||'<tr><td colspan="4" class="empty">暂无审计记录</td></tr>'}</tbody></table></div></div>`;}catch(e){if(sequence===viewSequence)$('#main').innerHTML=title('操作审计',e.message);}
}
async function integrationState(sequence) {
  try {const s=await api('/integrations/comfyui/status');if(sequence!==viewSequence||!$('#integration-state'))return;$('#integration-state').innerHTML=`<span class="badge teal">用户后端已连接</span> <span class="badge ${s.reachable?'teal':'orange'}">ComfyUI ${s.reachable?'可连接':'待接入'}</span><p style="margin-top:14px;font-size:13px">${esc(s.message)}</p>`;}
  catch(e){if($('#integration-state'))$('#integration-state').textContent=e.message;}
}
async function realTasks(sequence) {
  try {
    const r=await api('/generation/jobs?engineering_id='+encodeURIComponent(activeEngineeringId));if(sequence!==viewSequence||!$('#main'))return;
    const labels={awaiting_configuration:'等待接入',cancelled:'已取消'};
    $('#main').innerHTML=title('任务队列','服务器保存的真实任务草稿；ComfyUI 工作流尚待接入。')+`<div class="notice">提交参数会创建持久化任务草稿，当前不会消耗算力或生成视频。接入工作流模板、节点映射和 Worker 后即可启用执行。</div><div class="panel"><div class="panel-heading"><h2>${can('generation.manage')?'全部任务':'我的任务'}</h2><button class="text-button" data-account-action="refresh-tasks">刷新</button></div><div class="table-wrap"><table><thead><tr><th>项目 / 任务</th><th>类型</th><th>工作流</th><th>候选数</th><th>状态</th><th>操作</th></tr></thead><tbody>${r.items.map(j=>`<tr><td>${esc(projectById(j.project_id)?.name||j.project_id)}<div class="meta">${j.id.slice(0,8)} · ${esc(new Date(j.created_at).toLocaleString('zh-CN'))}</div></td><td>${j.kind==='full'?'完整视频':j.parent_job_id?'返工抽卡':'抽卡生成'}</td><td>${esc(j.workflow_id)}<div class="meta">Seed ${j.parameters.seed}</div></td><td>${j.candidate_count}</td><td><span class="badge orange">${labels[j.status]||esc(j.status)}</span></td><td><button class="table-link" data-job-detail="${j.id}">查看</button>${j.status==='awaiting_configuration'&&can('generation.submit')?` <button class="table-link" data-job-cancel="${j.id}">取消</button>`:''}</td></tr>`).join('')||'<tr><td colspan="6" class="empty">尚未创建生成任务草稿</td></tr>'}</tbody></table></div></div>`;
  } catch(e){if(sequence===viewSequence)$('#main').innerHTML=title('任务队列','')+`<div class="notice">${esc(e.message)}</div>`;}
}
function passwordDialog() {
  openModal('修改个人密码',`<form id="password-form"><div class="modal-body"><div class="fields"><label class="field full">原密码<input name="current_password" type="password" required autocomplete="current-password"></label><label class="field full">新密码<input name="new_password" type="password" minlength="10" maxlength="128" required autocomplete="new-password"></label><label class="field full">确认新密码<input name="confirm" type="password" minlength="10" maxlength="128" required autocomplete="new-password"></label></div><p class="help">修改成功后会退出此账号的全部会话。</p><p class="form-error" role="alert" hidden></p></div><div class="modal-footer"><button class="btn" type="button" data-action="close">取消</button><button class="btn primary">更新密码</button></div></form>`);
  $('#password-form').onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target);if(f.get('new_password')!==f.get('confirm'))return inlineError(e.target,'两次输入的新密码不一致');const b=e.target.querySelector('[type=submit],.modal-footer .primary');b.disabled=true;try{await api('/auth/password',{method:'POST',body:JSON.stringify({current_password:f.get('current_password'),new_password:f.get('new_password')})});account.user=null;account.csrf='';$('#modal').close();toast('密码已更新，请重新登录');location.hash='login';render();}catch(err){inlineError(e.target,err.message);b.disabled=false;}};
}
function restrictLocalControls() {
  const restrictions=[['[data-action="new"]','projects.write'],['[data-action="upload"]','assets.write'],['[data-action="submit-story"]','projects.write'],['[data-action="export"]','outputs.download'],['[data-candidate]','reviews.write'],['[data-save-candidate]','projects.write']];
  if(currentEngineering()?.status==='archived')document.querySelectorAll('#main form input,#main form textarea,#main form select,#main form button:not([data-creation-mode]):not([data-toggle-shot]):not([data-mode-help]),#main [data-action="new"],#main [data-action="upload"]').forEach(el=>{el.disabled=true;el.title='工程已归档'});
  for(const [selector,permission] of restrictions) document.querySelectorAll(selector).forEach(el=>{if(!can(permission)){el.disabled=true;el.title='当前账号没有此权限';}});
  for(const [selector,permission] of [['#requirements-form','projects.write'],['#storyboard-form','projects.write'],['#review-form','reviews.write'],['#generation-form','generation.submit']]) {
    const form=$(selector);if(form&&!can(permission)){form.querySelectorAll('input,textarea,select,button:not([data-creation-mode]):not([data-toggle-shot]):not([data-mode-help]):not([data-save-candidate])').forEach(el=>el.disabled=true);const info=document.createElement('p');info.className='help';info.textContent='当前账号为只读，无此操作权限。';form.append(info);}
  }
  const candidateForm=$('#candidate-form');
  if(candidateForm){
    if(!can('generation.submit'))candidateForm.querySelector('[type="submit"]').disabled=true;
    if(!can('projects.write')&&!can('generation.submit'))candidateForm.querySelectorAll('input,textarea,select,button:not([data-creation-mode]):not([data-toggle-shot]):not([data-mode-help])').forEach(el=>el.disabled=true);
  }
}
bindForms = function() {
  originalBindForms();
  if($('#director-embed'))DirectorEmbed.mount({ownerId:account.user.id,projectId:currentProject().id});
  const managerRoot=$('#preset-manager');
  if(managerRoot){
    const ownerId=account.user.id,project=currentProject();
    PresetManager.mount({api,projectId:project.id,kind:detailTab==='抽卡预设管理'?'candidate':'storyboard',
      canEdit:()=>currentEngineering()?.status!=='archived'&&(can('projects.write')||can('generation.submit')),
      isCurrent:()=>account.user?.id===ownerId&&$('#preset-manager')===managerRoot,
      snapshot:CreationModes.presetSnapshot,onChanged:CreationModes.invalidatePresets,
      onReturn:href=>{toast('预设已保存');location.hash=href;}});
  }
  const reviewRoot=$('#candidate-review');
  if(reviewRoot){
    const ownerId=account.user.id,p=currentProject();
    CandidateReview.mount({api,projectId:p.id,canReview:()=>can('reviews.write')&&currentEngineering()?.status!=='archived',
      isCurrent:()=>account.user?.id===ownerId&&$('#candidate-review')===reviewRoot});
  }
  const candidateForm=$('#candidate-form');
  if(candidateForm)candidateForm.onsubmit=async e=>{
    e.preventDefault();if(!can('generation.submit')||currentEngineering()?.status==='archived')return toast('没有提交抽卡任务的权限');
    const p=currentProject(),button=candidateForm.querySelector('button.primary');
    try{
      const config=CreationModes.readCandidate(new FormData(candidateForm));
      const body=CreationModes.taskRequest(config,p);
      body.idempotency_key=crypto.randomUUID?crypto.randomUUID():`job-${Date.now()}-${Math.random().toString(36).slice(2)}`;
      button.disabled=true;await api('/generation/jobs',{method:'POST',body:JSON.stringify(body)});
      toast('抽卡任务草稿已保存，等待接入 ComfyUI');location.hash='tasks';
    }catch(error){toast(error.message);button.disabled=false;}
  };
  const form=$('#generation-form');
  if(form) {
    const randomButton=form.querySelector('[data-randomize-seed]');
    if(randomButton)randomButton.onclick=()=>{
      if(randomButton.disabled||!can('generation.submit')||currentEngineering()?.status==='archived')return;
      const input=form.elements.namedItem('seed');if(input.disabled)return;
      const bytes=new Uint32Array(1);crypto.getRandomValues(bytes);
      input.value=String(bytes[0]===Number(input.value)?(bytes[0]+1)>>>0:bytes[0]);
      input.dispatchEvent(new Event('input',{bubbles:true}));
      input.dispatchEvent(new Event('change',{bubbles:true}));
    };
    const executor=form.querySelector('[name=executor]');if(executor){executor.value=account.user.display_name;executor.readOnly=true;}
    const help=form.querySelector('.help');if(help)help.textContent='任务草稿保存到本地后端，真实执行需接入 ComfyUI 工作流。';
    form.querySelector('button[type=submit],button.primary').textContent='保存到后端任务草稿';
    form.onsubmit=async e=>{e.preventDefault();const f=new FormData(e.target),p=currentProject();if(!can('generation.submit'))return toast('没有提交生成任务的权限');const button=form.querySelector('button.primary');button.disabled=true;const body={engineering_id:p.engineering_id,project_id:p.id,workflow_id:'ref2va-v1',kind:'full',candidate_count:Number(f.get('count')),parameters:{prompt:f.get('prompt'),steps:Number(f.get('steps')),seed:Number(f.get('seed')),duration_seconds:10},idempotency_key:crypto.randomUUID?crypto.randomUUID():`job-${Date.now()}-${Math.random().toString(36).slice(2)}`};try{await api('/generation/jobs',{method:'POST',body:JSON.stringify(body)});toast('任务草稿已保存，等待接入 ComfyUI');location.hash='tasks';}catch(err){toast(err.message);button.disabled=false;}};
  }
};
render = function() {
  const seq=++viewSequence;
  window.EmailAdmin?.destroy();
  window.NotificationGroups?.destroy();
  window.RolePermissionMatrix?.destroy();
  window.PresetManager?.destroy();
  window.CandidateReview?.destroy();
  window.DirectorEmbed?.destroy();
  if(account.loading){$('#main').innerHTML='<div class="empty">正在连接本地用户后端…</div>';return;}
  const key=(location.hash.slice(1).split('/')[0]||'engineerings');
  if(key==='project'){const p=projectById(location.hash.split('/')[1]);if(p)setEngineering(p.engineering_id);}
  document.body.classList.toggle('admin-surface',ADMIN_SURFACE);
  if(!account.user){
    clearPortfolioView();
    $('#nav').innerHTML=ADMIN_SURFACE?'<a href="#login">管理员登录</a>':'<a href="#login">登录</a><a href="#apply">申请新用户</a>';
    $('#breadcrumb').textContent='Kaka Studio · 账号入口';
    $('#profile').innerHTML='<span class="avatar">?</span><span>尚未登录<small>登录后查看个人权限</small></span>';
    $('#profile').onclick=()=>location.hash='login';
    updateAccountMenu();
    $('#main').innerHTML=account.unavailable?title('本地用户后端未连接','请启动包含 API 的本地服务后刷新。')+'<div class="notice">用户管理需要本地后端。请访问本机或 VPN 内部署的 Kaka Studio 地址。</div>':authScreen(!ADMIN_SURFACE&&key==='apply');
    const form=$('#account-auth-form');if(form)form.onsubmit=async e=>{
      e.preventDefault();const f=Object.fromEntries(new FormData(form));if(form.dataset.mode==='apply'&&f.password!==f.confirm_password)return inlineError(form,'两次密码不一致');delete f.confirm_password;const button=form.querySelector('button');button.disabled=true;
      try {if(form.dataset.mode==='apply'){await api('/auth/applications',{method:'POST',body:JSON.stringify(f)});location.hash='login';render();toast('申请已提交，管理员审批后即可登录');}else{const data=await api('/auth/login',{method:'POST',body:JSON.stringify(f)});account.user=data.user;account.csrf=data.csrf_token;account.catalog=await api('/permissions');if(can('projects.read')||can('engineering.manage'))await loadPortfolio();location.hash=(can('projects.read')||can('engineering.manage'))?'engineerings':ADMIN_SURFACE?'users':'account';render();}}
      catch(err){inlineError(form,err.message);button.disabled=false;}
    };return;
  }

  if((can('projects.read')||can('engineering.manage'))&&!portfolioReady){$('#main').innerHTML='<div class="empty">正在读取已授权工程…</div>';return;}

  let visibleNav;
  if(ADMIN_SURFACE) {
    visibleNav=[];
    if(can('projects.read')||can('engineering.manage'))visibleNav.push(['engineerings','工程管理']);
    if(can('users.manage'))visibleNav.push(['users','用户管理'],['permissions','权限配置']);
    if(can('system.manage'))visibleNav.push(['system','系统配置'],['audit','操作审计']);
    if(can('system.manage')&&account.user.role==='admin')visibleNav.splice(visibleNav.findIndex(([id])=>id==='audit'),0,['email','邮件通知'],['notification-groups','通知管理']);
    visibleNav.push(['account','个人账号']);
    if((key==='engineerings'||key==='engineering')&&(can('projects.read')||can('engineering.manage')))$('#main').innerHTML=key==='engineering'?engineeringDetail(location.hash.split('/')[1]):engineeringIndex();
    else if(key==='users'&&can('users.manage')){$('#main').innerHTML=userManagement();loadUsers(seq);}
    else if(key==='permissions'&&can('users.manage')){$('#main').innerHTML=adminPermissions();RolePermissionMatrix.mount({api,getCatalog:()=>account.catalog,setCatalog:catalog=>{account.catalog=catalog;},isCurrent:()=>seq===viewSequence});}
    else if(key==='system'&&can('system.manage')){$('#main').innerHTML=adminSystem();integrationState(seq);}
    else if(key==='email'&&can('system.manage')&&account.user.role==='admin'){$('#main').innerHTML=EmailAdmin.page();EmailAdmin.mount({api,isCurrent:()=>seq===viewSequence});}
    else if(key==='notification-groups'&&can('system.manage')&&account.user.role==='admin'){$('#main').innerHTML=NotificationGroups.page();NotificationGroups.mount({api,isCurrent:()=>seq===viewSequence});}
    else if(key==='audit'&&can('system.manage')){$('#main').innerHTML=title('操作审计','正在读取…');adminAudit(seq);}
    else if(key==='account')$('#main').innerHTML=accountSettings();
    else $('#main').innerHTML=title('页面不可用','请使用管理后台导航访问已授权的功能。');
  } else {
    if((key==='engineerings'||key==='engineering')&&can('projects.read'))$('#main').innerHTML=key==='engineering'?engineeringDetail(location.hash.split('/')[1]):engineeringIndex();
    else if(key==='settings'||key==='account')$('#main').innerHTML=accountSettings();
    else if(key==='tasks'){$('#main').innerHTML=title('任务队列','正在读取…');if(can('generation.read'))realTasks(seq);else $('#main').innerHTML=title('没有访问权限','当前账号不能查看任务队列。');}
    else if(['users','permissions','system','audit','email','notification-groups'].includes(key))$('#main').innerHTML=title('此入口为创作工作台','管理功能请使用独立的管理端口访问。');
    else {
      const needed=key==='assets'?'assets.read':key==='reviews'?'reviews.write':key==='deliveries'?'outputs.download':'projects.read';
      if(!can(needed))$('#main').innerHTML=title('没有访问权限','请联系管理员分配相应业务权限。');
      else if(!currentEngineering())$('#main').innerHTML=title('暂无可访问工程','请联系管理员将你加入工程。','<a class="btn" href="#engineerings">查看工程列表</a>');
      else originalRender();
    }
    visibleNav=nav.filter(([id])=>id!=='settings'&&({assets:can('assets.read'),reviews:can('reviews.write'),deliveries:can('outputs.download'),tasks:can('generation.read'),projects:can('projects.read'),overview:can('projects.read')}[id]));
    if(can('projects.read'))visibleNav.unshift(['engineerings','全部工程']);
    visibleNav.push(['account','个人账号']);
    if(!['engineerings','engineering','account','settings','users','permissions','system','audit','email','notification-groups'].includes(key)&&can('projects.read'))$('#main').insertAdjacentHTML('afterbegin',engineeringContext());
  }
  $('#nav').innerHTML=visibleNav.map(([id,n])=>`<a href="#${id}" class="${(key==='project'?'projects':key==='engineering'?'engineerings':key)===id?'active':''}">${icon(['users','permissions','system','audit','account','email','notification-groups'].includes(id)?'settings':id)}${n}</a>`).join('');
  $('#breadcrumb').textContent=(ADMIN_SURFACE?'经营管理 / ':['engineerings','engineering','account'].includes(key)?'创作平台 / ':`${currentEngineering()?.name||'创作工作台'} / `)+(key==='engineering'?(engineeringById(location.hash.split('/')[1])?.name||'工程详情'):visibleNav.find(([id])=>id===key)?.[1]||(ADMIN_SURFACE?'管理功能':'项目详情'));
  $('#profile').innerHTML=`<span class="avatar">${esc(account.user.display_name.slice(0,1))}</span><span>${esc(account.user.display_name)}<small>${esc(roleLabel(account.user.role))}</small></span>`;
  if(!ADMIN_SURFACE&&key==='projects'&&canManageEngineerings())$('.page-heading .actions')?.insertAdjacentHTML('afterbegin','<button class="btn" data-project-trash>回收站</button>');
  $('#profile').onclick=()=>location.hash='account';
  updateAccountMenu();
  $('#sidebar').classList.remove('open');
  restrictLocalControls();
  if($('#user-search'))$('#user-search').oninput=e=>{userSearch=e.target.value;$('#users-body').innerHTML=userRows();};
  if($('#user-status'))$('#user-status').onchange=e=>{userStatus=e.target.value;$('#users-body').innerHTML=userRows();};
};
document.addEventListener('click',async e=>{
  const b=e.target.closest('[data-edit-user],[data-account-action],[data-job-detail],[data-job-cancel]');if(!b)return;
  if(b.dataset.editUser)return editUser(b.dataset.editUser);
  try {
    switch(b.dataset.accountAction){
      case 'delivery-test': await sendDeliveryNotification(b);break;
      case 'refresh-users':case 'refresh-tasks':render();break;
      case 'logout':await projectSyncChain;await api('/auth/logout',{method:'POST'});account.user=null;account.csrf='';clearPortfolioView();location.hash='login';render();break;
      case 'password':passwordDialog();break;
      case 'audit':{const r=await api('/audit');openModal('最近 100 条操作审计',`<div class="modal-body"><div class="history">${r.items.map(a=>`<article><h4>${esc(a.action)}</h4><p>${esc(a.actor_name||'申请人')} · ${esc(new Date(a.created_at).toLocaleString('zh-CN'))}</p><small>对象：${esc(a.target||'—')}</small></article>`).join('')}</div></div>`);break;}
    }
    if(b.dataset.jobCancel){await api('/generation/jobs/'+b.dataset.jobCancel+'/cancel',{method:'POST'});toast('任务草稿已取消');render();}
    if(b.dataset.jobDetail){const j=await api('/generation/jobs/'+encodeURIComponent(b.dataset.jobDetail));openModal('任务参数与复现信息',JobDetails.render(j));$('#modal [data-export-job]').onclick=()=>download(JSON.stringify(JobDetails.snapshot(j),null,2),'kaka-task-'+String(j.id).replace(/[^a-zA-Z0-9_-]/g,'_')+'.json');}
  }catch(err){toast(err.message);}
});
// One account entry in the header, shared by both application surfaces.
const accountMenu=document.createElement('div');
accountMenu.className='account-menu';
accountMenu.innerHTML='<button class="account-trigger" aria-label="打开账号菜单" aria-expanded="false" aria-controls="account-popover"><span class="avatar small">?</span></button><div class="account-popover" id="account-popover" hidden></div>';
$('.header-right .avatar').replaceWith(accountMenu);
const accountTrigger=accountMenu.querySelector('.account-trigger');
const accountPopover=accountMenu.querySelector('.account-popover');
function setAccountMenu(open){
  accountPopover.hidden=!open;
  accountTrigger.setAttribute('aria-expanded',String(open));
}
function updateAccountMenu(){
  const user=account.user;
  const name=user?.display_name||'尚未登录';
  accountTrigger.querySelector('.avatar').textContent=user?name.slice(0,1):'?';
  accountTrigger.setAttribute('aria-label',user?`${name}，打开账号菜单`:'打开登录菜单');
  accountPopover.innerHTML=user?`<div class="account-popover-identity"><span class="avatar">${esc(name.slice(0,1))}</span><div><strong>${esc(name)}</strong><span class="account-handle">@${esc(user.username)}</span></div></div><div class="account-role">${esc(roleLabel(user.role))} · ${ADMIN_SURFACE?'管理后台':'创作工作台'}</div><div class="account-menu-actions"><a href="#account">${icon('settings')}个人账号</a><button id="account-logout" data-account-action="logout"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M9 4H4v16h5m6-12 4 4-4 4m-7-4h11"/></svg>退出登录</button></div>`:'<div class="account-guest">尚未登录</div><div class="account-menu-actions"><a href="#login">登录账号</a></div>';
  setAccountMenu(false);
}
accountMenu.addEventListener('pointerenter',e=>{if(e.pointerType!=='touch')setAccountMenu(true)});
accountMenu.addEventListener('pointerleave',()=>{if(!accountPopover.contains(document.activeElement))setAccountMenu(false)});
accountTrigger.addEventListener('click',()=>setAccountMenu(true));
accountMenu.addEventListener('focusin',()=>setAccountMenu(true));
accountMenu.addEventListener('focusout',e=>{if(!accountMenu.contains(e.relatedTarget))setAccountMenu(false)});
accountMenu.addEventListener('keydown',e=>{
  if(e.key==='Escape'){accountTrigger.focus();setAccountMenu(false);e.preventDefault()}
  if(e.target===accountTrigger&&e.key==='ArrowDown'){setAccountMenu(true);accountPopover.querySelector('a,button')?.focus();e.preventDefault()}
});
accountPopover.addEventListener('click',e=>{if(e.target.closest('a,button'))setAccountMenu(false)});
document.addEventListener('click',e=>{if(!accountMenu.contains(e.target))setAccountMenu(false)});
const connection=$('.connection');connection.innerHTML=ADMIN_SURFACE?'<i></i> 经营管理<small>工程 · 团队 · 交付</small>':'<i></i> 创作服务<small>项目 · 素材 · 视频任务</small>';
if(ADMIN_SURFACE){$('.brand').href='#';document.title='卡卡工坊 Kaka Studio · 管理后台';$('.brand small').textContent='Administration';$('.brand small').setAttribute('aria-label','Administration');$('#notifications').hidden=true;$('.demo-tag').textContent='管理后台';}
render();
(async()=>{try{await refreshAccount();}catch{account.unavailable=true;}finally{account.loading=false;render();}})();
setInterval(async()=>{if(account.user){try{const before=JSON.stringify(account.user);await refreshAccount();if(JSON.stringify(account.user)!==before){$('#modal').close();render();}}catch{toast('暂时无法刷新账号状态');}}},60000);
