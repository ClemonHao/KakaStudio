/* Engineering groups are shared server records; uploaded files remain browser-local. */
let projectSyncFailed=false;
let engineeringProjects=[], projectSnapshots=new Map(), projectSyncChain=Promise.resolve(), portfolioReady=false;
const canManageEngineerings=()=>account.user?.role==='admin'&&can('engineering.manage');
const engineeringById=id=>engineeringProjects.find(e=>e.id===id);
const currentEngineering=()=>engineeringById(activeEngineeringId);
const allVideoProjects=()=>Object.values(projectGroups).flat();
let portfolioOwnerId=null,portfolioEpoch=0;
const legacyBrowserData={projects:structuredClone(allVideoProjects()),assets:structuredClone(Object.values(assetGroups).flat()),logs:structuredClone(Object.values(logGroups).flat())};
function clearPortfolioView(){
 if(typeof CreationModes!=='undefined')CreationModes.reset();
 portfolioEpoch++;
 engineeringProjects=[];projectSnapshots.clear();portfolioReady=false;portfolioOwnerId=null;
 STORY_CONTENT.characters=[];
 for(const groups of [projectGroups,assetGroups,logGroups])for(const id of Object.keys(groups))delete groups[id];
}
function bindLocalPortfolio(){
 const uid=account.user.id;if(portfolioOwnerId===uid)return;
 let local={};try{local=JSON.parse(localStorage.getItem('kaka-local-data:'+uid)||'{}')}catch{}
 if(account.user.role==='admin'&&!localStorage.getItem('kaka-local-data-migrated')){
  local={assets:legacyBrowserData.assets.map(a=>({...a,legacy_file:true})),logs:legacyBrowserData.logs};
  localStorage.setItem('kaka-local-data:'+uid,JSON.stringify(local));
  localStorage.setItem('kaka-local-data-migrated','1');
 }
 for(const groups of [assetGroups,logGroups])for(const id of Object.keys(groups))delete groups[id];
 for(const [field,groups] of [['assets',assetGroups],['logs',logGroups]])for(const item of local?.[field]||[])(groups[item.engineering_id||'aquarium']||=[]).push(item);
 portfolioOwnerId=uid;
}
function projectPayload(p){const value=structuredClone(p);delete value.id;delete value.engineering_id;delete value._serverRevision;delete value._deletedAt;return value}
function rememberProject(p){projectSnapshots.set(p.id,JSON.stringify(projectPayload(p)))}
function cachePortfolio(){
 if(!account.user)return;
 localStorage.setItem('kaka-local-data:'+account.user.id,JSON.stringify({assets:Object.values(assetGroups).flat(),logs:Object.values(logGroups).flat()}));
 // Server documents must not become another login's shared browser cache.
 localStorage.removeItem('aqua-studio-v1');
}
async function loadPortfolio(){
 const uid=account.user?.id,epoch=++portfolioEpoch;
 portfolioReady=false;projectSyncFailed=false;
 const groups=await api('/engineering-projects');
 if(account.user?.id!==uid||epoch!==portfolioEpoch)return;
 engineeringProjects=groups.items;
 bindLocalPortfolio();
 account.user.engineering_ids=engineeringProjects.map(e=>e.id).sort();
 const legacy=legacyBrowserData.projects.filter(p=>!p._serverRevision&&p.engineering_id==='aquarium');
 if(canManageEngineerings()&&engineeringById('aquarium'))for(const p of legacy)await api('/projects/import-legacy',{method:'POST',body:JSON.stringify({id:p.id,engineering_id:'aquarium',payload:projectPayload(p)})});
 const remote=await api('/projects');
 if(account.user?.id!==uid||epoch!==portfolioEpoch)return;
 STORY_CONTENT.characters=[];
 if(engineeringById('aquarium')&&can('assets.read')){
  const characters=await api('/engineering-projects/aquarium/characters');
  if(account.user?.id!==uid||epoch!==portfolioEpoch)return;
  STORY_CONTENT.characters=characters.items;
 }
 // Keep a local recovery copy before replacing legacy browser documents.
 if(legacy.length&&canManageEngineerings())localStorage.setItem('kaka-legacy-project-backup:'+account.user.id,JSON.stringify(legacy));
 for(const key of Object.keys(projectGroups))delete projectGroups[key];
 projectSnapshots.clear();
 for(const p of remote.items){(projectGroups[p.engineering_id]||=[]).push(p);rememberProject(p)}
 if(!currentEngineering())activeEngineeringId=engineeringProjects[0]?.id||'';
 localStorage.setItem('kaka-active-engineering',activeEngineeringId);
 cachePortfolio();portfolioReady=true;
}
async function refreshPortfolio(){await projectSyncChain;if(projectSyncFailed)throw Error('有未同步的项目草稿，请先导出制作清单保存，再刷新页面核对服务器版本');await loadPortfolio();render()}
function queueProjectSync(){
 if(!portfolioReady||!can('projects.write'))return;
 const syncUserId=account.user.id;
 const pending=allVideoProjects().filter(p=>p._serverRevision&&projectSnapshots.get(p.id)!==JSON.stringify(projectPayload(p))).map(p=>({id:p.id,engineering_id:p.engineering_id,payload:projectPayload(p)}));
 if(!pending.length)return;
 projectSyncChain=projectSyncChain.then(async()=>{
  for(const snapshot of pending){
   if(account.user?.id!==syncUserId||!engineeringById(snapshot.engineering_id))continue;
   const p=projectById(snapshot.id);if(!p||projectSnapshots.get(p.id)===JSON.stringify(snapshot.payload))continue;
   try{
    const saved=await api('/projects/'+encodeURIComponent(p.id),{method:'PUT',body:JSON.stringify({...snapshot, id:undefined,revision:p._serverRevision})});
    p._serverRevision=saved._serverRevision;projectSnapshots.set(p.id,JSON.stringify(snapshot.payload));cachePortfolio();
   }catch(error){projectSyncFailed=true;localStorage.setItem('kaka-unsynced-project:'+syncUserId+':'+p.id,JSON.stringify(p));toast(error.message+'；草稿已保留在本机');}
  }
 });
}
function setEngineering(id){
 if(!engineeringById(id))return;
 activeEngineeringId=id;localStorage.setItem('kaka-active-engineering',id);filter='全部项目';query='';detailTab='需求信息';
}

