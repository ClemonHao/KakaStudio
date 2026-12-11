const {test}=require('node:test');
const assert=require('node:assert/strict');
const review=require('../dist/candidate-review.js');
const reasons=[{id:'motion',label:'动作僵硬',prompt:'动作幅度加大，肢体语言夸张有弹性'},{id:'background',label:'背景乱动',prompt:'背景完全静止稳定，镜头平稳不晃动，仅主体角色做动作'}];
test('rework preview appends corrections to the original prompt and does not repeat an existing correction',()=>{
 const base='原始画面，不要替换';
 const result=review.correctedPrompt(base,['motion','background'],reasons,'保持角色形象');
 assert.ok(result.startsWith(base+'\n\n【返工修正】'));
 assert.ok(result.includes(reasons[0].prompt));assert.ok(result.includes(reasons[1].prompt));assert.ok(result.includes('保持角色形象'));
 assert.equal(review.correctedPrompt(result,['motion'],reasons),result);
});
test('approve never sends rework instructions; rework requires a reason and validates clip timing',()=>{
 const data=new FormData();Object.entries({decision:'approve',start:'0',end:'5',custom_instruction:'旧修正'}).forEach(([k,v])=>data.set(k,v));data.append('reason_ids','motion');
 const candidate={revision:2,duration_seconds:5};
 const approved=review.formPayload(data,candidate);assert.deepEqual(approved.reason_ids,[]);assert.equal(approved.custom_instruction,'');
 data.set('decision','rework');assert.deepEqual(review.formPayload(data,candidate).reason_ids,['motion']);
 data.delete('reason_ids');data.delete('custom_instruction');assert.throws(()=>review.formPayload(data,candidate));
 data.set('custom_instruction','新修正');data.set('end','6');assert.throws(()=>review.formPayload(data,candidate));
});
test('review page only presents completed outputs and review controls, with no generation configuration form',()=>{
 const page=review.page({id:'p'});
 assert.doesNotMatch(page,/candidate-form|generation-form|示意 · 候选/);
 const form=review.reviewForm({id:'c',parameters:{prompt:'原提示词'},duration_seconds:5},reasons);
 assert.match(form,/candidate-review-form/);assert.match(form,/动作僵硬/);assert.doesNotMatch(form,/name="steps"|name="seed"|创建演示生成任务/);
});
