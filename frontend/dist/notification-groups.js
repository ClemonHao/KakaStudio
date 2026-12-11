/* Group routing, manual notification dispatch and mock previews for administrators. */
(() => {
 'use strict';
 const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const statuses={pending:'待发送',sending:'发送中',retry:'等待重试',sent:'接口已接受',mock_sent:'模拟成功',failed:'发送失败',uncertain:'结果待核实'};
 const channelName=channel=>channel==='email'?'邮件':'微信 · Server酱';
 const errorName=code=>({group_disabled_or_channel_removed:'分组已暂停或通道已移除',group_configuration_changed:'配置已变更，请核实后重新发起',group_channel_unavailable:'发送通道不可用',group_email_unavailable:'全局邮件配置不可用',group_wechat_unavailable:'微信接收配置不可用',mock_connection_failure:'模拟连接失败',mock_submission_unconfirmed:'模拟提交结果待核实'})[code]||code||'—';
 let version=0,timer=null;
 const destroy=()=>{version++;clearInterval(timer);timer=null;};
 function page(){return `<div id="notification-groups"><div class="page-heading"><div><h1>通知分组</h1><p>为不同团队选择接收方式，将通知发送到指定组。</p></div><div class="actions"><button class="btn primary" id="ng-new">新建分组</button><button class="btn" id="ng-reload">重新加载分组</button></div></div>
 <div class="notice">邮件复用<a href="#email">邮件通知配置</a>中的 SMTP，各组独立设置收件人；微信使用 Server酱 SendKey，可配置多个接收端。新建分组默认为 Mock 模式，不发送真实消息。</div>
 <p class="form-error" role="alert" id="ng-error" hidden></p><div class="ng-grid"><section class="panel"><div class="panel-heading"><h2>接收分组</h2><span id="ng-total" class="help">正在加载…</span></div><div id="ng-list" class="detail-body">正在读取分组…</div></section>
 <section class="panel"><div class="panel-heading"><h2 id="ng-editor-title">分组配置</h2></div><div id="ng-editor" class="detail-body"><div class="empty">选择一个分组进行配置，或新建分组。</div></div></section></div>
 <section class="panel"><div class="panel-heading"><h2>发送到指定组</h2></div><form id="ng-send" class="detail-body"><fieldset class="ng-choice-set"><legend>接收分组（可多选）</legend><div id="ng-targets">尚无可发送分组</div></fieldset><div class="fields"><label class="field full">通知标题<input name="title" maxlength="32" required placeholder="例如：首月视频待审核"></label><label class="field full">通知内容<textarea name="body" maxlength="20000" required placeholder="填写通知内容，邮件与微信会使用同一段文字。"></textarea></label></div>
 <div class="ng-send-actions"><label class="field">Mock 场景<select name="mock_scenario"><option value="success">正常发送</option><option value="fail_once">首次失败后重试</option><option value="fail_always">持续失败</option><option value="uncertain">提交结果待核实</option></select></label><button type="button" class="btn" id="ng-mock">Mock 测试所选组</button><button type="submit" class="btn primary" id="ng-submit">按分组配置发送</button></div><p class="help">正常模式的组会真实发送，Mock 模式的组仅模拟。Mock 测试按钮始终不连接真实邮件或微信服务；每个接收端单独计为一条发送记录。</p><p id="ng-send-result" role="status" class="ng-feedback" hidden></p></form></section>
 <section class="panel"><div class="panel-heading"><h2>分组发送记录</h2><button class="text-button" id="ng-refresh">刷新记录</button></div><div class="ng-filters"><label>分组<select id="ng-filter-group"><option value="">全部分组</option></select></label><label>渠道<select id="ng-filter-channel"><option value="all">全部渠道</option><option value="email">邮件</option><option value="wechat">微信</option></select></label><label>状态<select id="ng-filter-status"><option value="all">全部状态</option>${Object.entries(statuses).map(([key,label])=>`<option value="${key}">${label}</option>`).join('')}</select></label><small>每 5 秒更新</small></div><div id="ng-records" class="empty">正在读取记录…</div><div class="ng-pagination"><span id="ng-count"></span><div><button class="btn" id="ng-prev" disabled>上一页</button><button class="btn" id="ng-next" disabled>下一页</button></div></div></section></div>`;}

 function editor(group,engineerings,readOnly){
  const g=group||{name:'',enabled:true,mode:'mock',channels:['email'],email_recipients:[],engineering_ids:[],wechat_use_global:true,private_key_count:0};
  return `<form id="ng-config"><div class="fields"><label class="field full">分组名称<input name="name" value="${esc(g.name)}" maxlength="80" required placeholder="例如：制作组、审核组"></label><label class="field">分组状态<select name="enabled"><option value="true" ${g.enabled?'selected':''}>启用</option><option value="false" ${!g.enabled?'selected':''}>暂停</option></select></label><label class="field">发送方式<select name="mode"><option value="mock" ${g.mode==='mock'?'selected':''}>Mock 模拟</option><option value="live" ${g.mode==='live'?'selected':''}>正常发送</option></select></label></div>
  <fieldset class="ng-choice-set"><legend>发送渠道（可多选）</legend>${['email','wechat'].map(c=>`<label class="ng-check"><input type="checkbox" name="channels" value="${c}" ${g.channels.includes(c)?'checked':''}>${channelName(c)}</label>`).join('')}</fieldset>
  <div id="ng-email-fields"><label class="field">本组邮件收件人<textarea name="email_recipients" rows="3" placeholder="每行一个邮箱，或用逗号分隔">${esc(g.email_recipients.join('\n'))}</textarea></label><p class="help">仅发送到本组收件人；SMTP 账号、发件人名称等使用全局邮件配置。</p></div>
  <div id="ng-wechat-fields"><label class="ng-check"><input type="checkbox" name="wechat_use_global" ${g.wechat_use_global?'checked':''}>同时使用服务器全局 SendKey</label><label class="field">本组 SendKey<textarea name="wechat_sendkeys" rows="3" autocomplete="off" spellcheck="false" placeholder="每行一个 SCT 开头的 SendKey，留空保留已有密钥"></textarea></label><p class="help">已保存 ${g.private_key_count} 个专用接收配置，密钥不会回显。填写新值会替换本组全部专用密钥；全局 SendKey 单独由部署人员设置。</p><label class="ng-check"><input type="checkbox" name="clear_wechat_keys">清除本组专用密钥</label><p class="help">SendKey 对应 Server酱已配置的接收端，并非直接填写微信号或微信群名称。</p></div>
  <fieldset class="ng-choice-set"><legend>自动接收以下工程的项目状态变更</legend><div class="ng-engineerings">${engineerings.map(e=>`<label class="ng-check"><input type="checkbox" name="engineering_ids" value="${esc(e.id)}" ${g.engineering_ids.includes(e.id)?'checked':''}>${esc(e.name)}</label>`).join('')||'<p class="help">暂无可绑定工程</p>'}</div><p class="help">不勾选时仅手动发送。一个工程可绑定多个组；已绑定的组暂停时，不会回退到全局收件人。</p></fieldset><p class="form-error" role="alert" hidden></p><p class="ng-feedback" id="ng-save-result" role="status" hidden></p><button class="btn primary" type="submit" ${readOnly?'disabled':''}>保存分组</button>${readOnly?'<p class="help">外部配置只读，当前不能编辑。</p>':''}</form>`;
 }

 async function mount({api,isCurrent}){
  const root=document.querySelector('#notification-groups'),token=version;
  const alive=()=>token===version&&root?.isConnected&&isCurrent();
  const $=selector=>root.querySelector(selector);
  const show=(selector,message,error=false)=>{if(!alive())return;const element=$(selector);element.textContent=message;element.hidden=!message;element.classList.toggle('is-error',error);};
  let documentData=null,engineerings=[],selectedId=null,offset=0,recordsSequence=0,refreshing=false,sending=false,saving=false,requestCache=null;
  const pageSize=20;
  function paint(){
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
   const sync=()=>{const channels=[...form.querySelectorAll('[name="channels"]:checked')].map(el=>el.value);$('#ng-email-fields').hidden=!channels.includes('email');$('#ng-wechat-fields').hidden=!channels.includes('wechat');};
   form.querySelectorAll('[name="channels"]').forEach(el=>el.onchange=sync);sync();
   form.onsubmit=async event=>{
    event.preventDefault();if(saving)return;
    const values=new FormData(form),button=form.querySelector('[type="submit"]');
    const payload={revision:documentData.revision,name:values.get('name').trim(),enabled:values.get('enabled')==='true',mode:values.get('mode'),channels:values.getAll('channels'),email_recipients:[...new Set(values.get('email_recipients').split(/[\s,;，；]+/).filter(Boolean))],engineering_ids:values.getAll('engineering_ids'),wechat_use_global:values.has('wechat_use_global'),clear_wechat_keys:values.has('clear_wechat_keys')};
    const secret=form.elements.wechat_sendkeys.value;if(secret)payload.wechat_sendkeys=secret;form.elements.wechat_sendkeys.value='';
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
   if(!alive())return;documentData=data;engineerings=engineeringData.items;paint();
  }
  async function records(){
   const sequence=++recordsSequence;
   const parameters=new URLSearchParams({group_id:$('#ng-filter-group').value,channel:$('#ng-filter-channel').value,status:$('#ng-filter-status').value,offset,limit:pageSize});
   const data=await api('/notifications/records?'+parameters);
   if(!alive()||sequence!==recordsSequence)return;
   $('#ng-records').classList.remove('empty');
   $('#ng-records').innerHTML=data.items.length?`<div class="table-wrap"><table class="ng-record-table"><thead><tr><th>分组 / 通知</th><th>渠道 / 接收端</th><th>状态</th><th>时间 / 尝试次数</th><th>详情</th></tr></thead><tbody>${data.items.map(item=>`<tr><td><strong>${esc(item.group_name)}</strong><div class="meta">${esc(item.title)}</div><small class="meta">${item.project_id?'项目 '+esc(item.project_id):'手动通知'} · ${esc(item.batch_id.slice(0,8))}</small></td><td>${channelName(item.channel.replace('group_',''))}<div class="meta">${esc(item.recipient||'接收配置不可用')}</div><span class="badge">${item.mode==='mock'?'Mock 模拟':item.mode==='unavailable'?'配置不可用':'正常发送'}</span></td><td><span class="badge ${['sent','mock_sent'].includes(item.status)?'teal':['failed','uncertain'].includes(item.status)?'red':'orange'}">${esc(statuses[item.status]||item.status)}</span></td><td>${esc(new Date(item.created_at).toLocaleString('zh-CN'))}<div class="meta">尝试 ${Number(item.attempts)} 次</div></td><td class="ng-record-detail">${esc(errorName(item.last_error))}${item.mode==='mock'?`<button class="table-link" data-ng-preview="${item.id}">查看模拟内容</button>`:''}</td></tr>`).join('')}</tbody></table></div>`:'<div class="empty">暂无符合条件的记录</div>';
   $('#ng-count').textContent='共 '+data.total+' 条'+(data.total?' · '+(offset+1)+'–'+Math.min(offset+pageSize,data.total):'');
   $('#ng-prev').disabled=offset===0;$('#ng-next').disabled=offset+pageSize>=data.total;
   root.querySelectorAll('[data-ng-preview]').forEach(button=>button.onclick=async()=>{
    try{const result=await api('/notifications/mock/messages?group_id='+encodeURIComponent(data.items.find(item=>item.id===button.dataset.ngPreview).group_id));if(!alive())return;const message=result.items.find(item=>item.notification_id===button.dataset.ngPreview);if(!message){show('#ng-error','暂无成功的模拟内容，可能尚未发送成功或已超出最近 20 条。',true);return;}openModal('分组通知 · 模拟内容',`<div class="modal-body"><p>${esc(message.group_name)} · ${channelName(message.channel)}</p>${message.sender?`<p>发件人：${esc(message.sender)}</p>`:''}<p>接收端：${esc(message.recipient)}</p><pre class="json-preview">${esc(message.body)}</pre></div>`);}catch(error){show('#ng-error',error.message,true);}
   });
  }
  async function refresh(){if(refreshing||!alive())return;refreshing=true;try{await records();}catch(error){show('#ng-error',error.message,true);}finally{refreshing=false;}}
  async function send(forceMock){
   if(sending||!documentData)return;
   const values=new FormData($('#ng-send')),ids=values.getAll('group_ids');
   if(!ids.length){show('#ng-send-result','请至少选择一个启用的分组。',true);return;}
   const payload={group_ids:ids,title:values.get('title').trim()||(forceMock?'卡卡工坊 · 分组通知测试':''),body:values.get('body').trim()||(forceMock?'这是一条分组通知 Mock 测试。':''),config_revision:documentData.revision,force_mock:forceMock,mock_scenario:forceMock?values.get('mock_scenario'):'success'};
   if(!payload.title||!payload.body){show('#ng-send-result','请填写标题和通知内容。',true);return;}
   const signature=JSON.stringify(payload);
   if(!requestCache||requestCache.signature!==signature)requestCache={signature,key:crypto.randomUUID?crypto.randomUUID():'groups-'+Date.now()+'-'+Math.random().toString(36).slice(2)};
   payload.idempotency_key=requestCache.key;sending=true;$('#ng-submit').disabled=true;$('#ng-mock').disabled=true;
   try{const result=await api('/notifications/send',{method:'POST',body:JSON.stringify(payload)});if(!alive())return;requestCache=null;const mockCount=result.deliveries.filter(item=>item.mode==='mock').length;show('#ng-send-result','已入队 '+result.notification_ids.length+' 条，其中 '+mockCount+' 条为模拟发送。批次：'+result.batch_id.slice(0,8));offset=0;await refresh();}
   catch(error){show('#ng-send-result',error.message+(error.status===409?' 请重新加载分组。':' 可重试本次请求。'),true);}
   finally{sending=false;if(alive()){$('#ng-submit').disabled=false;$('#ng-mock').disabled=false;}}
  }
  $('#ng-new').onclick=()=>{if(documentData)edit();};
  $('#ng-reload').onclick=async()=>{try{await load();if(alive()&&$('#ng-config'))edit(selectedId);show('#ng-error','');}catch(error){show('#ng-error',error.message,true);}};
  $('#ng-send').onsubmit=event=>{event.preventDefault();send(false);};$('#ng-mock').onclick=()=>send(true);
  $('#ng-refresh').onclick=refresh;
  ['#ng-filter-group','#ng-filter-channel','#ng-filter-status'].forEach(selector=>$(selector).onchange=()=>{offset=0;refresh();});
  $('#ng-prev').onclick=()=>{offset=Math.max(0,offset-pageSize);refresh();};$('#ng-next').onclick=()=>{offset+=pageSize;refresh();};
  try{await load();await refresh();if(alive()&&!documentData.items.length)edit();}
  catch(error){show('#ng-error',error.message,true);}
  if(alive())timer=setInterval(()=>{if(!document.hidden)refresh();},5000);
 }
 window.NotificationGroups={page,mount,destroy};
})();
