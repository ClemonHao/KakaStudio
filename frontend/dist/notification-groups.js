/* Group routing, manual notification dispatch and mock previews for administrators. */
(() => {
 'use strict';
 const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const statuses={pending:'待发送',sending:'发送中',retry:'等待重试',sent:'接口已接受',mock_sent:'模拟成功',failed:'发送失败',uncertain:'结果待核实'};
 const channelName=channel=>({email:'邮件',wechat:'微信（Server酱 Turbo）',mobile:'手机推送（Server酱 Max）',dingtalk:'钉钉'})[channel]||channel;
 const errorName=code=>({group_disabled_or_channel_removed:'分组已暂停或通道已移除',group_configuration_changed:'配置已变更，请核实后重新发起',group_channel_unavailable:'发送通道不可用',group_email_unavailable:'全局邮件配置不可用',group_wechat_unavailable:'Server酱接收配置不可用',group_dingtalk_unavailable:'钉钉机器人配置不可用',mock_connection_failure:'模拟连接失败',mock_submission_unconfirmed:'模拟提交结果待核实'})[code]||code||'—';
 let version=0,timer=null;
 const destroy=()=>{version++;clearInterval(timer);timer=null;};
 function page(){return `<div id="notification-groups"><div class="page-heading"><div><h1>通知分组</h1><p>为不同团队选择接收方式，将通知发送到指定组。</p></div><div class="actions"><button class="btn primary" id="ng-new">新建分组</button><button class="btn" id="ng-reload">重新加载分组</button></div></div>
 <div class="notice">邮件复用<a href="#email">邮件通知配置</a>中的 SMTP，各组独立设置收件人；Server酱支持 Turbo 微信通知和 Max 手机推送，可配置多个接收端。钉钉使用群机器人。新建分组默认为 Mock 模式，不发送真实消息。</div>
 <section class="panel"><div class="panel-heading"><h2>Server酱 Max 通知按钮</h2></div>
 <form id="ng-max-button" class="detail-body"><label class="field">打开卡卡工坊 · HTTPS 地址<input name="url" type="url" maxlength="2048" placeholder="https://tightly-outgrow-tactics.ngrok-free.dev"></label>
 <p class="help">系统发送的 Max 手机通知和成片中心测试通知会附上此按钮。清空地址并保存可关闭。</p>
 <button type="submit" class="btn" disabled>保存按钮链接</button><p id="ng-max-button-result" class="ng-feedback" role="status" hidden></p></form></section>
 <p class="form-error" role="alert" id="ng-error" hidden></p><div class="ng-grid"><section class="panel"><div class="panel-heading"><h2>接收分组</h2><span id="ng-total" class="help">正在加载…</span></div><div id="ng-list" class="detail-body">正在读取分组…</div></section>
 <section class="panel"><div class="panel-heading"><h2 id="ng-editor-title">分组配置</h2></div><div id="ng-editor" class="detail-body"><div class="empty">选择一个分组进行配置，或新建分组。</div></div></section></div>
 <section class="panel"><div class="panel-heading"><h2>发送到指定组</h2></div><form id="ng-send" class="detail-body"><fieldset class="ng-choice-set"><legend>接收分组（可多选）</legend><div id="ng-targets">尚无可发送分组</div></fieldset><div class="fields"><label class="field full">通知标题<input name="title" maxlength="32" required placeholder="例如：首月视频待审核"></label><label class="field full">通知内容<textarea name="body" maxlength="20000" required placeholder="填写通知内容，各渠道会使用同一段文字。"></textarea></label></div>
 <div class="ng-send-actions"><label class="field">Mock 场景<select name="mock_scenario"><option value="success">正常发送</option><option value="fail_once">首次失败后重试</option><option value="fail_always">持续失败</option><option value="uncertain">提交结果待核实</option></select></label><button type="button" class="btn" id="ng-mock">Mock 测试所选组</button><button type="submit" class="btn primary" id="ng-submit">按分组配置发送</button></div><p class="help">正常模式的组会真实发送，Mock 模式的组仅模拟。Mock 测试按钮始终不连接真实通知服务；每个接收端单独计为一条发送记录。</p><p id="ng-send-result" role="status" class="ng-feedback" hidden></p></form></section>
 <section class="panel"><div class="panel-heading"><h2>分组发送记录</h2><button class="text-button" id="ng-refresh">刷新记录</button></div><div class="ng-filters"><label>分组<select id="ng-filter-group"><option value="">全部分组</option></select></label><label>渠道<select id="ng-filter-channel"><option value="all">全部渠道</option><option value="email">邮件</option><option value="wechat">微信</option><option value="mobile">手机推送</option><option value="dingtalk">钉钉</option></select></label><label>状态<select id="ng-filter-status"><option value="all">全部状态</option>${Object.entries(statuses).map(([key,label])=>`<option value="${key}">${label}</option>`).join('')}</select></label><small>每 5 秒更新</small></div><div id="ng-records" class="empty">正在读取记录…</div><div class="ng-pagination"><span id="ng-count"></span><div><button class="btn" id="ng-prev" disabled>上一页</button><button class="btn" id="ng-next" disabled>下一页</button></div></div></section></div>`;}

 function editor(group,engineerings,readOnly){
  const g=group||{name:'',enabled:true,mode:'mock',channels:['email'],email_recipients:[],engineering_ids:[],wechat_use_global:true,private_key_count:0};
  return `<form id="ng-config"><div class="fields"><label class="field full">分组名称<input name="name" value="${esc(g.name)}" maxlength="80" required placeholder="例如：制作组、审核组"></label><label class="field">分组状态<select name="enabled"><option value="true" ${g.enabled?'selected':''}>启用</option><option value="false" ${!g.enabled?'selected':''}>暂停</option></select></label><label class="field">发送方式<select name="mode"><option value="mock" ${g.mode==='mock'?'selected':''}>Mock 模拟</option><option value="live" ${g.mode==='live'?'selected':''}>正常发送</option></select></label></div>
  <fieldset class="ng-choice-set"><legend>发送渠道（可多选）</legend>${['email','wechat','mobile','dingtalk'].map(c=>`<label class="ng-check"><input type="checkbox" name="channels" value="${c}" ${g.channels.includes(c)?'checked':''}>${channelName(c)}</label>`).join('')}</fieldset>
  <div id="ng-email-fields"><label class="field">本组邮件收件人<textarea name="email_recipients" rows="3" placeholder="每行一个邮箱，或用逗号分隔">${esc(g.email_recipients.join('\n'))}</textarea></label><p class="help">仅发送到本组收件人；SMTP 账号、发件人名称等使用全局邮件配置。</p></div>
  <div id="ng-wechat-fields"><label class="ng-check"><input type="checkbox" name="wechat_use_global" ${g.wechat_use_global?'checked':''}>同时使用服务器全局 SendKey</label><label class="field">微信 Turbo SendKey<textarea name="wechat_sendkeys" rows="3" autocomplete="off" spellcheck="false" placeholder="每行一个 SCT 开头的 SendKey，留空保留已有密钥"></textarea></label><p class="help">已保存 ${g.private_key_count} 个专用接收配置，密钥不会回显。填写新值会替换本组全部专用密钥；全局 SendKey 单独由部署人员设置。</p><label class="ng-check"><input type="checkbox" name="clear_wechat_keys">清除本组专用密钥</label><p class="help">此处填写微信通知使用的 Turbo SendKey。</p></div>
  <div id="ng-mobile-fields"><label class="ng-check"><input type="checkbox" name="mobile_use_global" ${g.mobile_use_global?'checked':''}>同时使用服务器全局 Max SendKey</label><label class="field">手机推送 SendKey<textarea name="mobile_sendkeys" rows="3" autocomplete="off" spellcheck="false" placeholder="每行一个 scx- 开头的 Max SendKey，留空保留已有密钥"></textarea></label><label class="ng-check"><input type="checkbox" name="clear_mobile_keys">清除本组手机推送密钥</label></div>
  <div id="ng-dingtalk-fields"><label class="field">机器人 access_token<input type="password" name="dingtalk_token" maxlength="256" autocomplete="new-password" placeholder="${g.dingtalk_configured?'已配置 · 留空保留':'填写 Webhook 中的 access_token'}"></label><label class="field">加签密钥<input type="password" name="dingtalk_secret" maxlength="256" autocomplete="new-password" placeholder="SEC 开头，未使用加签时留空"></label><p class="help">更换凭证时请一并填写 access_token 和加签密钥。关键词模式可使用“卡卡工坊通知”。</p><label class="ng-check"><input type="checkbox" name="clear_dingtalk">清除已保存的钉钉凭证</label></div>
  <fieldset class="ng-choice-set"><legend>自动接收以下工程的项目状态变更</legend><div class="ng-engineerings">${engineerings.map(e=>`<label class="ng-check"><input type="checkbox" name="engineering_ids" value="${esc(e.id)}" ${g.engineering_ids.includes(e.id)?'checked':''}>${esc(e.name)}</label>`).join('')||'<p class="help">暂无可绑定工程</p>'}</div><p class="help">不勾选时仅手动发送。一个工程可绑定多个组；已绑定的组暂停时，不会回退到全局收件人。</p></fieldset><p class="form-error" role="alert" hidden></p><p class="ng-feedback" id="ng-save-result" role="status" hidden></p><button class="btn primary" type="submit" ${readOnly?'disabled':''}>保存分组</button>${readOnly?'<p class="help">外部配置只读，当前不能编辑。</p>':''}</form>`;
 }

 async function mount({api,isCurrent}){
  const root=document.querySelector('#notification-groups'),token=version;
  const alive=()=>token===version&&root?.isConnected&&isCurrent();
  const $=selector=>root.querySelector(selector);
  const show=(selector,message,error=false)=>{if(!alive())return;const element=$(selector);element.textContent=message;element.hidden=!message;element.classList.toggle('is-error',error);};
  let documentData=null,engineerings=[],selectedId=null,offset=0,recordsSequence=0,refreshing=false,sending=false,saving=false,requestCache=null;
  const pageSize=20;
  function personRow(person={}){
   const id=person.id||'', channels=person.channels||[];
   const keyCell=(channel,label,prefix)=>`<td><input type="password" autocomplete="new-password" maxlength="512" name="${channel}_sendkeys" aria-label="${label}" placeholder="${channels.includes(channel)?'已保存，留空保留':prefix}"></td>`;
   return `<tr data-person="${esc(id)}"><td><input type="checkbox" name="enabled" aria-label="启用 ${esc(person.name||'新收件人')}" ${person.enabled===false?'':'checked'}></td>
    <td><input name="name" aria-label="姓名" maxlength="80" required value="${esc(person.name)}" placeholder="姓名"></td>
    <td><input type="email" name="email" aria-label="邮件地址" value="${esc(person.email_recipients?.[0])}" placeholder="name@example.com"></td>
    ${keyCell('wechat','微信 Turbo SendKey','SCT 开头')}${keyCell('mobile','手机 Max SendKey','scx- 开头')}
    <td><select name="mode" aria-label="发送模式"><option value="mock">Mock</option><option value="live" ${person.mode==='live'?'selected':''}>正常发送</option></select></td>
    <td><button type="button" class="btn" data-person-save ${id?'hidden':''}>保存</button> <button type="button" class="btn" data-person-delete>删除</button></td></tr>`;
  }
  function bindPerson(row){
   const $field=name=>row.querySelector(`[name="${name}"]`);
   if(documentData.read_only)row.querySelectorAll('input:not([form]),select,button').forEach(el=>el.disabled=true);
   const enabled=$field('enabled');
   const save=row.querySelector('[data-person-save]');
   const remove=row.querySelector('[data-person-delete]');
   const mutate=async deleting=>{
    const id=row.dataset.person;
    if(saving||sending)return false;
    if(!id){if(deleting)row.remove();return true;}
    const previous=documentData.items.find(p=>p.id===id);
    if(deleting&&!confirm(`删除收件人「${previous.name}」？`))return false;
    saving=true;enabled.disabled=true;remove.disabled=true;save.disabled=true;
    try{
     const path='/notification-people/'+encodeURIComponent(id);
     const result=await api(deleting?path+'?'+new URLSearchParams({revision:documentData.revision}):path,
      deleting?{method:'DELETE'}:{method:'PATCH',body:JSON.stringify({revision:documentData.revision,enabled:enabled.checked})});
     if(!alive())return false;
     documentData.revision=result.revision;requestCache=null;
     if(deleting){
      documentData.items=documentData.items.filter(p=>p.id!==id);row.remove();paintPeopleFilter();
     }else previous.enabled=enabled.checked;
     show('#ng-error','');return true;
    }catch(error){show('#ng-error',error.message,true);return false;}
    finally{saving=false;enabled.disabled=false;remove.disabled=false;save.disabled=false;}
   };
   enabled.onchange=async()=>{
    const previous=documentData.items.find(p=>p.id===row.dataset.person);
    if(previous&&!await mutate(false))enabled.checked=previous.enabled;
   };
   remove.onclick=()=>mutate(true);
   row.querySelectorAll('input:not([name="enabled"]), select').forEach(el=>{
    el.addEventListener('input',()=>{save.hidden=false;});
    el.addEventListener('change',()=>{save.hidden=false;});
   });
   row.querySelector('[data-person-save]').onclick=async()=>{
    if(saving||!$field('name').reportValidity()||!$field('email').reportValidity())return;
    const id=row.dataset.person, previous=documentData.items.find(item=>item.id===id);
    const address=$field('email').value.trim();
    const payload={revision:documentData.revision,name:$field('name').value.trim(),enabled:$field('enabled').checked,
     mode:$field('mode').value,channels:address?['email']:[],email_recipients:address?[address]:[]};
    for(const [channel,prefix] of [['wechat','SCT'],['mobile','scx-']]){
     const value=$field(channel+'_sendkeys').value.trim();
     if(value&&(!value.startsWith(prefix)||/\s/.test(value) )){
      show('#ng-error',channel==='wechat'?'微信请填写一个 SCT 开头的 Turbo SendKey。':'手机推送请填写一个 scx- 开头的 Max SendKey。',true);return;
     }
     if(value)payload[channel+'_sendkeys']=value;
     if(value||previous?.channels.includes(channel))payload.channels.push(channel);
    }
    if(!payload.channels.length){show('#ng-error','请至少填写一种接收方式。',true);return;}
    saving=true;
    const button=row.querySelector('[data-person-save]');button.disabled=true;
    try{
     const result=await api('/notification-groups'+(id?'/'+encodeURIComponent(id):''),{method:id?'PUT':'POST',body:JSON.stringify(payload)});
     if(!alive())return;
     documentData.revision=result.revision;
     documentData.items=documentData.items.filter(item=>item.id!==result.group.id).concat(result.group);
     row.insertAdjacentHTML('beforebegin',personRow(result.group));
     const replacement=row.previousElementSibling;row.remove();
     bindPerson(replacement);paintPeopleFilter();requestCache=null;
     show('#ng-person-status','收件人已保存。');show('#ng-error','');
    }catch(error){show('#ng-error',error.message,true);}
    finally{saving=false;button.disabled=false;}
   };
  }
  function paintPeopleFilter(){
   const filter=$('#ng-filter-group'),selected=filter.value;
   filter.innerHTML='<option value="">全部收件人</option>'+documentData.items.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
   if(documentData.items.some(p=>p.id===selected))filter.value=selected;
   $('#ng-total').textContent=documentData.items.length+' 位收件人';
  }
  function paintPeople(){
   root.querySelector('h1').textContent='人员通知';
   root.querySelector('.page-heading p').textContent='在表格中保存接收方式，再勾选本次要发送的人员。';
   root.querySelector('.notice').textContent='微信填写 SCT 开头的 Turbo SendKey，手机推送填写 scx- 开头的 Max SendKey。邮件复用系统 SMTP 配置。成片中心的通知发给所有已添加的收件人。下方测试通知只发给已启用的收件人。';
   $('#ng-editor').closest('section').hidden=true;
   root.querySelector('.ng-grid').style.display='block';
   root.querySelector('.ng-grid h2').textContent='收件人';
   $('#ng-new').textContent='新增收件人';$('#ng-new').disabled=documentData.read_only;
   $('#ng-reload').textContent='重新加载收件人';
   $('#ng-send').querySelector('fieldset').hidden=true;
   $('#ng-send').closest('section').querySelector('h2').textContent='发送测试通知';
   $('#ng-mock').textContent='Mock 测试';
   $('#ng-submit').textContent='发送';
   $('#ng-send').querySelector('.help').textContent='发送给所有已启用的收件人，按各自保存的模式执行。';
   $('#ng-records').closest('section').querySelector('h2').textContent='人员发送记录';
   $('#ng-filter-group').parentElement.firstChild.textContent='收件人';
   $('#ng-list').innerHTML=`<p id="ng-person-status" class="help" role="status" hidden></p><div class="table-wrap"><table class="ng-people-table"><thead><tr><th>启用</th><th>姓名</th><th>邮件地址</th><th>微信 Turbo SendKey</th><th>手机 Max SendKey</th><th>模式</th><th>操作</th></tr></thead><tbody>${documentData.items.map(personRow).join('')}</tbody></table></div>`;
   root.querySelectorAll('[data-person]').forEach(bindPerson);
   paintPeopleFilter();
  }
  function paint(){
   if(documentData.people_mode){paintPeople();return;}
   $('#ng-total').textContent=documentData.items.length+' 个分组';
   $('#ng-new').disabled=documentData.read_only;
   $('#ng-list').innerHTML=documentData.items.map(g=>`<article class="ng-group"><div><strong>${esc(g.name)}</strong> <span class="badge ${g.enabled?'teal':'orange'}">${g.enabled?'启用':'暂停'}</span> <span class="badge">${g.mode==='mock'?'Mock':'正常发送'}</span></div><p>${g.channels.map(channelName).join(' + ')}${g.channels.includes('email')?' · '+g.email_recipients.length+' 位邮件收件人':''}</p><p class="help">${g.engineering_ids.length?'自动通知：'+g.engineering_ids.map(id=>esc(engineerings.find(e=>e.id===id)?.name||id)).join('、'):'仅手动通知'}</p>${g.channels.includes('wechat')?`<p class="help">微信：${g.wechat_configured?g.wechat_recipient_count+' 个接收端已配置':'尚无有效接收配置，可先运行 Mock'}</p>`:''}<button class="table-link" data-ng-edit="${g.id}">配置分组</button></article>`).join('')||'<div class="empty">暂无分组，点击“新建分组”开始。</div>';
   const checked=new Set([...root.querySelectorAll('#ng-targets input:checked')].map(el=>el.value));
   $('#ng-targets').innerHTML=documentData.items.filter(g=>g.enabled).map(g=>`<label class="ng-check"><input type="checkbox" name="group_ids" value="${g.id}" ${checked.has(g.id)?'checked':''}>${esc(g.name)} <small>${g.mode==='mock'?'Mock 模拟':'正常发送'} · ${g.channels.map(channelName).join(' + ')}</small></label>`).join('')||'<p class="help">请先新建并启用分组。</p>';
   const filter=$('#ng-filter-group').value;
   $('#ng-filter-group').innerHTML='<option value="">全部分组</option>'+documentData.items.map(g=>`<option value="${g.id}" ${g.id===filter?'selected':''}>${esc(g.name)}</option>`).join('');
   root.querySelectorAll('[data-ng-edit]').forEach(button=>button.onclick=()=>edit(button.dataset.ngEdit));
  }
  function edit(id=null){
   selectedId=id;
   const group=documentData.items.find(g=>g.id===id);
   $('#ng-editor-title').textContent=group?'配置 · '+group.name:'新建分组';
   $('#ng-editor').innerHTML=editor(group,engineerings,documentData.read_only);
   const form=$('#ng-config');
   if(documentData.read_only)form.querySelectorAll('input,textarea,select,button').forEach(el=>el.disabled=true);
   const sync=()=>{const channels=[...form.querySelectorAll('[name="channels"]:checked')].map(el=>el.value);$('#ng-email-fields').hidden=!channels.includes('email');$('#ng-wechat-fields').hidden=!channels.includes('wechat');$('#ng-mobile-fields').hidden=!channels.includes('mobile');$('#ng-dingtalk-fields').hidden=!channels.includes('dingtalk');};
   form.querySelectorAll('[name="channels"]').forEach(el=>el.onchange=sync);sync();
   form.onsubmit=async event=>{
    event.preventDefault();if(saving)return;
    const values=new FormData(form),button=form.querySelector('[type="submit"]');
    const payload={revision:documentData.revision,name:values.get('name').trim(),enabled:values.get('enabled')==='true',mode:values.get('mode'),channels:values.getAll('channels'),email_recipients:[...new Set(values.get('email_recipients').split(/[\s,;，；]+/).filter(Boolean))],engineering_ids:values.getAll('engineering_ids'),wechat_use_global:values.has('wechat_use_global'),clear_wechat_keys:values.has('clear_wechat_keys')};
    const secret=form.elements.wechat_sendkeys.value;if(secret)payload.wechat_sendkeys=secret;form.elements.wechat_sendkeys.value='';
    payload.mobile_use_global=values.has('mobile_use_global');
    payload.clear_mobile_keys=values.has('clear_mobile_keys');
    if(values.get('mobile_sendkeys')?.trim())payload.mobile_sendkeys=values.get('mobile_sendkeys').trim();
    form.elements.mobile_sendkeys.value='';
    payload.clear_dingtalk=values.has('clear_dingtalk');
    for(const field of ['dingtalk_token','dingtalk_secret']){
     const value=values.get(field)?.trim();
     if(value)payload[field]=value;
     form.elements[field].value='';
    }
    saving=true;button.disabled=true;form.querySelector('.form-error').hidden=true;
    const idAtSave=selectedId;
    try{
     const result=await api('/notification-groups'+(idAtSave?'/'+encodeURIComponent(idAtSave):''),{method:idAtSave?'PUT':'POST',body:JSON.stringify(payload)});
     if(!alive())return;
     await load();if(!alive())return;edit(result.group.id);requestCache=null;show('#ng-save-result','分组已保存到外部配置文件。');
    }catch(error){if(alive()&&form.isConnected){form.querySelector('.form-error').textContent=error.message;form.querySelector('.form-error').hidden=false;}}
    finally{saving=false;if(alive()&&button.isConnected)button.disabled=documentData.read_only;}
   };
  }
  async function load(){
   const [data,engineeringData]=await Promise.all([api('/notification-groups'),api('/engineering-projects')]);
   if(!alive())return;
   documentData=data;engineerings=engineeringData.items;paint();
   const form=$('#ng-max-button');
   form.elements.url.value=data.max_button_url||'';
   form.elements.url.disabled=data.read_only;
   form.querySelector('button').disabled=data.read_only;

  }
  async function records(){
   const sequence=++recordsSequence;
   const parameters=new URLSearchParams({group_id:$('#ng-filter-group').value,channel:$('#ng-filter-channel').value,status:$('#ng-filter-status').value,offset,limit:pageSize});
   const data=await api('/notifications/records?'+parameters);
   if(!alive()||sequence!==recordsSequence)return;
   $('#ng-records').classList.remove('empty');
   $('#ng-records').innerHTML=data.items.length?`<div class="table-wrap"><table class="ng-record-table"><thead><tr><th>分组 / 通知</th><th>渠道 / 接收端</th><th>状态</th><th>时间 / 尝试次数</th><th>详情</th></tr></thead><tbody>${data.items.map(item=>`<tr><td><strong>${esc(item.group_name)}</strong><div class="meta">${esc(item.title)}</div><small class="meta">${item.project_id?'项目 '+esc(item.project_id):'手动通知'} · ${esc(item.batch_id.slice(0,8))}</small></td><td>${channelName(item.channel.replace('group_',''))}<div class="meta">${esc(item.recipient||'接收配置不可用')}</div><span class="badge">${item.mode==='mock'?'Mock 模拟':item.mode==='unavailable'?'配置不可用':item.mode==='serverchan_max'?'Max 手机推送':'正常发送'}</span></td><td><span class="badge ${['sent','mock_sent'].includes(item.status)?'teal':['failed','uncertain'].includes(item.status)?'red':'orange'}">${esc(statuses[item.status]||item.status)}</span></td><td>${esc(new Date(item.created_at).toLocaleString('zh-CN'))}<div class="meta">尝试 ${Number(item.attempts)} 次</div></td><td class="ng-record-detail">${esc(errorName(item.last_error))}${item.mode==='mock'?`<button class="table-link" data-ng-preview="${item.id}">查看模拟内容</button>`:''}</td></tr>`).join('')}</tbody></table></div>`:'<div class="empty">暂无符合条件的记录</div>';
   $('#ng-count').textContent='共 '+data.total+' 条'+(data.total?' · '+(offset+1)+'–'+Math.min(offset+pageSize,data.total):'');
   $('#ng-prev').disabled=offset===0;$('#ng-next').disabled=offset+pageSize>=data.total;
   root.querySelectorAll('[data-ng-preview]').forEach(button=>button.onclick=async()=>{
    try{const result=await api('/notifications/mock/messages?group_id='+encodeURIComponent(data.items.find(item=>item.id===button.dataset.ngPreview).group_id));if(!alive())return;const message=result.items.find(item=>item.notification_id===button.dataset.ngPreview);if(!message){show('#ng-error','暂无成功的模拟内容，可能尚未发送成功或已超出最近 20 条。',true);return;}openModal('分组通知 · 模拟内容',`<div class="modal-body"><p>${esc(message.group_name)} · ${channelName(message.channel)}</p>${message.sender?`<p>发件人：${esc(message.sender)}</p>`:''}<p>接收端：${esc(message.recipient)}</p><pre class="json-preview">${esc(message.body)}</pre></div>`);}catch(error){show('#ng-error',error.message,true);}
   });
  }
  async function refresh(){if(refreshing||!alive())return;refreshing=true;try{await records();}catch(error){show('#ng-error',error.message,true);}finally{refreshing=false;}}
  async function send(forceMock){
   if(sending||saving||!documentData)return;
   const values=new FormData($('#ng-send')),ids=documentData.people_mode?documentData.items.filter(p=>p.enabled).map(p=>p.id):values.getAll('group_ids');
   if(!ids.length){show('#ng-send-result','请至少勾选一个已保存且启用的接收对象。',true);return;}
   const payload={group_ids:ids,title:values.get('title').trim()||(forceMock?'卡卡工坊 · 通知测试':''),body:values.get('body').trim()||(forceMock?'这是一条通知 Mock 测试。':''),config_revision:documentData.revision,force_mock:forceMock,mock_scenario:forceMock?values.get('mock_scenario'):'success'};
   if(!payload.title||!payload.body){show('#ng-send-result','请填写标题和通知内容。',true);return;}
   const signature=JSON.stringify(payload);
   if(!requestCache||requestCache.signature!==signature)requestCache={signature,key:crypto.randomUUID?crypto.randomUUID():'groups-'+Date.now()+'-'+Math.random().toString(36).slice(2)};
   payload.idempotency_key=requestCache.key;sending=true;$('#ng-submit').disabled=true;$('#ng-mock').disabled=true;
   try{const result=await api('/notifications/send',{method:'POST',body:JSON.stringify(payload)});if(!alive())return;requestCache=null;const mockCount=result.deliveries.filter(item=>item.mode==='mock').length;show('#ng-send-result','已入队 '+result.notification_ids.length+' 条，其中 '+mockCount+' 条为模拟发送。批次：'+result.batch_id.slice(0,8));offset=0;await refresh();}
   catch(error){show('#ng-send-result',error.message+(error.status===409?' 请重新加载通知配置。':' 可重试本次请求。'),true);}
   finally{sending=false;if(alive()){$('#ng-submit').disabled=false;$('#ng-mock').disabled=false;}}
  }
  $('#ng-new').onclick=()=>{
   if(!documentData)return;
   if(!documentData.people_mode){edit();return;}
   const body=$('#ng-list tbody');
   body.insertAdjacentHTML('beforeend',personRow());
   bindPerson(body.lastElementChild);body.lastElementChild.querySelector('[name="name"]').focus();
  };
  $('#ng-reload').onclick=async()=>{try{await load();if(alive()&&$('#ng-config'))edit(selectedId);show('#ng-error','');}catch(error){show('#ng-error',error.message,true);}};
  $('#ng-max-button').onsubmit=async event=>{
   event.preventDefault();
   if(saving||!documentData||documentData.read_only)return;
   const form=event.currentTarget,button=form.querySelector('button'),url=form.elements.url.value.trim();
   if(url&&!url.startsWith('https://')){show('#ng-max-button-result','请填写 HTTPS 地址。',true);return;}
   saving=true;button.disabled=true;
   try{
    const result=await api('/notification-groups/max-button',{method:'PUT',body:JSON.stringify({url,revision:documentData.revision})});
    if(!alive())return;
    documentData.revision=result.revision;
    documentData.max_button_url=result.url;
    requestCache=null;
    show('#ng-max-button-result',result.url?'按钮链接已保存。':'按钮已关闭。');
   }catch(error){show('#ng-max-button-result',error.message,true);}
   finally{saving=false;if(alive())button.disabled=documentData.read_only;}
  };
  $('#ng-send').onsubmit=event=>{event.preventDefault();send(false);};$('#ng-mock').onclick=()=>send(true);
  $('#ng-refresh').onclick=refresh;
  ['#ng-filter-group','#ng-filter-channel','#ng-filter-status'].forEach(selector=>$(selector).onchange=()=>{offset=0;refresh();});
  $('#ng-prev').onclick=()=>{offset=Math.max(0,offset-pageSize);refresh();};$('#ng-next').onclick=()=>{offset+=pageSize;refresh();};
  try{await load();await refresh();if(alive()&&!documentData.people_mode&&!documentData.items.length)edit();}
  catch(error){show('#ng-error',error.message,true);}
  if(alive())timer=setInterval(()=>{if(!document.hidden)refresh();},5000);
 }
 window.NotificationGroups={page,mount,destroy};
})();