async function manageEngineeringMembers(id){
 if(!canManageEngineerings())return;
 try{
  const [members,candidates]=await Promise.all([api('/engineering-projects/'+id+'/members'),api('/engineering-projects/member-candidates')]);
  const selected=new Set(members.items.map(u=>u.id));
  const available=new Set(candidates.items.map(u=>u.id));
  const unavailable=members.items.filter(u=>!available.has(u.id));
  openModal('工程成员',`<form id="engineering-members-form"><div class="modal-body"><p><strong>${esc(engineeringById(id)?.name)}</strong></p><p class="help">管理员可访问全部工程，负责人自动拥有本工程访问权。其他成员须在下方勾选；实际操作仍受账号角色权限限制。</p><label class="field">搜索成员<input id="member-search" placeholder="搜索姓名或用户名"></label><div class="permission-grid" id="engineering-member-options">${candidates.items.map(u=>{const automatic=u.role==='admin'||u.id===members.owner_user_id;return `<label class="permission-choice" data-member-search="${esc((u.display_name+' '+u.username).toLowerCase())}"><input type="checkbox" name="members" value="${esc(u.id)}" ${automatic||selected.has(u.id)?'checked':''} ${automatic?'disabled':''}><span>${esc(u.display_name)}<small>@${esc(u.username)} · ${esc(roleLabel(u.role))}${u.id===members.owner_user_id?' · 负责人自动访问':u.role==='admin'?' · 全部工程':''}</small></span></label>`}).join('')}</div>${unavailable.length?`<p class="help">以下账号未启用，本次保存将移出显式成员名单：${unavailable.map(u=>esc(u.display_name)).join('、')}</p>`:''}<p class="help">取消成员后，后续请求立即失去工程访问权。移除负责人访问权请先调整负责人；已下载或已展示的内容无法收回。</p><p class="form-error" hidden></p></div><div class="modal-footer"><button type="button" class="btn" data-action="close">取消</button><button class="btn primary">保存成员</button></div></form>`);
  $('#member-search').oninput=e=>{const q=e.target.value.toLowerCase();document.querySelectorAll('[data-member-search]').forEach(el=>el.hidden=!el.dataset.memberSearch.includes(q))};
  $('#engineering-members-form').onsubmit=async ev=>{ev.preventDefault();const form=ev.target,b=form.querySelector('.primary');b.disabled=true;try{
   const member_user_ids=Array.from(form.querySelectorAll('input[name="members"]:checked:not(:disabled)')).map(el=>el.value);
   await api('/engineering-projects/'+id+'/members',{method:'PUT',body:JSON.stringify({revision:members.revision,member_user_ids})});
   $('#modal').close();await refreshPortfolio();toast('工程成员已保存');
  }catch(error){inlineError(form,error.message);b.disabled=false}};
 }catch(error){toast(error.message)}
}
const engineeringListState={search:'',owner:'all',status:'all',sort:'updated_desc'};
function engineeringListOwners(){
 const owners=new Map();for(const e of engineeringProjects)if(e.owner)owners.set(EngineeringList.ownerKey(e),e.owner);
 return [...owners].sort((a,b)=>a[1].localeCompare(b[1],'zh-CN')).map(([id,name])=>`<option value="${esc(id)}" ${engineeringListState.owner===id?'selected':''}>${esc(name)}</option>`).join('');
}
function engineeringRows(){
 const rows=EngineeringList.select(engineeringProjects,engineeringListState);
 const timeField=engineeringListState.sort.startsWith('created')?'created_at':'updated_at';
 const timeLabel=timeField==='created_at'?'创建时间':'更新时间';
 const formatTime=value=>{const date=new Date(value);return Number.isNaN(date.getTime())?'—':date.toLocaleString('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})};
 return `<div class="table-wrap"><table class="engineering-list"><thead><tr><th>工程名称</th><th>负责人</th><th>${timeLabel}</th><th class="number-cell">待审核</th><th class="number-cell">已完成</th><th class="number-cell">待交付</th><th>操作</th></tr></thead><tbody>${rows.map(e=>{
 const counts=EngineeringList.counts(allVideoProjects().filter(p=>p.engineering_id===e.id));
 return `<tr><td><a class="engineering-name" href="#engineering/${e.id}"><span class="engineering-list-icon">${icon('engineerings')}</span><strong>${esc(e.name)}</strong></a><div class="engineering-row-meta">${esc(e.theme)} · ${counts.total} 个视频项目${e.status==='archived'?' · 已归档':''}</div><div class="engineering-mobile-actions"><a class="table-link" href="#engineering/${e.id}">查看工程</a>${!ADMIN_SURFACE?`<button class="table-link" data-enter-engineering="${e.id}">进入创作</button>`:''}</div></td><td class="engineering-list-owner">${esc(e.owner||'未指定')}</td><td class="engineering-time"><time datetime="${esc(e[timeField])}">${esc(formatTime(e[timeField]))}</time></td><td class="number-cell"><span class="${counts.pending?'list-count pending':''}">${counts.pending}</span></td><td class="number-cell">${counts.completed}</td><td class="number-cell"><span class="${counts.delivery?'list-count delivery':''}">${counts.delivery}</span></td><td><div class="engineering-row-actions"><a class="table-link" href="#engineering/${e.id}">查看</a>${!ADMIN_SURFACE?`<button class="table-link" data-enter-engineering="${e.id}">进入创作</button>`:''}${canManageEngineerings()?`<button class="table-link" data-edit-engineering="${e.id}">管理</button><button class="table-link" data-assign-engineering-owner="${e.id}">指定负责人</button><button class="table-link" data-engineering-members="${e.id}">成员管理</button>`:''}</div></td></tr>`;
 }).join('')||'<tr><td colspan="7" class="empty">没有符合条件的工程，请调整搜索词或筛选条件。</td></tr>'}</tbody></table></div><div class="engineering-list-footer"><span role="status">显示 ${rows.length} / ${engineeringProjects.length} 个工程</span><span>待交付：已完成且未标记交付的视频项目</span></div>`;
}
function updateEngineeringRows(){const target=$('#engineering-list-results');if(target)target.innerHTML=engineeringRows()}
function engineeringIndex(){
 return (ADMIN_SURFACE?fixedActionHeading:title)(ADMIN_SURFACE?'工程管理':'全部工程','一个工程包含多个视频项目，不同工程相互独立。',`${canManageEngineerings()?btn('＋ 新建工程','data-portfolio-action="new"',true):''}`)+`<div class="panel engineering-list-panel"><div class="engineering-list-toolbar"><input class="search" id="engineering-search" aria-label="搜索工程" placeholder="搜索工程、主题、客户或负责人" value="${esc(engineeringListState.search)}"><label>负责人<select id="engineering-owner-filter" aria-label="筛选负责人"><option value="all">全部负责人</option>${engineeringListOwners()}<option value="__unassigned__" ${engineeringListState.owner==='__unassigned__'?'selected':''}>未指定负责人</option></select></label><label>状态<select id="engineering-status-filter" aria-label="筛选工程状态"><option value="all">全部状态</option><option value="active" ${engineeringListState.status==='active'?'selected':''}>进行中</option><option value="archived" ${engineeringListState.status==='archived'?'selected':''}>已归档</option></select></label><label>排序<select id="engineering-sort" aria-label="工程排序">${[['updated_desc','更新时间：新到旧'],['updated_asc','更新时间：旧到新'],['created_desc','创建时间：新到旧'],['created_asc','创建时间：旧到新'],['owner_asc','负责人：正序'],['owner_desc','负责人：倒序']].map(([id,label])=>`<option value="${id}" ${engineeringListState.sort===id?'selected':''}>${label}</option>`).join('')}</select></label><button class="text-button" data-engineering-list-reset>重置筛选</button></div><div id="engineering-list-results">${engineeringRows()}</div></div>`;
}
function engineeringDetail(id){
 const e=engineeringById(id);if(!e)return title('工程不存在','请返回工程列表选择工程。','<a class="btn" href="#engineerings">返回工程列表</a>');
 const projects=allVideoProjects().filter(p=>p.engineering_id===id);
 return `<a class="back" href="#engineerings">← 全部工程</a>`+title(esc(e.name),esc(e.theme),`${!ADMIN_SURFACE?btn('进入创作',`data-enter-engineering="${id}"`,true):''}${canManageEngineerings()?btn('管理工程',`data-edit-engineering="${id}"`)+btn('指定负责人',`data-assign-engineering-owner="${id}"`)+btn('成员管理',`data-engineering-members="${id}"`):''}${canManageEngineerings()&&e.status==='active'?btn('＋ 新建视频项目',`data-new-engineering-video="${id}"`,true):''}`)+`<div class="panel engineering-info"><div><span class="meta">客户 / 品牌</span><strong>${esc(e.client||'待填写')}</strong></div><div><span class="meta">负责人</span><strong>${esc(e.owner||'待指定')}</strong></div><div><span class="meta">状态</span><strong>${e.status==='active'?'进行中':'已归档'}</strong></div><div><span class="meta">视频项目</span><strong>${projects.length} 个</strong></div><p>${esc(e.description||'暂无工程说明')}</p></div>${e.status==='archived'?'<div class="notice">工程已归档，现有内容可查看；恢复工程后可继续制作。</div>':''}<div class="panel"><div class="panel-heading"><h2>下属视频项目</h2><span class="meta">工程 → 视频项目 → 剧本 / 分镜 / 生成 / 交付</span></div>${projects.length?`<div class="table-wrap"><table><thead><tr><th>视频项目</th><th>状态</th><th>进度</th><th>时长</th><th>操作</th></tr></thead><tbody>${projects.map(p=>`<tr><td><strong>${esc(p.name)}</strong><div class="meta">${esc(p.id)}</div></td><td>${badge(p.status)}</td><td>${Number(p.progress)||0}%</td><td>${Number(p.duration)||0} 秒</td><td>${ADMIN_SURFACE?`<button class="table-link" data-view-video="${p.id}">项目资料</button>${can('engineering.manage')&&e.status==='active'?` · <button class="table-link" data-manage-video="${p.id}">管理</button>`:''}`:`<button class="table-link" data-open-engineering-video="${p.id}">打开项目</button>`}</td></tr>`).join('')}</tbody></table></div>`:'<div class="engineering-empty"><h3>开始这个工程的第一支视频</h3><p>该工程拥有独立的项目与素材空间。</p></div>'}</div>`;
}
function engineeringContext(){
 const e=currentEngineering();return `<div class="engineering-context"><div><span class="meta">当前工程</span><strong>${esc(e?.name||'未选择')}</strong><span>${esc(e?.theme||'')}${e?.status==='archived'?' · 已归档':''}</span></div><a class="btn" href="#engineerings">切换工程</a></div>`;
}
function engineeringWorkbench(){const e=currentEngineering();return fixedActionHeading(esc(e?.name||'工程工作台'),'从需求到成片，推进当前工程的每个视频项目。',e?.status==='active'?btn('＋ 新建项目','data-action="new"',true):'')+`<div class="portfolio-intro"><div><span class="eyebrow">KAKA STUDIO · ${esc(e?.theme||'VIDEO PRODUCTION')}</span><h2>${esc(e?.name||'创作工作台')}</h2><p>${esc(e?.description||'创建视频项目，明确主题、受众与制作目标。')}</p></div></div><div class="stats">${[['视频项目',state.projects.length,'projects'],['待审核',state.projects.filter(p=>p.status==='待审核').length,'reviews'],['已交付',state.projects.filter(p=>p.status==='已完成').length,'deliveries']].map(([label,count,route])=>`<a class="stat stat-link" href="#${route}"><div class="stat-top">${label}</div><strong>${count}</strong></a>`).join('')}</div><div class="panel"><div class="panel-heading"><h2>工程视频项目</h2><a class="text-button" href="#projects">查看全部</a></div>${projectTable(state.projects)}</div>`+workflow()}
function engineeringAssets(){return title('工程素材','集中管理当前工程的参考资料。',btn('＋ 上传素材','data-action="upload"',true))+`<div class="notice">上传文件保存在当前浏览器，按工程分开显示。</div><div class="panel"><div class="detail-body">${state.assets.map(a=>`<div class="status-line"><span>${esc(a.name)}</span><button class="table-link" data-asset-download="${a.id}">下载原文件</button></div>`).join('')||'<div class="empty">当前工程还没有素材，可以上传图片、视频或参考文档。</div>'}</div></div>`}
function ownerOptions(users, selected, allowEmpty=false){
 return `<option value="" ${selected?'':'selected'} ${allowEmpty?'':'disabled'}>${allowEmpty?'暂不指定':users.length?'请选择负责人':'暂无符合条件的负责人'}</option>`+users.map(u=>`<option value="${esc(u.id)}" ${u.id===selected?'selected':''}>${esc(u.display_name)} (@${esc(u.username)}) · ${esc(roleLabel(u.role))}</option>`).join('');
}
async function engineeringForm(id){
 if(!canManageEngineerings())return;
 const e=id?engineeringById(id):null;
 let candidates;try{candidates=(await api('/engineering-projects/owner-candidates')).items}catch(error){return toast(error.message)}
 openModal(e?'管理工程':'新建工程',`<form id="engineering-form"><div class="modal-body"><div class="fields">${[['name','工程名称',e?.name,60],['theme','工程主题',e?.theme,100],['client','客户 / 品牌',e?.client,100]].map(([name,label,value,max])=>`<label class="field">${label}<input name="${name}" value="${esc(value||'')}" maxlength="${max}" ${['name','theme'].includes(name)?'required':''}></label>`).join('')}<label class="field full">工程说明<textarea name="description" maxlength="1000">${esc(e?.description||'')}</textarea></label><label class="field full">负责人<select name="owner_user_id">${ownerOptions(candidates,e?.owner_user_id,true)}</select></label>${e?`<label class="field full">工程状态<select name="status"><option value="active" ${e.status==='active'?'selected':''}>进行中</option><option value="archived" ${e.status==='archived'?'selected':''}>已归档</option></select></label>`:''}</div><p class="help">归档会保留项目资料，恢复工程后可继续编辑。</p><p class="form-error" hidden></p></div><div class="modal-footer"><button type="button" class="btn" data-action="close">取消</button><button class="btn primary">保存工程</button></div></form>`);
 $('#engineering-form').onsubmit=async ev=>{ev.preventDefault();const form=ev.target,b=form.querySelector('.primary');b.disabled=true;try{const data=Object.fromEntries(new FormData(form));data.owner_user_id=data.owner_user_id||null;if(e)data.revision=e.revision;const saved=await api('/engineering-projects'+(id?'/'+id:''),{method:e?'PATCH':'POST',body:JSON.stringify(data)});$('#modal').close();await refreshPortfolio();if(!e){setEngineering(saved.id);location.hash='engineering/'+saved.id;render()}toast(e?'工程已保存':'工程已创建，可继续添加视频项目')}catch(error){inlineError(form,error.message)}finally{b.disabled=false}};
}
async function assignEngineeringOwner(id){
 const e=engineeringById(id);if(!e||!canManageEngineerings())return;
 let candidates;try{candidates=(await api('/engineering-projects/owner-candidates')).items}catch(error){return toast(error.message)}
 openModal('指定工程负责人',`<form id="engineering-owner-form"><div class="modal-body"><p>${esc(e.name)}</p><label class="field" style="margin-top:16px">负责人<select name="owner_user_id" required>${ownerOptions(candidates,e.owner_user_id)}</select></label><p class="help">仅可选择已启用且具有负责人资格的注册用户。</p><p class="form-error" hidden></p></div><div class="modal-footer"><button class="btn" type="button" data-action="close">取消</button><button class="btn primary" ${candidates.length?'':'disabled'}>保存负责人</button></div></form>`);
 $('#engineering-owner-form').onsubmit=async ev=>{ev.preventDefault();const form=ev.target,button=form.querySelector('.primary');button.disabled=true;try{await api('/engineering-projects/'+id+'/owner',{method:'PATCH',body:JSON.stringify({owner_user_id:new FormData(form).get('owner_user_id'),revision:e.revision})});$('#modal').close();await refreshPortfolio();toast('负责人已更新')}catch(error){inlineError(form,error.message)}finally{button.disabled=false}};
}
function createEngineeringVideo(id=activeEngineeringId){
 const e=engineeringById(id);if(!can('projects.write')||e?.status!=='active')return toast('当前工程不可新建视频项目');
 openModal('新建视频项目',`<form id="engineering-video-form"><div class="modal-body"><div class="notice">所属工程：${esc(e.name)}</div><div class="fields"><label class="field full">项目名称<input name="name" required maxlength="100" placeholder="例如：品牌宣传片 · 第一期"></label><label class="field full">内容需求<textarea name="theme" required maxlength="4000" placeholder="描述这支视频的内容与制作目标"></textarea></label><label class="field">目标时长（秒）<input name="duration" type="number" min="10" max="600" value="45" required></label><label class="field">目标受众<input name="audience" maxlength="100" placeholder="例如：品牌客户"></label><label class="field">画面风格<input name="style" maxlength="100" value="${id==='aquarium'?'闭馆后的拟人轻喜剧':'品牌宣传'}"></label><label class="field">展示渠道<input name="channel" maxlength="100" value="视频号"></label></div><p class="form-error" hidden></p></div><div class="modal-footer"><button class="btn" type="button" data-action="close">取消</button><button class="btn primary">创建项目</button></div></form>`);
 $('#engineering-video-form').onsubmit=async ev=>{ev.preventDefault();const form=ev.target,b=form.querySelector('.primary');b.disabled=true;try{const payload=Object.fromEntries(new FormData(form));payload.duration=Number(payload.duration);const p=await api('/projects',{method:'POST',body:JSON.stringify({engineering_id:id,payload})});(projectGroups[id]||=[]).unshift(p);rememberProject(p);cachePortfolio();$('#modal').close();location.hash=ADMIN_SURFACE?'engineering/'+id:'project/'+p.id;render();toast('视频项目已创建')}catch(error){inlineError(form,error.message)}finally{b.disabled=false}};
}
newProject=()=>createEngineeringVideo();
async function manageableVideo(id){
 if(!canManageEngineerings())return null;
 await projectSyncChain;
 if(projectSyncFailed)throw Error('请先处理未同步的项目草稿，再管理项目');
 const p=projectById(id);if(!p)throw Error('项目不存在，请刷新列表');
 if(engineeringById(p.engineering_id)?.status!=='active')throw Error('工程已归档，请先恢复工程');
 return p;
}
async function manageVideo(id){
 let p;try{p=await manageableVideo(id)}catch(error){return toast(error.message)}if(!p)return;
 openModal('管理视频项目',`<div class="modal-body"><h3 class="move-project-title">${esc(p.name)}</h3><p>所属工程：${esc(engineeringById(p.engineering_id)?.name||'')}</p><div class="video-management-actions"><button data-video-operation="rename" data-video-id="${esc(p.id)}"><strong>重命名</strong><span>修改项目名称，保留内容与制作进度</span></button><button data-video-operation="move" data-video-id="${esc(p.id)}"><strong>移动到其他工程</strong><span>将项目文档与关联任务归入目标工程</span></button><button class="video-delete-option" data-video-operation="delete" data-video-id="${esc(p.id)}"><strong>删除项目</strong><span>移入回收站，可恢复项目与历史记录</span></button></div></div>`);
}
async function renameVideo(id){
 let p;try{p=await manageableVideo(id)}catch(error){return toast(error.message)}if(!p)return;
 openModal('重命名视频项目',`<form id="rename-video-form"><div class="modal-body"><label class="field">项目名称<input name="name" required maxlength="100" value="${esc(p.name)}" autocomplete="off"></label><p class="form-error" role="alert" hidden></p></div><div class="modal-footer"><button type="button" class="btn" data-action="close">取消</button><button class="btn primary">保存名称</button></div></form>`);
 $('#rename-video-form').onsubmit=async ev=>{ev.preventDefault();const form=ev.target,button=form.querySelector('.primary');button.disabled=true;try{await projectSyncChain;if(projectSyncFailed)throw Error('项目草稿尚未同步');const name=new FormData(form).get('name').trim();if(!name)throw Error('项目名称不能为空');await api('/projects/'+encodeURIComponent(id)+'/name',{method:'PATCH',body:JSON.stringify({name,revision:p._serverRevision})});$('#modal').close();await refreshPortfolio();toast('项目已重命名')}catch(error){inlineError(form,error.message);button.disabled=false}};
}
async function deleteVideo(id){
 let p;try{p=await manageableVideo(id)}catch(error){return toast(error.message)}if(!p)return;
 openModal('确认删除视频项目',`<form id="delete-video-form"><div class="modal-body"><h3 class="move-project-title">${esc(p.name)}</h3><p>删除后将从项目列表和工程统计中移除。项目文档、版本记录和关联任务会保留，可在本工程回收站中恢复。</p><p class="form-error" role="alert" hidden></p></div><div class="modal-footer"><button type="button" class="btn" data-action="close">取消</button><button class="btn danger">确认删除</button></div></form>`);
 $('#delete-video-form').onsubmit=async ev=>{ev.preventDefault();const form=ev.target,button=form.querySelector('.danger');button.disabled=true;try{await projectSyncChain;if(projectSyncFailed)throw Error('项目草稿尚未同步');await api('/projects/'+encodeURIComponent(id),{method:'DELETE',body:JSON.stringify({revision:p._serverRevision})});$('#modal').close();await refreshPortfolio();toast('项目已移入回收站')}catch(error){inlineError(form,error.message);button.disabled=false}};
}
async function projectTrash(){
 if(!canManageEngineerings())return;
 try{
  const {items}=await api('/projects/trash?engineering_id='+encodeURIComponent(activeEngineeringId));
  openModal('项目回收站',`<div class="modal-body"><p>所属工程：${esc(currentEngineering()?.name||'')}。恢复后项目将重新显示在该工程中。</p><div class="trash-projects">${items.map(p=>`<div class="trash-project"><div><strong>${esc(p.name)}</strong><small>删除时间：${esc(new Date(p._deletedAt).toLocaleString('zh-CN'))}</small></div><button class="table-link" data-restore-video="${esc(p.id)}" data-revision="${p._serverRevision}">恢复</button></div>`).join('')||'<div class="empty">回收站为空</div>'}</div><p id="trash-error" class="form-error" role="alert" hidden></p></div>`);
 }catch(error){toast(error.message)}
}
async function restoreVideo(button){
 if(!canManageEngineerings())return;button.disabled=true;
 try{await api('/projects/'+encodeURIComponent(button.dataset.restoreVideo)+'/restore',{method:'POST',body:JSON.stringify({revision:Number(button.dataset.revision)})});$('#modal').close();await refreshPortfolio();toast('项目已恢复')}catch(error){const box=$('#trash-error');if(box){box.hidden=false;box.textContent=error.message}else toast(error.message);button.disabled=false}
}
async function moveVideo(id){
 if(!canManageEngineerings())return;
 try{
  await projectSyncChain;
  if(projectSyncFailed)return toast('请先处理未同步的项目草稿，再移动工程');
  const groups=await api('/engineering-projects');engineeringProjects=groups.items;
 }catch(error){return toast(error.message)}
 const p=projectById(id);if(!p)return toast('项目已不存在，请重新加载项目列表');
 const source=engineeringById(p.engineering_id);
 if(source?.status!=='active')return toast('请先恢复原工程，再移动项目');
 const targets=engineeringProjects.filter(e=>e.status==='active'&&e.id!==p.engineering_id);
 openModal('移动视频项目',`<form id="move-video-form"><div class="modal-body"><h3 class="move-project-title">${esc(p.name)}</h3><p>当前工程：${esc(source.name)}</p><label class="field" style="margin-top:20px">目标工程<select name="target" required ${targets.length?'':'disabled'}><option value="" selected disabled>${targets.length?'请选择目标工程':'暂无其他进行中的工程'}</option>${targets.map(e=>`<option value="${esc(e.id)}">${esc(e.name)}${e.owner?' · 负责人 '+esc(e.owner):''}</option>`).join('')}</select></label>${targets.length?'':'<p class="help">请先在“全部工程”中新建另一个工程，再移动此项目。</p>'}<p class="help">剧本、分镜、审核、版本记录和关联生成任务将随项目移动。本机上传素材仍保留在原工程。</p><p class="form-error" role="alert" hidden></p></div><div class="modal-footer"><button type="button" class="btn" data-action="close">取消</button><button class="btn primary" ${targets.length?'':'disabled'}>确认移动</button></div></form>`);
 $('#move-video-form').onsubmit=async ev=>{
  ev.preventDefault();const form=ev.target,button=form.querySelector('.primary');button.disabled=true;
  try{
   await projectSyncChain;
   if(projectSyncFailed)throw Error('项目草稿尚未同步，未执行移动');
   const target=new FormData(form).get('target');
   if(!targets.some(e=>e.id===target))throw Error('请选择有效的目标工程');
   await api('/projects/'+encodeURIComponent(p.id),{method:'PUT',body:JSON.stringify({engineering_id:target,payload:projectPayload(p),revision:p._serverRevision})});
   $('#modal').close();await refreshPortfolio();toast('已移动至「'+engineeringById(target).name+'」');
  }catch(error){inlineError(form,error.message);button.disabled=false}
 };
}
document.addEventListener('input',e=>{if(e.target.id==='engineering-search'){engineeringListState.search=e.target.value;updateEngineeringRows()}});
document.addEventListener('change',e=>{const key={'engineering-owner-filter':'owner','engineering-status-filter':'status','engineering-sort':'sort'}[e.target.id];if(key){engineeringListState[key]=e.target.value;updateEngineeringRows()}});
document.addEventListener('click',e=>{if(e.target.closest('[data-engineering-list-reset]')){Object.assign(engineeringListState,{search:'',owner:'all',status:'all',sort:'updated_desc'});render()}});
document.addEventListener('click',async e=>{
 const b=e.target.closest('[data-portfolio-action],[data-enter-engineering],[data-edit-engineering],[data-new-engineering-video],[data-open-engineering-video],[data-move-video],[data-view-video],[data-assign-engineering-owner],[data-manage-video],[data-video-operation],[data-project-trash],[data-restore-video],[data-engineering-members]');if(!b)return;
 if(b.dataset.engineeringMembers)manageEngineeringMembers(b.dataset.engineeringMembers);
 if(b.dataset.portfolioAction==='new')engineeringForm();
 if(b.dataset.portfolioAction==='refresh')try{await refreshPortfolio()}catch(error){toast(error.message)}
 if(b.dataset.editEngineering)engineeringForm(b.dataset.editEngineering);
 if(b.dataset.assignEngineeringOwner)assignEngineeringOwner(b.dataset.assignEngineeringOwner);
 if(b.dataset.enterEngineering){try{await refreshPortfolio();setEngineering(b.dataset.enterEngineering);location.hash='overview';render()}catch(error){toast(error.message)}}
 if(b.dataset.newEngineeringVideo)createEngineeringVideo(b.dataset.newEngineeringVideo);
 if(b.dataset.openEngineeringVideo){const p=projectById(b.dataset.openEngineeringVideo);if(p){setEngineering(p.engineering_id);location.hash='project/'+p.id}}
 if(b.dataset.manageVideo)manageVideo(b.dataset.manageVideo);
 if(b.hasAttribute('data-project-trash'))projectTrash();
 if(b.dataset.restoreVideo)restoreVideo(b);
 if(b.dataset.videoOperation){const id=b.dataset.videoId;if(b.dataset.videoOperation==='rename')renameVideo(id);if(b.dataset.videoOperation==='move')moveVideo(id);if(b.dataset.videoOperation==='delete')deleteVideo(id)}
 if(b.dataset.moveVideo)moveVideo(b.dataset.moveVideo);
 if(b.dataset.viewVideo){const p=projectById(b.dataset.viewVideo);openModal('视频项目资料',`<div class="modal-body"><h3>${esc(p.name)}</h3><p>${esc(p.theme||'暂无内容需求')}</p><div class="inline-buttons">${badge(p.status)}<span class="badge">${p.duration} 秒 · ${p.shots} 个镜头</span></div>${p.script?`<details style="margin-top:20px"><summary>查看原剧本</summary><div class="script-text">${(Array.isArray(p.script)?p.script:[p.script]).map(line=>`<p>${esc(line)}</p>`).join('')}</div></details>`:''}<p class="help">具体分镜编辑与制作在创作端的对应工程中进行。</p></div>`)}
});
