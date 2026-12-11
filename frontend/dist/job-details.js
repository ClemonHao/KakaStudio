(function(root,factory){
 if(typeof module==='object'&&module.exports)module.exports=factory();else root.JobDetails=factory();
})(typeof window==='undefined'?this:window,()=>{
 'use strict';
 const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
 const present=v=>v!==undefined&&v!==null&&v!=='';
 const display=v=>present(v)?(typeof v==='object'?JSON.stringify(v,null,2):String(v)):'未记录';
 const statuses={awaiting_configuration:'等待接入',cancelled:'已取消',queued:'排队中',running:'执行中',completed:'已完成',failed:'失败'};
 const parameterLabels={steps:'采样步数',seed:'随机种子',duration_seconds:'片段时长（秒）',shot_index:'目标镜头（从 1 开始）',width:'宽度（像素）',height:'高度（像素）',fps:'帧率',cfg:'CFG',sampler:'采样器',scheduler:'调度器',negative_prompt:'负向提示词',model:'模型',checkpoint:'Checkpoint',vae:'VAE',loras:'LoRA',reference_assets:'参考素材',workflow_version:'工作流版本',workflow_hash:'工作流哈希'};
 function snapshot(job){return {format:'kaka-studio-generation-task',version:1,task:JSON.parse(JSON.stringify(job))};}
 function fields(entries){return `<dl class="job-detail-fields">${entries.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${esc(display(value))}</dd></div>`).join('')}</dl>`;}
 function render(job){
  const p=job.parameters||{},keys=[...Object.keys(parameterLabels),...Object.keys(p).filter(k=>k!=='prompt'&&!Object.hasOwn(parameterLabels,k))];
  const values=keys.map(k=>[parameterLabels[k]||k,k==='shot_index'&&present(p[k])?Number(p[k])+1:p[k]]);
  return `<div class="modal-body job-detail"><div class="notice">${esc(job.message||'以下为服务器保存的任务参数。')}</div><p class="help">参数取自此任务的提交快照，不读取项目当前配置。未记录的参数不会用默认值补齐。</p><h3>任务信息</h3>${fields([
   ['任务编号',job.id],['工程编号',job.engineering_id],['项目编号',job.project_id],['任务类型',job.kind==='full'?'完整视频':job.parent_job_id?'返工抽卡':'抽卡生成'],['状态',statuses[job.status]||job.status],['提交者编号',job.owner_id],['工作流标识',job.workflow_id],['候选数量',job.candidate_count],['创建时间',job.created_at],['更新时间',job.updated_at],...(job.parent_job_id?[['原任务编号',job.parent_job_id]]:[]),...(job.source_candidate_id?[['返工来源片段',job.source_candidate_id]]:[])
  ])}<h3>生成参数</h3>${fields(values)}<h3>完整生成提示词</h3><pre class="job-detail-prompt">${esc(display(p.prompt))}</pre><div class="notice">复现还需要相同的 API 工作流及节点映射、模型和 LoRA 文件版本、参考图片等原始素材，以及兼容的 ComfyUI 和自定义节点版本。当前未接入执行环境，仅凭任务草稿无法保证复现视频；多候选的实际种子还需由执行端逐条记录。</div><details><summary>查看原始任务 JSON</summary><pre class="job-detail-json">${esc(JSON.stringify(snapshot(job),null,2))}</pre></details><div class="inline-buttons"><button type="button" class="btn" data-export-job>导出任务参数 JSON</button></div></div>`;
 }
 return {render,snapshot};
});
