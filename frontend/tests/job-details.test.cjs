const test=require('node:test');
const assert=require('node:assert/strict');
const details=require('../dist/job-details.js');

test('task details retain zero seeds, full prompts and unknown execution parameters without inventing defaults',()=>{
 const job={id:'job-1',project_id:'p-1',workflow_id:'ref2va-v1',candidate_count:3,kind:'candidate',status:'awaiting_configuration',parameters:{steps:50,seed:0,shot_index:0,duration_seconds:5,prompt:'动作\n台词：你好。',future_setting:{revision:2}}};
 const html=details.render(job);
 assert.match(html,/采样步数<\/dt><dd>50/);
 assert.match(html,/随机种子<\/dt><dd>0/);
 assert.match(html,/目标镜头（从 1 开始）<\/dt><dd>1/);
 assert.match(html,/宽度（像素）<\/dt><dd>未记录/);
 assert.match(html,/动作\n台词：你好。/);
 assert.match(html,/future_setting/);
 assert.deepEqual(details.snapshot(job).task,job);
 details.snapshot(job).task.parameters.seed=123;
 assert.equal(job.parameters.seed,0);
 assert.doesNotMatch(html,/864|res_multistep/);
});

test('historical and rework tasks expose missing fields and lineage, escaping all stored content',()=>{
 const html=details.render({id:'<job>',kind:'candidate',parent_job_id:'parent-1',source_candidate_id:'clip-1',message:'<script>alert(1)</script>',parameters:{prompt:'<img src=x onerror=alert(1)>',steps:12}});
 assert.match(html,/parent-1/);assert.match(html,/clip-1/);
 assert.match(html,/随机种子<\/dt><dd>未记录/);
 assert.match(html,/&lt;script&gt;/);assert.match(html,/&lt;img/);
 assert.doesNotMatch(html,/<script>|<img/);
});
