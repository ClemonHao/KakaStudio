/* Personal preset management, scoped to the project that opened this page. */
(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory();else root.PresetManager=factory();
})(typeof window==='undefined'?this:window,()=>{
 'use strict';
 const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const labels={background:'背景参考图',environment:'环境与氛围',visualStyle:'画面风格',camera:'景别与运镜',lighting:'光线与色调',dialogue:'台词 / 旁白',voice:'配音与语气',sound:'环境音与音效',music:'背景音乐',overlay:'字幕 / 花字',negativePrompt:'避免出现的内容'};
 const NEW_ID='new-preset-draft';
 const newPreset=(kind='storyboard')=>({id:NEW_ID,kind,name:'',values:{}});
 let generation=0;
 function destroy(){generation++;}
 function returnHref(projectId,kind='storyboard'){return '#project/'+encodeURIComponent(projectId)+'/'+encodeURIComponent(kind==='candidate'?'抽卡生成':'剧本分镜');}
 function page(project,kind='storyboard'){
  const label=kind==='candidate'?'抽卡生成':'剧本分镜',title=kind==='candidate'?'抽卡':'分镜';
  return `<section id="preset-manager"><div class="creation-storyboard-heading"><h3>${title}自定义预设管理</h3><div class="inline-buttons"><button class="btn primary" type="button" data-new-preset disabled>新增预设</button><a class="btn" href="${esc(returnHref(project.id,kind))}">返回${label}</a></div></div><div class="notice">仅管理当前账号的${title}预设，分镜与抽卡预设独立。修改和删除不会改变已应用到项目或任务中的配置。</div><p class="preset-manager-status" role="status" aria-live="polite"></p><div class="preset-manager-undo" hidden><span></span><button class="text-button" type="button" data-undo-preset>撤销删除</button></div><div class="preset-manager-layout"><div class="preset-manager-library"><div class="preset-manager-library-heading"><h4>我的预设</h4><button type="button" class="text-button" data-reload-presets>重新载入</button></div><p class="help">切换预设会保留本页未保存的输入；重新载入将使用服务器版本。</p><div data-preset-list>正在读取预设…</div></div><div data-preset-editor></div></div></section>`;
 }
 function listHTML(items,selected){
  return items.map(p=>{
   const updated=new Date(p.updated_at||p.created_at),date=Number.isNaN(updated.getTime())?'':updated.toLocaleDateString('zh-CN');
   return `<button type="button" class="preset-manager-item ${p.id===selected?'active':''}" data-edit-preset="${esc(p.id)}" aria-pressed="${p.id===selected}"><strong>${esc(p.name)}</strong><small>版本 ${p.revision}${date?' · '+esc(date):''}</small></button>`;
  }).join('')||'<p class="help">尚无此类别的自定义预设。点击“新增预设”即可创建，也可在对应界面的高级模式中保存。</p>';
 }
 function editorForm(preset,editable,draft){
  const label=preset.kind==='candidate'?'抽卡生成':'剧本分镜',creating=preset.id===NEW_ID;
  const name=draft?.name??preset.name,values=draft?.values??preset.values;
  const sampling=draft?.sampling??(values.steps!==undefined||values.seed!==undefined);
  return `<form id="preset-edit-form" novalidate><div class="preset-manager-editor-heading"><h4>${creating?'新增预设':'查看与编辑'}</h4><span class="badge">${creating?'未保存':'版本 '+preset.revision}</span></div><label class="field">${creating?'预设名称':'预设名称（可重命名）'}<input name="name" maxlength="60" value="${esc(name)}"></label><h4>画面、背景与声音</h4><div class="fields">${Object.entries(labels).map(([key,label])=>{
   const area=['dialogue','negativePrompt'].includes(key);
   return `<label class="field ${area?'full':''}">${label}${area?`<textarea name="${key}" maxlength="4000">${esc(values[key])}</textarea>`:`<input name="${key}" maxlength="1000" value="${esc(values[key])}">`}</label>`;
  }).join('')}</div><p class="help">背景参考图保留原素材标识；修改预设不会上传或替换素材文件。</p><h4>抽卡采样参数</h4><label class="preset-manager-sampling"><input type="checkbox" name="sampling" ${sampling?'checked':''}>预设包含采样步数与随机种子</label><div class="fields" data-sampling-fields ${sampling?'':'hidden'}><label class="field">采样步数<input name="steps" type="number" min="1" max="100" value="${esc(values.steps??50)}"></label><label class="field">随机种子<input name="seed" type="number" min="0" max="9007199254740991" value="${esc(values.seed??100084)}"></label></div><p class="help">未勾选时，应用预设会保留抽卡原有采样参数；分镜始终忽略这些参数。</p><div class="preset-manager-buttons"><button class="btn" type="submit" name="action" value="save">${creating?'保存预设':'保存更改'}</button><button class="btn primary" type="submit" name="action" value="return">保存并返回${label}</button>${creating?'<button class="btn" type="button" data-cancel-new-preset>取消新增</button>':'<button class="btn danger" type="button" data-delete-preset>删除预设</button>'}</div>${editable?'':'<p class="help">当前只可查看预设。</p>'}</form>`;
 }
 function readDraft(data){
  return {name:String(data.get('name')??''),values:Object.fromEntries([...Object.keys(labels),'steps','seed'].map(k=>[k,String(data.get(k)??'')])),sampling:data.has('sampling')};
 }
 function formPayload(data,preset,snapshot){
  const draft=readDraft(data),name=draft.name.trim();
  if(!name||name.length>60)throw Error('请填写 1–60 字的预设名称');
  if(!draft.sampling){delete draft.values.steps;delete draft.values.seed;}
  return {name,kind:preset.kind||'storyboard',values:snapshot(draft.values),...(preset.id===NEW_ID?{}:{revision:preset.revision})};
 }
 function mount({api,projectId,kind='storyboard',canEdit,isCurrent,snapshot,onChanged,onReturn}){
  const root=document.querySelector('#preset-manager'),token=generation,drafts=new Map();
  if(!root)return;
  let items=[],selected=null,busy=false,deleted=null;
  const alive=()=>token===generation&&root.isConnected&&isCurrent();
  const message=(text,error=false)=>{if(!alive())return;const box=root.querySelector('.preset-manager-status');box.textContent=text;box.classList.toggle('is-error',error);};
  function lock(){
   if(!alive())return;
   const editable=canEdit();
   root.querySelectorAll('#preset-edit-form input,#preset-edit-form textarea,#preset-edit-form button,[data-undo-preset],[data-new-preset]').forEach(e=>e.disabled=busy||!editable);
   root.querySelectorAll('[data-edit-preset],[data-reload-presets]').forEach(e=>e.disabled=busy);
  }
  function render(){
   if(!alive())return;
   root.querySelector('[data-preset-list]').innerHTML=listHTML(items,selected);
   const preset=selected===NEW_ID?newPreset(kind):items.find(p=>p.id===selected);
   root.querySelector('[data-preset-editor]').innerHTML=preset?editorForm(preset,canEdit(),drafts.get(preset.id)):'<div class="preset-manager-empty">点击“新增预设”创建，或选择一份已有预设查看详细配置。</div>';
   const undo=root.querySelector('.preset-manager-undo');undo.hidden=!deleted;
   undo.querySelector('span').textContent=deleted?'已删除“'+deleted.name+'”。':'';
   lock();
  }
  async function load(){
   if(busy)return;busy=true;lock();message('正在读取个人预设…');
   try{
    const result=await api('/creation-presets?kind='+kind);if(!alive())return;
    items=result.items;drafts.clear();if(!items.some(p=>p.id===selected))selected=items[0]?.id||null;
    render();message(`共 ${items.length} 个自定义预设。`);
   }catch(error){message(error.message,true);}
   finally{busy=false;lock();}
  }
  root.addEventListener('input',event=>{
   const form=event.target.closest('#preset-edit-form');if(form&&canEdit())drafts.set(selected,readDraft(new FormData(form)));
  });
  root.addEventListener('change',event=>{
   if(event.target.name==='sampling')root.querySelector('[data-sampling-fields]').hidden=!event.target.checked;
  });
  root.addEventListener('submit',async event=>{
   const form=event.target.closest('#preset-edit-form');if(!form)return;event.preventDefault();
   if(busy||!canEdit())return;
   const preset=selected===NEW_ID?newPreset(kind):items.find(p=>p.id===selected);if(!preset)return;
   let body;try{body=formPayload(new FormData(form),preset,snapshot);}catch(error){message(error.message,true);return;}
   const returning=event.submitter?.value==='return';busy=true;lock();message('正在保存预设…');
   try{
    const creating=preset.id===NEW_ID;
    const updated=await api(creating?'/creation-presets':'/creation-presets/'+encodeURIComponent(preset.id),{method:creating?'POST':'PUT',body:JSON.stringify(body)});
    if(!alive())return;
    items=creating?[...items,updated]:items.map(p=>p.id===updated.id?updated:p);drafts.delete(preset.id);selected=updated.id;onChanged();
    if(returning){onReturn(returnHref(projectId,kind));return;}
    render();message(creating?'预设已创建，可返回对应界面选择使用。':'预设已保存，名称与配置已更新。');
   }catch(error){message(error.message+(error.status===409?'；当前输入已保留，可核对后重新载入。':''),true);}
   finally{busy=false;lock();}
  });
  root.addEventListener('click',async event=>{
   const button=event.target.closest('button');if(!button||button.disabled||busy)return;
   if(button.dataset.editPreset){selected=button.dataset.editPreset;render();message('编辑后可保存，或保存并返回来源界面。');}
   if(button.hasAttribute('data-reload-presets'))load();
   if(!canEdit())return;
   if(button.hasAttribute('data-new-preset')){selected=NEW_ID;render();message('填写名称与配置后保存，预设仅属于当前类别。');}
   if(button.hasAttribute('data-cancel-new-preset')){drafts.delete(NEW_ID);selected=items[0]?.id||null;render();message('已取消新增预设。');}
   if(button.hasAttribute('data-delete-preset')){
    const preset=items.find(p=>p.id===selected);if(!preset)return;
    busy=true;lock();message('正在删除预设…');
    try{
     const result=await api('/creation-presets/'+encodeURIComponent(preset.id),{method:'DELETE',body:JSON.stringify({revision:preset.revision})});
     if(!alive())return;
     deleted={...result,name:preset.name};items=items.filter(p=>p.id!==preset.id);drafts.delete(preset.id);selected=items[0]?.id||null;onChanged();render();message('预设已删除，已应用的镜头配置保持原样。');
    }catch(error){message(error.message,true);}finally{busy=false;lock();}
   }
   if(button.hasAttribute('data-undo-preset')&&deleted){
    busy=true;lock();message('正在撤销删除…');
    try{
     const restored=await api('/creation-presets/'+encodeURIComponent(deleted.id)+'/restore',{method:'POST',body:JSON.stringify({revision:deleted.revision})});
     if(!alive())return;
     items.push(restored);selected=restored.id;deleted=null;onChanged();render();message('预设已恢复。');
    }catch(error){message(error.message,true);}finally{busy=false;lock();}
   }
  });
  load();
 }
 return {page,listHTML,editorForm,readDraft,formPayload,returnHref,newPreset,mount,destroy};
});
