(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory();else root.CandidateReview=factory();
})(typeof window==='undefined'?this:window,()=>{
 'use strict';
 const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 let generation=0;
 function destroy(){generation++;}
 function page(p){return `<section id="candidate-review"><div class="creation-storyboard-heading"><h3>候选片段审核</h3><button type="button" class="btn" data-refresh-results>刷新抽卡结果</button></div><div class="notice">这里只审核已完成的抽卡结果。通过后锁定片段；不通过时选择原因并确认返工，由后端自动创建新的抽卡任务。</div><p class="candidate-review-status" role="status" aria-live="polite"></p><div data-result-cards>正在读取抽卡结果…</div><div data-result-review></div><a class="text-button" href="#project/${encodeURIComponent(p.id)}/${encodeURIComponent('抽卡生成')}">前往抽卡生成</a></section>`;}
 function correctedPrompt(base,ids,reasons,custom=''){
  const instructions=reasons.filter(r=>ids.includes(r.id)).map(r=>r.prompt);
  if(custom.trim())instructions.push(custom.trim());
  const additions=instructions.filter(p=>!base.includes(p));
  return base.trimEnd()+(additions.length?'\n\n【返工修正】\n'+additions.join('\n'):'');
 }
 function formPayload(data,candidate){
  const decision=data.get('decision'),start=Number(data.get('start')),end=Number(data.get('end'));
  if(!Number.isFinite(start)||!Number.isFinite(end)||!String(data.get('start')).trim()||!String(data.get('end')).trim()||start<0||start>=end||end>candidate.duration_seconds)throw Error('请填写当前片段内的有效时间范围');
  const reason_ids=decision==='rework'?data.getAll('reason_ids'):[],custom_instruction=decision==='rework'?String(data.get('custom_instruction')||'').trim():'';
  if(decision==='rework'&&!reason_ids.length&&!custom_instruction)throw Error('请至少选择一条返工原因或填写自定义修正');
  return {revision:candidate.revision,decision,reason_ids,custom_instruction,comment:String(data.get('comment')||'').trim(),start,end};
 }
 function cards(items,selected){
  const states={pending:'待审核',approved:'已通过并锁定',rework_requested:'已确认返工'};
  return `<div class="candidate-result-grid">${items.map(c=>`<article class="candidate-result-card ${c.id===selected?'active':''}"><h4>镜头 ${String(c.shot_index+1).padStart(2,'0')}</h4><span class="badge">${states[c.state]||esc(c.state)}</span>${c.source==='mock'?'<span class="badge orange">Mock 测试结果</span>':''}<p>${c.duration_seconds} 秒 · Seed ${esc(c.parameters.seed)}<br>任务 ${esc(c.job_id.slice(0,8))}</p><button class="btn" type="button" data-review-result="${esc(c.id)}">${c.id===selected?'当前片段':'查看并审核'}</button></article>`).join('')}</div>`;
 }
 function reviewForm(c,reasons){
  const media=c.video_url?`<video controls preload="metadata" src="${esc(c.video_url)}" aria-label="当前抽卡片段"></video>`:'<div class="candidate-video-empty">Mock 测试结果未附视频文件；正式结果在此播放。</div>';
  if(c.review)return `${media}<div class="notice">${c.state==='approved'?'此片段已通过审核并锁定。':'此片段已确认返工。'}</div>${c.review.rework_job?`<div class="candidate-rework-result"><h4>返工抽卡任务</h4><p>${esc(c.review.rework_job.message)}</p><small>任务 ${esc(c.review.rework_job.id)}</small><h4>已保存的返工提示词</h4><pre>${esc(c.review.rework_prompt)}</pre></div>`:''}<p class="help">审核意见：${esc(c.review.detail.comment||'未填写额外意见')}</p>`;
  return `${media}<form id="candidate-review-form" novalidate><div class="fields"><label class="field">审核结论<select name="decision"><option value="approve">审核通过，锁定片段</option><option value="rework">审核不通过，返工抽卡</option></select></label><label class="field">起始秒数<input name="start" type="number" min="0" max="${c.duration_seconds}" step="0.1" value="0"></label><label class="field">结束秒数<input name="end" type="number" min="0" max="${c.duration_seconds}" step="0.1" value="${c.duration_seconds}"></label><label class="field full">审核意见<textarea name="comment" maxlength="1000" placeholder="记录片段检查结果"></textarea></label></div><section data-rework-fields hidden><h4>选择返工原因（可多选）</h4><div class="candidate-reason-options">${reasons.map(r=>`<label><input type="checkbox" name="reason_ids" value="${esc(r.id)}"><span><strong>${esc(r.label)}</strong><small>${esc(r.prompt)}</small></span></label>`).join('')}</div><label class="field">补充修正提示词<textarea name="custom_instruction" maxlength="1000" placeholder="可填写其他需要追加到原抽卡提示词的要求"></textarea></label><h4>返工提示词预览</h4><pre data-rework-preview></pre><p class="help">保留原抽卡提示词，追加选中的修正；返工使用新种子，创建新任务，不覆盖原结果。ComfyUI 未接通时任务等待接入。</p></section><button class="btn primary" type="submit">保存通过结论并锁定</button></form>`;
 }
 function mount({api,projectId,canReview,isCurrent}){
  const root=document.querySelector('#candidate-review'),token=generation;if(!root)return;
  let items=[],reasons=[],selected=null,busy=false;
  const alive=()=>token===generation&&root.isConnected&&isCurrent();
  const message=(text,error=false)=>{if(!alive())return;const target=root.querySelector('.candidate-review-status');target.textContent=text;target.classList.toggle('is-error',error);};
  const current=()=>items.find(c=>c.id===selected);
  function lock(){if(!alive())return;root.querySelectorAll('button,input,select,textarea').forEach(e=>e.disabled=busy||(e.closest('form')&&!canReview()));}
  function render(){
   if(!alive())return;
   root.querySelector('[data-result-cards]').innerHTML=items.length?cards(items,selected):'<div class="empty">暂无可审核的抽卡结果。请先在“抽卡生成”提交任务，完成后刷新。</div>';
   const c=current();root.querySelector('[data-result-review]').innerHTML=c?reviewForm(c,reasons):'';lock();
  }
  function preview(){
   const form=root.querySelector('form'),c=current();if(!form||!c)return;
   const data=new FormData(form),rework=data.get('decision')==='rework';
   form.querySelector('[data-rework-fields]').hidden=!rework;
   form.querySelector('[type="submit"]').textContent=rework?'确认返工':'保存通过结论并锁定';
   form.querySelector('[data-rework-preview]').textContent=correctedPrompt(c.parameters.prompt,data.getAll('reason_ids'),reasons,String(data.get('custom_instruction')||''));
  }
  async function load(success){
   busy=true;lock();
   try{const result=await api('/projects/'+encodeURIComponent(projectId)+'/candidate-results');if(!alive())return;items=result.items;reasons=result.reasons;if(!current())selected=items[0]?.id||null;render();message(success||`共 ${items.length} 个抽卡结果。`);}
   catch(error){if(alive()){root.querySelector('[data-result-cards]').textContent='无法读取抽卡结果，请检查权限或稍后刷新。';root.querySelector('[data-result-review]').innerHTML='';}message(error.message,true);}
   finally{busy=false;lock();}
  }
  root.addEventListener('click',event=>{
   const button=event.target.closest('button');if(!button||button.disabled||busy)return;
   if(button.dataset.reviewResult){selected=button.dataset.reviewResult;render();}
   if(button.hasAttribute('data-refresh-results'))load();
  });
  root.addEventListener('change',preview);root.addEventListener('input',preview);
  root.addEventListener('submit',async event=>{
   event.preventDefault();if(busy||!canReview())return;
   const c=current();if(!c||c.state!=='pending')return;
   let body;try{body=formPayload(new FormData(event.target),c);if(body.decision==='rework'&&correctedPrompt(c.parameters.prompt,body.reason_ids,reasons,body.custom_instruction).length>4000)throw Error('追加后的提示词超过 4000 字，请精简修正内容');}
   catch(error){message(error.message,true);return;}
   busy=true;lock();message('正在保存审核结论…');
   try{
    const result=await api('/projects/'+encodeURIComponent(projectId)+'/candidate-results/'+encodeURIComponent(c.id)+'/review',{method:'POST',body:JSON.stringify(body)});
    if(!alive())return;await load(result.rework_job?'已确认返工，后端已创建带修正提示词的新抽卡任务。':'审核通过，片段已锁定。');
   }catch(error){message(error.message,true);}
   finally{busy=false;lock();}
  });
  load();
 }
 return {page,correctedPrompt,formPayload,cards,reviewForm,mount,destroy};
});
