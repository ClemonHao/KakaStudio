/* Fixed-recipient email administration. Passwords never enter browser storage. */
(() => {
  'use strict';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const labels = {pending:'待发送',sending:'发送中',retry:'等待重试',sent:'SMTP 已接受',mock_sent:'模拟成功',failed:'发送失败',uncertain:'结果待核实'};
  const errors = {
    email_configuration_unavailable:'邮件配置或密码不可用，请检查配置。',
    email_configuration_changed:'发送配置已变更，请核实此条记录。',email_recipient_removed:'该收件人已从配置中移除。',
    email_connection_unavailable:'无法连接邮件服务，将按策略重试。',email_submission_unconfirmed:'提交结果不明确，请人工核实，系统不会自动重发。',
    email_tls_or_auth_not_supported:'服务器证书、加密或认证方式不可用。',mock_connection_failure:'模拟连接失败。',
    mock_submission_unconfirmed:'模拟提交结果不明确。',email_transport_error:'邮件发送异常，请检查服务配置。'
  };
  const errorText = code => errors[code] || (/^email_authentication_rejected_/.test(code) ? 'SMTP 账号认证被拒绝，请检查账号与授权码。' : /^email_(smtp|recipient)_rejected_/.test(code) ? 'SMTP 服务拒绝发送（'+code.split('_').pop()+'）。' : code || '—');
  const time = value => value ? new Date(value).toLocaleString('zh-CN') : '—';
  const recipients = value => [...new Set(value.split(/[\s,;，；]+/).filter(Boolean))];
  let generation = 0, timer = null;
  function destroy() { generation++; clearInterval(timer); timer = null; }

  function page() {
    return `<div id="email-admin"><div class="page-heading"><div><h1>邮件通知</h1><p>配置固定收件人，测试邮件通道，跟踪项目状态通知。</p></div></div>
      <div id="email-overview" class="email-overview" aria-live="polite">正在读取通知状态…</div>
      <div class="panel"><div class="panel-heading"><h2>发送配置</h2><button class="text-button" id="email-reload" type="button">重新加载配置</button></div><div class="detail-body" id="email-config"><p>正在读取配置…</p></div></div>
      <div class="panel"><div class="panel-heading"><h2>测试邮件</h2><span id="email-test-mode" class="badge">未配置</span></div><div class="detail-body">
        <p id="email-test-help">请先保存发送配置。测试只会发送到已保存的固定收件人。</p>
        <div class="email-test-actions"><label class="field" id="email-scenario-field" hidden>模拟场景<select id="email-scenario"><option value="success">正常发送</option><option value="fail_once">首次失败后重试</option><option value="fail_always">持续失败</option><option value="uncertain">提交结果待核实</option></select></label><button class="btn primary" id="email-test" type="button" disabled>发送测试邮件</button></div>
        <p id="email-test-result" role="status" class="email-feedback" hidden></p><p class="help">发送成功表示 SMTP 服务器接受了邮件，不代表收件箱已送达。未保存的修改不会用于测试。</p>
      </div></div>
      <div class="panel"><div class="panel-heading"><h2>发送记录</h2><button class="text-button" id="email-refresh" type="button">刷新记录</button></div>
        <div class="email-record-filters"><label>发送状态<select id="email-status-filter"><option value="all">全部状态</option>${Object.entries(labels).map(([key,label])=>`<option value="${key}">${label}</option>`).join('')}</select></label><label>发送模式<select id="email-mode-filter"><option value="all">全部模式</option><option value="smtp">SMTP</option><option value="mock">Mock 模拟</option></select></label><span class="help">每 5 秒更新</span></div>
        <p id="email-record-error" class="form-error" role="alert" hidden></p><div id="email-records"><div class="empty">正在读取发送记录…</div></div>
        <div class="email-pagination"><span id="email-record-count">0 条记录</span><div><button class="btn" id="email-prev" type="button" disabled>上一页</button><button class="btn" id="email-next" type="button" disabled>下一页</button></div></div>
      </div></div>`;
  }

  function formHTML(data) {
    const s = data.settings;
    const option = (value,label,selected) => `<option value="${value}" ${value===selected?'selected':''}>${label}</option>`;
    return `${data.read_only?'<div class="notice">外部配置文件为只读，当前可查看和测试；修改配置需由部署人员开放写入权限。</div>':''}${data.error_code?'<div class="form-error" role="alert">配置文件内容无效。请核对后保存一份有效配置。</div>':''}
      <form id="email-config-form"><div class="fields">
        <label class="field">通知开关<select name="enabled">${option('true','启用',String(s.enabled))}${option('false','暂停',String(s.enabled))}</select></label>
        <label class="field">发送模式<select name="mode">${option('smtp','SMTP 邮件',s.mode)}${option('mock','Mock 模拟（不发送真实邮件）',s.mode)}</select></label>
        <label class="field">发件人名称<input name="sender_name" maxlength="100" autocomplete="off" placeholder="卡卡工坊通知" value="${escape(s.sender_name ?? '卡卡工坊通知')}"><small>收件人看到的名称；留空恢复默认名称。</small></label>
        <label class="field">发件邮箱<input type="email" name="sender" maxlength="254" autocomplete="off" placeholder="studio@example.com" value="${escape(s.sender)}"></label>
        <label class="field full">固定收件人<textarea name="recipients" rows="3" spellcheck="false" placeholder="每行一个邮箱，也可用逗号分隔；最多 20 个">${escape(s.recipients.join('\n'))}</textarea><small>项目状态变化和测试邮件都会发送到这里。</small></label>
        <fieldset id="email-smtp-fields" class="email-smtp-fields field full"><legend>SMTP 服务</legend><div class="fields">
          <label class="field">SMTP 服务器<input name="smtp_host" maxlength="253" autocomplete="off" placeholder="smtp.example.com" value="${escape(s.smtp_host)}"></label>
          <label class="field">端口<input type="number" name="smtp_port" min="1" max="65535" required value="${s.smtp_port}"></label>
          <label class="field">加密方式<select name="security">${option('starttls','STARTTLS（通常为 587）',s.security)}${option('ssl','SSL/TLS（通常为 465）',s.security)}</select></label>
          <label class="field">SMTP 账号<input name="username" maxlength="320" autocomplete="off" value="${escape(s.username)}" placeholder="使用内部免认证中继时留空"></label>
          <label class="field full">SMTP 密码 / 授权码<input type="password" name="password" maxlength="4096" autocomplete="new-password" placeholder="${data.password_configured?'已配置，留空保留原密码':'填写邮件服务商提供的授权码'}"><small>${data.password_configured?'已有密码来自'+(data.password_source==='environment'?'服务器环境变量':'外部密钥文件')+'。':'尚无可用密码。'} 密码不会回显；新密码单独保存到外部密钥文件。</small></label>
          <label class="email-check"><input type="checkbox" name="clear_password">清除现有密码配置</label>
        </div></fieldset>
      </div><p class="help">配置保存在服务器外部文件中，保存后生效。暂停通知不会补发暂停期间发生的事件。</p>
      <p id="email-save-result" role="status" class="email-feedback" hidden></p><p class="form-error" role="alert" hidden></p><div class="inline-buttons"><button class="btn primary" type="submit" ${data.read_only?'disabled':''}>保存配置</button></div></form>`;
  }

  function recordsHTML(items) {
    if(!items.length) return '<div class="empty">暂无符合条件的发送记录</div>';
    return `<div class="table-wrap"><table class="email-record-table"><thead><tr><th>通知 / 收件人</th><th>状态</th><th>尝试次数</th><th>创建 / 提交时间</th><th>说明</th></tr></thead><tbody>${items.map(item=>`<tr>
      <td><strong>${escape(item.title)}</strong><div class="meta">${escape(item.recipient)}</div><small class="meta">${item.mode==='mock'?'Mock 模拟':'SMTP'} · ${item.project_id?'项目 '+escape(item.project_id):'测试邮件'}<br>记录 ${escape(item.id.slice(0,8))}</small></td>
      <td><span class="badge ${['sent','mock_sent'].includes(item.status)?'teal':['failed','uncertain'].includes(item.status)?'red':'orange'}">${escape(labels[item.status]||item.status)}</span></td>
      <td>${Number(item.attempts)}</td><td class="timestamp">${escape(time(item.created_at))}<div class="meta">提交：${escape(time(item.sent_at))}</div></td><td class="email-record-detail">${escape(errorText(item.last_error))}</td>
    </tr>`).join('')}</tbody></table></div>`;
  }

  async function mount({api,isCurrent}) {
    const root = document.querySelector('#email-admin'), token = generation;
    const alive = () => token===generation && root?.isConnected && isCurrent();
    const find = selector => root.querySelector(selector);
    const show = (selector,text,error=false) => { if(!alive())return; const el=find(selector); el.textContent=text; el.hidden=!text; el.classList.toggle('is-error',error); };
    let config = null, ready = false, busy = false, saving = false, offset = 0, recordsVersion = 0, refreshBusy = false, testKey = null, testScenario = null;
    const pageSize = 20;

    function updateTest() {
      if(!config) return;
      const mock = config.settings.mode==='mock';
      find('#email-test-mode').textContent = mock?'Mock 模拟':'SMTP 邮件';
      find('#email-scenario-field').hidden = !mock;
      find('#email-test').textContent = mock?'运行 Mock 测试':'发送测试邮件';
      find('#email-test').disabled = !ready || busy || saving;
      find('#email-test-help').textContent = !ready?'通知尚未启用或配置不完整，请保存有效配置后再测试。': mock?'使用已保存的固定收件人模拟发送，不连接 SMTP。':'将向已保存的 '+config.settings.recipients.length+' 个固定收件人发送真实测试邮件。';
    }
    async function status() {
      const data = await api('/integrations/email/status');
      if(!alive())return;
      ready = data.configured;
      find('#email-overview').innerHTML = `<span class="badge ${ready?'teal':'orange'}">${ready?'通知已启用':'通知未启用'}</span><span>${data.mode==='mock'?'Mock 模拟':data.mode==='smtp'?'SMTP 邮件':'等待配置'}</span><span>${data.recipient_count} 个固定收件人</span><p>${Object.entries(data.counts).map(([key,count])=>escape(labels[key]||key)+' '+Number(count)).join(' · ')||'暂无邮件通知'}</p>${data.error_code?'<p class="form-error">邮件配置或密码不可用，请检查配置。</p>':''}`;
      updateTest();
    }
    async function loadConfig() {
      const data = await api('/integrations/email/config');
      renderConfig(data);
    }
    function renderConfig(data) {
      if(!alive()) return;
      config = data;
      find('#email-config').innerHTML = formHTML(data);
      const form = find('#email-config-form');
      if(data.read_only) form.querySelectorAll('input,select,textarea,button').forEach(el=>el.disabled=true);
      const sync = () => {find('#email-smtp-fields').hidden=form.elements.mode.value==='mock';};
      form.elements.mode.onchange=sync; sync();
      form.onsubmit=async event=>{
        event.preventDefault();
        const button=form.querySelector('[type="submit"]'), values=new FormData(form);
        const body={revision:config.revision,enabled:values.get('enabled')==='true',mode:values.get('mode'),
          sender:values.get('sender').trim()||null,sender_name:values.get('sender_name').trim(),recipients:recipients(values.get('recipients')),
          smtp_host:values.get('smtp_host').trim()||null,smtp_port:Number(values.get('smtp_port')),
          security:values.get('security'),username:values.get('username').trim()||null,clear_password:values.has('clear_password')};
        const password = form.elements.password.value;
        if(password)body.password=password;
        // Clear immediately, including on network errors; never retain in page state.
        form.elements.password.value='';
        saving=true; button.disabled=true; updateTest();
        show('#email-save-result',''); const errorBox=form.querySelector('.form-error'); errorBox.hidden=true;
        try {
          const saved=await api('/integrations/email/config',{method:'PUT',body:JSON.stringify(body)});
          if(!alive())return;
          renderConfig(saved);
          testKey=null;
          show('#email-save-result','配置已保存到外部文件。');
          await status();
        }catch(error){if(alive()&&form.isConnected){errorBox.textContent=error.message;errorBox.hidden=false;}}
        finally {saving=false;if(alive()){button.disabled=false;updateTest();}}
      };
      updateTest();
    }
    async function records() {
      const version = ++recordsVersion;
      const params = new URLSearchParams({status:find('#email-status-filter').value,mode:find('#email-mode-filter').value,offset,limit:pageSize});
      try {
        const data = await api('/integrations/email/records?'+params);
        if(!alive()||version!==recordsVersion)return;
        find('#email-records').innerHTML=recordsHTML(data.items);
        find('#email-record-count').textContent='共 '+data.total+' 条'+(data.total?' · '+(offset+1)+'–'+Math.min(offset+pageSize,data.total):'');
        find('#email-prev').disabled=offset===0;
        find('#email-next').disabled=offset+pageSize>=data.total;
        show('#email-record-error','');
      }catch(error){if(version===recordsVersion)show('#email-record-error',error.message,true);}
    }
    async function refresh() {
      if(!alive()||refreshBusy)return;
      refreshBusy=true;
      try{await Promise.all([status(),records()]);}catch(error){show('#email-record-error',error.message,true);}
      finally{refreshBusy=false;}
    }
    find('#email-reload').onclick=async()=>{
      try{await loadConfig();await status();}catch(error){show('#email-record-error',error.message,true);}
    };
    find('#email-refresh').onclick=refresh;
    ['#email-status-filter','#email-mode-filter'].forEach(selector=>find(selector).onchange=()=>{offset=0;records();});
    find('#email-prev').onclick=()=>{offset=Math.max(0,offset-pageSize);records();};
    find('#email-next').onclick=()=>{offset+=pageSize;records();};
    find('#email-scenario').onchange=()=>{testKey=null;};
    find('#email-test').onclick=async()=>{
      if(busy||saving||!ready||!config)return;
      busy=true;updateTest();
      const scenario=config.settings.mode==='mock'?find('#email-scenario').value:'success';
      if(!testKey||testScenario!==scenario){testKey=crypto.randomUUID?crypto.randomUUID():'mail-'+Date.now()+'-'+Math.random().toString(36).slice(2);testScenario=scenario;}
      try{
        const result=await api('/integrations/email/test',{method:'POST',body:JSON.stringify({idempotency_key:testKey,mock_scenario:scenario,config_revision:config.revision})});
        if(!alive())return;
        testKey=null;
        show('#email-test-result',(result.mode==='mock'?'模拟测试':'测试邮件')+'已加入队列，共 '+result.notification_ids.length+' 条。发送结果将在下方更新。');
        offset=0;await refresh();
      }catch(error){show('#email-test-result',error.message+(error.status===409?' 请先重新加载配置。':' 可重试本次请求。'),true);}
      finally{busy=false;if(alive())updateTest();}
    };
    try {await loadConfig();await refresh();}
    catch(error){if(alive())find('#email-config').innerHTML='<p class="form-error" role="alert">'+escape(error.message)+'</p>';}
    if(alive())timer=setInterval(()=>{if(!document.hidden)refresh();},5000);
  }
  window.EmailAdmin={page,mount,destroy};
})();
