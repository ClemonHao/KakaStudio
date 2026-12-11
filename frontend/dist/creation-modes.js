/* Shared storyboard / candidate editor. Mode switches hide controls, never reset them. */
(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory();
 else root.CreationModes=factory();
})(typeof window==='undefined'?this:window,()=>{
 'use strict';
 const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const presets=[
  {id:'original',name:'沿用当前设置',note:'保留现有动作描述及全部细节。',values:{}},
  {id:'animation',name:'3D 动画 · 角色表演',note:'适合角色日常、短剧对白和表情表演。',values:{visualStyle:'3D 卡通动画，角色形象一致，表情自然生动',camera:'固定中景，轻微缓慢推进',lighting:'柔和室内光，主体清晰'}},
  {id:'comedy',name:'轻喜剧 · 夸张反应',note:'适合惊讶、误会、搞笑反应等短剧场景。',values:{visualStyle:'3D 卡通轻喜剧，夸张但连贯的表演',camera:'中景切特写，突出反应',lighting:'明快清晰，色彩自然'}},
  {id:'cinematic',name:'电影感 · 场景叙事',note:'适合开场、空间展示与情绪叙事。',values:{visualStyle:'电影质感，细腻材质，主体与空间层次清晰',camera:'全景缓慢推进，平稳运镜',lighting:'柔和光影，保留暗部细节'}},
  {id:'nature',name:'自然纪实 · 生物展示',note:'适合游动、观察与自然环境展示。',values:{visualStyle:'自然纪实，形态真实，动作流畅',camera:'平稳跟拍，避免剧烈移动',lighting:'自然光，真实水波与反射'}},
  {id:'product',name:'产品展示 · 简洁背景',note:'适合单主体、静物和产品细节展示。',values:{visualStyle:'简洁产品展示，主体完整，材质清晰',camera:'固定镜头，缓慢展示细节',lighting:'均匀柔光，轮廓清晰'}}
 ];
 const candidatePresets=[
  {id:'original',name:'沿用当前抽卡配置',note:'保留当前抽卡提示词与采样设置。',values:{}},
  {id:'draw-motion',name:'抽卡 · 弹性动作',note:'强调主体动作幅度和肢体弹性。',values:{visualStyle:'3D 卡通动画，动作幅度加大，肢体语言夸张有弹性',camera:'镜头平稳，仅主体表演'}},
  {id:'draw-expression',name:'抽卡 · 喜剧表情',note:'强调夸张微表情与喜剧表演。',values:{visualStyle:'面部微表情极其丰富夸张，眉飞色舞，迪士尼喜剧动画表演感',camera:'稳定中近景，突出面部反应'}},
  {id:'draw-still',name:'抽卡 · 固定背景',note:'稳定背景与镜头，突出角色动作。',values:{camera:'背景完全静止稳定，镜头平稳不晃动，仅主体角色做动作',negativePrompt:'背景漂移，镜头晃动，场景变形'}}
 ];
 const scenes=['沿用原画面','海底检票大厅','海底隧道走廊','珊瑚礁员工休息室','闭馆后的池边','室内日常','户外自然','纯色摄影棚'];
 const basicFields=['preset','character','scene','content'];
 const advancedFields=['background','environment','visualStyle','camera','lighting','dialogue','voice','sound','music','overlay','negativePrompt'];
 const shotFields=['title','source','seconds','usePreset',...basicFields,...advancedFields];
 const drafts=new Map(),modes=new Map();
 let libraryOwner=null,libraryKind='storyboard',customPresets=[],libraryEpoch=0,listSequence=0;
 const customNote='自定义预设：替换全部高级配置（含台词与字幕）；保留动作、角色、场景和时长。';
 function useOwner(owner,kind='storyboard'){
  if(libraryOwner!==owner||libraryKind!==kind){libraryOwner=owner;libraryKind=kind;customPresets=[];libraryEpoch++;listSequence++;}
 }
 function allPresets(){return [...(libraryKind==='candidate'?candidatePresets:presets),...customPresets];}
 function presetSnapshot(config){
  const values={};
  for(const key of advancedFields){
   const value=config[key]??'';
   if(typeof value!=='string'||value.length>(['dialogue','negativePrompt'].includes(key)?4000:1000))throw Error('高级配置内容过长或格式不正确');
   values[key]=value;
  }
  for(const [key,max] of [['steps',100],['seed',Number.MAX_SAFE_INTEGER]])if(config[key]!==undefined){
   const value=Number(config[key]);
   if(!String(config[key]).trim()||!Number.isSafeInteger(value)||value<(key==='steps'?1:0)||value>max)throw Error('请填写有效的采样步数与随机种子');
   values[key]=value;
  }
  return values;
 }
 function applyPreset(config,preset,candidate=false){
  const result={...config};
  for(const key of [...advancedFields,...(candidate?['steps','seed']:[])])if(Object.hasOwn(preset.values,key))result[key]=preset.values[key];
  return result;
 }
 function presetChoices(value){
  const options=allPresets().map(p=>({value:p.id,label:(p.custom?'自定义 · ':'')+p.name}));
  if(value&&!options.some(p=>p.value===value))options.push({value,label:'已保存的预设（当前不可用）'});
  return options;
 }
 function select(name,label,value,choices,placeholder='请选择',{hideLabel=false,togglePreset=false}={}){
  const options=choices.map(c=>typeof c==='string'?{value:c,label:c}:c);
  if(value&&!options.some(c=>c.value===value))options.push({value,label:value});
  return `<label class="field">${hideLabel?`<span class="creation-visually-hidden">${esc(label)}</span>`:esc(label)}<select ${togglePreset?'data-toggle-preset ':''}name="${esc(name)}"><option value="">${esc(placeholder)}</option>${options.map(c=>`<option value="${esc(c.value)}" ${c.value===value?'selected':''}>${esc(c.label)}</option>`).join('')}</select></label>`;
 }
 function input(name,label,value,{type='text',min,max,required=false,full=false}={}){
  return `<label class="field ${full?'full':''}">${esc(label)}<input name="${esc(name)}" type="${type}" value="${esc(value)}" ${min!==undefined?`min="${min}"`:''} ${max!==undefined?`max="${max}"`:''} ${required?'required':''} ${type==='text'?'maxlength="1000"':''}></label>`;
 }
 function area(name,label,value,placeholder=''){
  return `<label class="field full">${esc(label)}<textarea name="${esc(name)}" maxlength="4000" placeholder="${esc(placeholder)}">${esc(value)}</textarea></label>`;
 }
 function modeHeader(key,compact=false){
  const advanced=modes.get(key)==='advanced',hint='基本模式使用完整预设；高级模式可细调台词、环境和背景。切换保留填写内容。';
  return `<div class="creation-mode-bar ${compact?'creation-mode-compact':''}"><div class="creation-mode-switch" role="group" aria-label="编辑模式"><button type="button" data-creation-mode="basic" aria-pressed="${!advanced}">基本模式</button><button type="button" data-creation-mode="advanced" aria-pressed="${advanced}">高级模式</button></div>${compact?`<span class="creation-mode-help"><button type="button" class="creation-mode-info" data-mode-help aria-label="编辑模式说明" aria-describedby="creation-mode-help">i</button><span class="creation-mode-tooltip" id="creation-mode-help" role="tooltip">${hint}</span></span>`:`<p>${hint}</p>`}</div>`;
 }
 function references(options){
  return (options.references||[]).map(c=>({value:c.value,label:c.label}));
 }
 function basic(config,suffix,options){
  const name=key=>key+suffix;
  const helpId='preset-help'+(suffix||'-candidate');
  const usePreset=config.usePreset??(config.preset&&config.preset!=='original'?'yes':'no');
  return `<div class="creation-preset-section">${select(name('usePreset'),'是否使用预设',usePreset,[{value:'no',label:'不使用'},{value:'yes',label:'使用'}],'请选择',{togglePreset:true})}<div class="creation-preset creation-preset-compact" data-preset-controls ${usePreset==='yes'?'':'hidden'}>${select(name('preset'),'预设选择',config.preset||'original',presetChoices(config.preset))}<button type="button" class="btn" data-apply-preset="${suffix}">应用预设</button><span class="creation-mode-help"><button type="button" class="creation-mode-info" data-mode-help data-refresh-presets aria-label="创作预设说明，点击刷新预设" aria-describedby="${helpId}">i</button><span class="creation-mode-tooltip" id="${helpId}" role="tooltip"><span>内置预设调整风格；自定义预设替换全部高级配置（含台词）。分镜与抽卡使用独立预设库。</span><span data-preset-note>${esc(allPresets().find(p=>p.id===config.preset)?.note||presets[0].note)}</span><span data-library-state>正在读取个人预设…</span><span>点击“i”可重新读取预设。</span></span></span></div></div><div class="fields">${select(name('character'),'角色参考图',config.character||'',references(options),'不指定 / 沿用镜头')}${select(name('scene'),'基本场景',config.scene||'沿用原画面',scenes)}${area(name('content'),'画面与动作提示词',config.content,'描述主体做什么，以及画面如何呈现；原有完整提示词可直接保留。')}</div>`;
 }
 function advanced(config,suffix,options){
  const name=key=>key+suffix;
  return `<section class="creation-advanced" data-advanced ${modes.get(options.key)==='advanced'?'':'hidden'}><h4>画面与背景</h4><div class="fields">${select(name('background'),'背景参考图',config.background||'',references(options),'不指定 / 使用基本场景')}${input(name('environment'),'环境与氛围',config.environment||'')}${input(name('visualStyle'),'画面风格',config.visualStyle||'')}${input(name('camera'),'景别与运镜',config.camera||'')}${input(name('lighting'),'光线与色调',config.lighting||'')}</div><h4>台词与声音</h4><div class="fields">${area(name('dialogue'),'台词 / 旁白',config.dialogue,'可填写角色名、语气及台词；无台词时留空。')}${input(name('voice'),'配音与语气',config.voice||'')}${input(name('sound'),'环境音与音效',config.sound||'')}${input(name('music'),'背景音乐',config.music||'')}${input(name('overlay'),'字幕 / 花字',config.overlay||'')}${area(name('negativePrompt'),'避免出现的内容',config.negativePrompt)}</div></section>`;
 }
 function readShots(data,shots){
  return shots.map((shot,i)=>{
   const result={...shot};
   for(const key of shotFields){const name=key+'-'+i;if(data.has(name))result[key]=key==='seconds'?Number(data.get(name)):data.get(name);}
   return result;
  });
 }
 function readCandidate(data,base={}){
  const result={...base};
  for(const key of ['shot','usePreset',...basicFields,...advancedFields,'count','steps','seed','seconds'])if(data.has(key))result[key]=data.get(key);
  return result;
 }
 const collapsedShots=new Map(),deletedShots=new Map();
 const toolIcon=type=>`<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${{copy:'<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V4H4v12h4"/>',delete:'<path d="M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7"/>',fold:'<path d="m8 5 7 7-7 7"/>',add:'<path d="M12 5v14M5 12h14"/>'}[type]}</svg>`;
 function initialShots(shots){return shots.map((shot,i)=>({...shot,studioShotId:shot.studioShotId||String(i)}));}
 function storyboardItems(key,shots){return initialShots(drafts.get(key)||shots);}
 function editShots(shots,action,index){
  const items=initialShots(shots);
  const newId=()=> 'shot-'+Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
  if(action==='add')items.push({studioShotId:newId(),title:'新镜头',source:'AI 生成',seconds:5,preset:'original',scene:'沿用原画面',content:''});
  else{
   if(!Number.isInteger(index)||index<0||index>=items.length)throw Error('镜头不存在');
   if(action==='copy'){const copy=structuredClone(items[index]);copy.studioShotId=newId();copy.title=(copy.title||'未命名镜头').slice(0,996)+'（副本）';items.splice(index+1,0,copy);}
   else if(action==='delete'){if(items.length<=1)throw Error('至少保留一个镜头');items.splice(index,1);}
   else throw Error('未知镜头操作');
  }
  return items;
 }
 function readStoryboard(form,shots){return readShots(new FormData(form),storyboardItems(form.dataset.creationKey,shots));}
 function remapCandidateShot(config,previous,next){
  if(!config)return config;
  const old=initialShots(previous),current=initialShots(next),index=Number(config.shot);
  const id=/^\d+$/.test(String(config.shot))?old[index]?.studioShotId:null;
  const found=id===null?-1:current.findIndex(s=>s.studioShotId===id);
  return {...config,shot:found<0?'':String(found)};
 }
 function remapCandidateDraft(key,previous,next){if(drafts.has(key))drafts.set(key,remapCandidateShot(drafts.get(key),previous,next));}
 function shotCards(project,items,options){
  const collapsed=collapsedShots.get(options.key)||new Set();
  return items.map((s,i)=>{
   const closed=collapsed.has(s.studioShotId),number=String(i+1).padStart(2,'0');
   return `<article class="shot storyboard-shot" data-shot-index="${i}"><div class="shot-head"><button type="button" class="shot-toggle" data-toggle-shot="${i}" aria-expanded="${!closed}" aria-controls="storyboard-shot-body-${i}">${toolIcon('fold')}<strong>镜头 ${number}</strong><span class="shot-summary-title" data-shot-summary-title>${esc(s.title||'未命名镜头')}</span><span class="badge" data-shot-summary-seconds>${esc(s.seconds)} 秒</span></button><div class="shot-tools"><button class="shot-tool" type="button" data-copy-shot="${i}" aria-label="复制镜头 ${number}" title="复制镜头">${toolIcon('copy')}</button><button class="shot-tool" type="button" data-delete-shot="${i}" aria-label="删除镜头 ${number}" title="${items.length<=1?'至少保留一个镜头':'删除镜头'}" ${items.length<=1?'disabled':''}>${toolIcon('delete')}</button></div></div><div class="shot-body" id="storyboard-shot-body-${i}" ${closed?'hidden':''}><div class="shot-director-link"><a class="btn" href="#project/${encodeURIComponent(project.id)}/${encodeURIComponent('3D导演台')}/${i}">3D 导演台</a></div><div class="fields shot-primary-fields">${input('title-'+i,'镜头标题',s.title,{required:true})}${select('source-'+i,'素材来源',s.source,['AI 生成','真实素材'])}${input('seconds-'+i,'镜头时长（秒）',s.seconds,{type:'number',min:1,required:true})}</div>${basic(s,'-'+i,options)}${advanced(s,'-'+i,options)}</div></article>`;
  }).join('');
 }
 function editorHeading(key,options){
  return options.headingHtml?`<div class="creation-storyboard-heading"><div class="storyboard-heading-main">${options.headingHtml}${modeHeader(key,true)}</div>${options.actionsHtml||''}</div>`:modeHeader(key,true);
 }
 function storyboard(p,shots,options){
  useOwner(options.ownerId,'storyboard');
  const key=options.key,items=storyboardItems(key,shots);
  const header=editorHeading(key,options);
  return `<form id="storyboard-form" class="creation-editor" data-project-id="${esc(p.id)}" data-target-duration="${esc(p.duration)}" data-creation-key="${esc(key)}" data-editor="storyboard">${header}<div class="shots">${shotCards(p,items,options)}</div><div class="shot-add-row"><button class="shot-add-button" type="button" data-add-shot aria-label="新增分镜" title="新增分镜">${toolIcon('add')}</button></div><div class="shot-draft-tools"><small data-shot-total></small><button class="text-button" type="button" data-undo-shot ${deletedShots.has(key)?'':'hidden'}>撤销删除</button></div><p class="creation-feedback" role="status" aria-live="polite"></p><div class="inline-buttons"><button class="btn primary" type="submit">保存分镜版本</button><button class="btn" type="button" data-action="submit-story" data-id="${esc(p.id)}">提交剧本审核</button></div></form>`;
 }
 function candidateDefaults(p,shots){
  const shot=shots[0]||{};
  return {shot:'0',...Object.fromEntries([...basicFields,...advancedFields].map(k=>[k,shot[k]||''])),content:shot.content||p.theme||'',preset:'original',scene:shot.scene||'沿用原画面',count:'3',steps:'50',seed:'100084',seconds:String(Math.min(Number(shot.seconds)||10,10)),...p.candidateConfig};
 }
 function candidates(p,shots,options){
  useOwner(options.ownerId,'candidate');
  const key=options.key,config=drafts.get(key)||candidateDefaults(p,shots);
  return `<form id="candidate-form" novalidate class="creation-editor" data-creation-key="${esc(key)}" data-editor="candidate">${editorHeading(key,options)}<div class="fields creation-selection-row">${select('shot','目标镜头',String(config.shot),shots.map((s,i)=>({value:String(i),label:`镜头 ${String(i+1).padStart(2,'0')} · ${s.title}`})))}<div class="creation-preset-action"><button type="button" class="btn" data-load-shot>载入镜头配置</button><small>载入会替换本表单的画面、角色及声音设置。</small></div></div>${basic(config,'',options)}<div class="fields">${input('count','候选数量',config.count,{type:'number',min:1,max:8,required:true})}${input('seconds','单个片段时长（秒）',config.seconds,{type:'number',min:1,max:10,required:true})}</div>${advanced(config,'',options)}<section class="creation-advanced" data-advanced ${modes.get(key)==='advanced'?'':'hidden'}><h4>采样参数</h4><div class="fields">${input('steps','采样步数',config.steps,{type:'number',min:1,max:100,required:true})}${input('seed','随机种子',config.seed,{type:'number',min:0,max:9007199254740991,required:true})}</div></section><div class="creation-prompt"><h4>本次提示词预览</h4><pre data-prompt-preview></pre><p class="help">基本模式下已填写的高级设置仍然生效。单次片段最长 10 秒；完整镜头可在剪辑时组织。</p></div><p class="creation-feedback" role="status" aria-live="polite"></p><div class="inline-buttons"><button class="btn" type="button" data-save-candidate>保存抽卡配置</button><button class="btn primary" type="submit">保存到后端任务草稿</button></div><p class="help">任务草稿保存当前完整提示词与采样参数；接入 ComfyUI 工作流后才会实际生成。</p></form>`;
 }
 function prompt(config){
  const labels={character:'角色参考图',scene:'基本场景',content:'画面与动作',background:'背景参考图',environment:'环境与氛围',visualStyle:'画面风格',camera:'景别与运镜',lighting:'光线与色调',dialogue:'台词 / 旁白',voice:'配音与语气',sound:'环境音与音效',music:'背景音乐',overlay:'字幕 / 花字',negativePrompt:'避免出现'};
  const lines=Object.entries(labels).filter(([k])=>String(config[k]||'').trim()).map(([k,label])=>label+'：'+config[k]);
  if(config.shot!==undefined&&config.shot!=='')lines.unshift('镜头编号：'+String(Number(config.shot)+1).padStart(2,'0'));
  return lines.join('\n');
 }
 function taskRequest(config,p){
  if(!String(config.content||'').trim())throw Error('请填写画面与动作提示词');
  const text=prompt(config);if(text.length>4000)throw Error('合成提示词超过 4000 字，请精简后重试');
  const count=Number(config.count),steps=Number(config.steps),seed=Number(config.seed),seconds=Number(config.seconds);
  if(!/^\d+$/.test(String(config.shot))||!Number.isSafeInteger(Number(config.shot))||(Number(p.shots)>0&&Number(config.shot)>=Number(p.shots)))throw Error('请选择有效的目标镜头');
  for(const [label,value,min,max] of [['候选数量',count,1,8],['采样步数',steps,1,100],['随机种子',seed,0,Number.MAX_SAFE_INTEGER],['片段时长',seconds,1,10]])if(!Number.isSafeInteger(value)||value<min||value>max)throw Error(label+'超出支持范围');
  if(!String(config.seed??'').trim())throw Error('请填写随机种子；0 也是有效种子');
  return {engineering_id:p.engineering_id,project_id:p.id,kind:'candidate',workflow_id:'ref2va-v1',candidate_count:count,parameters:{prompt:text,steps,seed,duration_seconds:seconds,shot_index:Number(config.shot)}};
 }
 function clear(form){drafts.delete(form.dataset.creationKey);deletedShots.delete(form.dataset.creationKey);}
 function invalidatePresets(){customPresets=[];libraryEpoch++;listSequence++;}
 function reset(){drafts.clear();modes.clear();collapsedShots.clear();deletedShots.clear();customPresets=[];libraryOwner=null;libraryEpoch++;listSequence++;}
 function mount(form,{shots,onSaveCandidate,api,ownerId,getOwner,options,canEditShots=()=>false}={}){
  if(!form)return;
  const kind=form.dataset.editor==='candidate'?'candidate':'storyboard';
  useOwner(ownerId,kind);
  const epoch=libraryEpoch,key=form.dataset.creationKey,isStory=form.dataset.editor==='storyboard';
  let loading=false,storyShots=isStory?storyboardItems(key,shots||[]):[];
  if(!collapsedShots.has(key))collapsedShots.set(key,new Set());
  const current=()=>epoch===libraryEpoch&&libraryOwner===ownerId&&libraryKind===kind&&(!getOwner||getOwner()===ownerId);
  const alive=()=>current()&&form.isConnected;
  const read=()=>isStory?readShots(new FormData(form),storyShots):readCandidate(new FormData(form));
  const feedback=message=>{form.querySelector('.creation-feedback').textContent=message;};
  function capture(){
   const value=read();drafts.set(key,value);
   if(isStory){storyShots=value;updateSummaries(value);}
   const preview=form.querySelector('[data-prompt-preview]');if(preview)preview.textContent=prompt(value)||'请填写画面与动作提示词。';
  }
  function updateSummaries(items){
   form.querySelectorAll('[data-shot-index]').forEach(article=>{
    const shot=items[Number(article.dataset.shotIndex)];if(!shot)return;
    article.querySelector('[data-shot-summary-title]').textContent=shot.title||'未命名镜头';
    article.querySelector('[data-shot-summary-seconds]').textContent=(Number.isFinite(Number(shot.seconds))?shot.seconds:'—')+' 秒';
   });
   const total=form.querySelector('[data-shot-total]');
   if(total){const seconds=items.reduce((sum,s)=>sum+(Number(s.seconds)||0),0);total.textContent=`${items.length} 个镜头 · 总时长 ${seconds} 秒 / 目标 ${form.dataset.targetDuration} 秒`;total.classList.toggle('duration-mismatch',seconds!==Number(form.dataset.targetDuration));}
  }
  function paintShots(){
   const libraryText=form.querySelector('[data-library-state]')?.textContent;
   form.querySelector('.shots').innerHTML=shotCards({id:form.dataset.projectId},storyShots,{...options,key});
   if(libraryText)form.querySelectorAll('[data-library-state]').forEach(el=>el.textContent=libraryText);
   form.querySelector('[data-undo-shot]').hidden=!deletedShots.has(key);
   updateSummaries(storyShots);
  }
  function toggleShot(index,open){
   const article=form.querySelector(`[data-shot-index="${index}"]`),shot=storyShots[index];if(!article||!shot)return;
   const collapsed=collapsedShots.get(key),expanded=open??collapsed.has(shot.studioShotId);
   if(expanded)collapsed.delete(shot.studioShotId);else collapsed.add(shot.studioShotId);
   article.querySelector('.shot-body').hidden=!expanded;
   article.querySelector('[data-toggle-shot]').setAttribute('aria-expanded',String(expanded));
  }
  form.addEventListener('invalid',event=>{const article=event.target.closest('[data-shot-index]');if(article)toggleShot(Number(article.dataset.shotIndex),true);},true);
  function syncChoices(){
   if(!alive())return;
   form.querySelectorAll('[name="preset"],[name^="preset-"]').forEach(field=>{
    const value=field.value;
    field.innerHTML='<option value="">请选择</option>'+presetChoices(value).map(p=>`<option value="${esc(p.value)}">${esc(p.label)}</option>`).join('');field.value=value;
    const note=field.closest('.creation-preset').querySelector('[data-preset-note]');
    note.textContent=allPresets().find(p=>p.id===value)?.note||'预设当前不可用，请点击“i”刷新后选择。';
   });
  }
  async function loadPresets(){
   if(!api||!alive()||loading)return;
   const sequence=++listSequence;loading=true;
   form.querySelectorAll('[data-library-state]').forEach(el=>el.textContent='正在读取个人预设…');
   try{
    const result=await api('/creation-presets?kind='+kind);if(!current()||sequence!==listSequence)return;
    customPresets=result.items.map(p=>({...p,custom:true,note:customNote}));syncChoices();
    if(alive())form.querySelectorAll('[data-library-state]').forEach(el=>el.textContent=`${kind==='candidate'?'抽卡':'分镜'}预设 ${customPresets.length} 个 · 独立预设库`);
   }catch(error){if(alive())form.querySelectorAll('[data-library-state]').forEach(el=>el.textContent='读取个人预设失败：'+error.message+'；请点击“i”刷新重试。');}
   finally{loading=false;}
  }
  function putField(key,suffix,value){
   const field=form.elements.namedItem(key+suffix);if(!field)return;
   if(field.tagName==='SELECT'&&value&&!Array.from(field.options).some(o=>o.value===value))field.add(new Option(value,value));
   field.value=value;
  }
  form.addEventListener('input',capture);form.addEventListener('change',event=>{
   if(event.target.hasAttribute('data-toggle-preset'))event.target.closest('.creation-preset-section').querySelector('[data-preset-controls]').hidden=event.target.value!=='yes';
   if(event.target.name?.startsWith('preset')){
    const box=event.target.closest('.creation-preset');box.querySelector('[data-preset-note]').textContent=allPresets().find(p=>p.id===event.target.value)?.note||'';
   }
   capture();
  });
  form.addEventListener('click',event=>{
   const button=event.target.closest('button');if(!button||button.disabled)return;
   if(isStory&&button.hasAttribute('data-toggle-shot')){capture();toggleShot(Number(button.dataset.toggleShot));return;}
   if(isStory&&(button.hasAttribute('data-add-shot')||button.hasAttribute('data-copy-shot')||button.hasAttribute('data-delete-shot')||button.hasAttribute('data-undo-shot'))){
    if(!canEditShots())return;
    capture();
    try{
     let focusIndex=null;
     if(button.hasAttribute('data-undo-shot')){
      const removed=deletedShots.get(key);if(!removed)return;
      storyShots.splice(Math.min(removed.index,storyShots.length),0,removed.shot);deletedShots.delete(key);
      if(removed.collapsed)collapsedShots.get(key).add(removed.shot.studioShotId);
     }else{
      const action=button.hasAttribute('data-add-shot')?'add':button.hasAttribute('data-copy-shot')?'copy':'delete';
      const index=Number(button.dataset.copyShot??button.dataset.deleteShot);
      if(action==='delete'&&storyShots.length>1){const shot=storyShots[index];deletedShots.set(key,{shot:structuredClone(shot),index,collapsed:collapsedShots.get(key).has(shot.studioShotId)});collapsedShots.get(key).delete(shot.studioShotId);}
      storyShots=editShots(storyShots,action,index);
      if(action==='add')focusIndex=storyShots.length-1;
      if(action==='copy')focusIndex=index+1;
     }
     drafts.set(key,storyShots);paintShots();
     if(focusIndex!==null)form.elements.namedItem('title-'+focusIndex)?.focus();
     feedback('分镜草稿已更新，点击“保存分镜版本”后生效。');
    }catch(error){feedback(error.message);}
    return;
   }
   if(button.dataset.creationMode){
    const value=button.dataset.creationMode;modes.set(key,value);
    form.querySelectorAll('[data-creation-mode]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.creationMode===value)));
    form.querySelectorAll('[data-advanced]').forEach(section=>section.hidden=value!=='advanced');
    if(!isStory)feedback(value==='advanced'?'已展开高级设置。':'已切换基本模式，高级设置已保留并继续生效。');
   }
   if(button.hasAttribute('data-apply-preset')){
    const suffix=button.dataset.applyPreset,preset=allPresets().find(p=>p.id===form.elements.namedItem('preset'+suffix).value);
    if(!preset){feedback('预设尚未读取或当前不可用，请点击“i”刷新后重试。');return;}
    const config=isStory?read()[Number(suffix.slice(1))]:read(),applied=applyPreset(config,preset,!isStory);
    for(const key of [...advancedFields,...(!isStory?['steps','seed']:[])])if(Object.hasOwn(preset.values,key))putField(key,suffix,applied[key]);
    capture();feedback(preset.id==='original'?'已保留当前设置。':preset.custom?'已应用自定义预设，全部高级配置（含台词与字幕）已替换；动作与时长保持原有内容。':'已应用内置预设，台词与动作保持原有内容。');
   }
   if(button.hasAttribute('data-load-shot')){
    const shot=shots[Number(form.elements.namedItem('shot').value)];if(!shot)return;
    for(const k of [...basicFields.filter(k=>k!=='preset'),...advancedFields]){
     const field=form.elements.namedItem(k),value=shot[k]||({preset:'original',scene:'沿用原画面'}[k]||'');
     if(field.tagName==='SELECT'&&value&&!Array.from(field.options).some(o=>o.value===value))field.add(new Option(value,value));
     field.value=value;
    }
    form.elements.namedItem('seconds').value=Math.min(Number(shot.seconds)||10,10);
    putField('preset','','original');form.querySelector('[data-preset-note]').textContent=candidatePresets[0].note;
    capture();feedback('已载入镜头内容；抽卡预设保持独立，候选数量与采样参数保持原设置。');
   }
   if(button.hasAttribute('data-refresh-presets'))loadPresets();
   if(button.hasAttribute('data-save-candidate'))onSaveCandidate?.(read());
  });
  const preview=form.querySelector('[data-prompt-preview]');if(preview)preview.textContent=prompt(read());
  if(isStory)updateSummaries(storyShots);
  loadPresets();
 }
 return {initialShots,storyboardItems,editShots,readStoryboard,remapCandidateShot,remapCandidateDraft,presets,candidatePresets,scenes,shotFields,invalidatePresets,presetSnapshot,applyPreset,readShots,readCandidate,storyboard,candidates,candidateDefaults,prompt,taskRequest,clear,reset,mount};
});
