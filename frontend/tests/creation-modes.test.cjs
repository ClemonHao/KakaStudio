const {test}=require('node:test');
const assert=require('node:assert/strict');
const editor=require('../dist/creation-modes.js');
const project={id:'p1',engineering_id:'e1',theme:'展示海底隧道'};
function data(values){const form=new FormData();for(const [k,v] of Object.entries(values))form.set(k,v);return form;}

test('saving storyboard preserves legacy / future metadata and unedited advanced fields',()=>{
 const shots=[{title:'开场',content:'原始完整提示词，台词：你好。',source:'AI 生成',seconds:5,dialogue:'你好',environment:'闭馆后',future:{version:2}}];
 const saved=editor.readShots(data({'title-0':'新开场','seconds-0':'8','dialogue-0':'新台词','background-0':'private/bg.png'}),shots);
 assert.deepEqual(saved,[{...shots[0],title:'新开场',seconds:8,dialogue:'新台词',background:'private/bg.png'}]);
 assert.equal(shots[0].dialogue,'你好');
});

test('basic and advanced configs produce the same complete task snapshot',()=>{
 const config={...editor.candidateDefaults(project,[{content:'举起手表',seconds:12}]),dialogue:'终于闭馆了！',environment:'夜晚，无游客',background:'private/bg.png',voice:'松一口气',sound:'打卡声',music:'轻快',overlay:'闭馆之后',negativePrompt:'不要出现游客',seed:'0',count:'5'};
 const request=editor.taskRequest(config,project);
 assert.equal(request.parameters.duration_seconds,10);
 assert.equal(request.parameters.seed,0);
 assert.equal(request.candidate_count,5);
 assert.ok(request.parameters.prompt.includes('镜头编号：01'));
 for(const value of ['举起手表','终于闭馆了！','夜晚，无游客','private/bg.png','松一口气','打卡声','轻快','闭馆之后','不要出现游客'])assert.ok(request.parameters.prompt.includes(value));
 assert.equal(request.project_id,project.id);
 assert.equal(request.engineering_id,project.engineering_id);
});

test('task validation rejects blank action, overlong combined prompt and unsupported numeric settings',()=>{
 const base=editor.candidateDefaults(project,[{content:'动作',seconds:5}]);
 for(const patch of [{content:'   '},{content:'字'.repeat(4000),dialogue:'额外台词'},{seed:'-1'},{seed:''},{seed:'9007199254740992'},{seconds:'11'},{count:'0'},{count:'2.5'},{steps:'101'},{shot:''},{shot:'-1'},{shot:'x'}])assert.throws(()=>editor.taskRequest({...base,...patch},project));
});

test('saved candidate settings override initial shot defaults without dropping custom fields',()=>{
 const p={...project,candidateConfig:{shot:'2',content:'保存的动作',dialogue:'保存的台词',count:'8',custom:'保留'}};
 const config=editor.candidateDefaults(p,[{content:'镜头默认',seconds:5}]);
 assert.equal(config.content,'保存的动作');assert.equal(config.dialogue,'保存的台词');
 assert.equal(config.shot,'2');assert.equal(config.custom,'保留');
 const saved=editor.readCandidate(data({content:'新动作',dialogue:''}),config);
 assert.equal(saved.dialogue,'');assert.equal(saved.custom,'保留');assert.equal(saved.count,'8');
});

test('each editor exposes only its own built-in presets and hides advanced controls without disabling them',()=>{
 editor.reset();const shots=[{title:'开场',content:'原画面',source:'AI 生成',seconds:5,dialogue:'保留台词'}];
 const story=editor.storyboard(project,shots,{key:'test:story'}),candidate=editor.candidates(project,shots,{key:'test:candidate'});
 for(const [html,expected] of [[story,editor.presets],[candidate,editor.candidatePresets]]){
  assert.match(html,/data-creation-mode="basic" aria-pressed="true"/);
  assert.match(html,/data-advanced hidden/);
  for(const p of expected)assert.ok(html.includes(p.name));
  for(const scene of editor.scenes)assert.ok(html.includes(scene));
  assert.ok(html.includes('保留台词'));
  assert.doesNotMatch(html,/<(?:input|select|textarea)[^>]* disabled/);
 }
 assert.ok(!story.includes('抽卡 · 喜剧表情'));assert.ok(!candidate.includes('电影感 · 场景叙事'));
});

test('render safely preserves historical references and treats user text as data',()=>{
 const config={...project,candidateConfig:{character:'旧角色.png',background:'旧背景.png',dialogue:'</textarea><script>alert(1)</script>'}};
 const html=editor.candidates(config,[],{key:'test',references:[]});
 assert.match(html,/value="旧角色.png" selected/);assert.match(html,/value="旧背景.png" selected/);
 assert.doesNotMatch(html,/<script>/);assert.match(html,/&lt;script&gt;/);
});

test('custom snapshots contain every advanced value but never capture a specific shot action or timing',()=>{
 const original={title:'镜头一',content:'只属于当前镜头的动作',character:'角色A',scene:'场景A',seconds:5,count:8,dialogue:'台词',overlay:'字幕',background:'private/bg.png',steps:'36',seed:'0'};
 const values=editor.presetSnapshot(original);
 assert.equal(values.dialogue,'台词');assert.equal(values.overlay,'字幕');assert.equal(values.background,'private/bg.png');
 assert.equal(values.environment,'');assert.equal(values.steps,36);assert.equal(values.seed,0);
 for(const k of ['title','content','character','scene','seconds','count'])assert.ok(!Object.hasOwn(values,k));
 assert.throws(()=>editor.presetSnapshot({...original,seed:''}));
 assert.throws(()=>editor.presetSnapshot({...original,environment:'x'.repeat(1001)}));
});

test('custom presets apply across editors, clear empty advanced values and preserve current basic values',()=>{
 const preset={custom:true,values:editor.presetSnapshot({dialogue:'预设台词',seed:'0',steps:'40'})};
 const config={title:'保留标题',content:'保留动作',seconds:7,count:5,shot:'2',character:'角色B',scene:'户外',dialogue:'旧台词',environment:'旧环境',seed:'12',steps:'50'};
 const story=editor.applyPreset(config,preset);
 assert.equal(story.dialogue,'预设台词');assert.equal(story.environment,'');assert.equal(story.seed,'12');assert.equal(story.steps,'50');
 const candidate=editor.applyPreset(config,preset,true);
 assert.equal(candidate.seed,0);assert.equal(candidate.steps,40);
 for(const k of ['title','content','seconds','count','shot','character','scene'])assert.equal(candidate[k],config[k]);
 assert.equal(config.environment,'旧环境');
 const fromStoryboard={values:editor.presetSnapshot({camera:'平稳推进'})};
 assert.equal(editor.applyPreset(config,fromStoryboard,true).seed,'12');
});


test('shot operations preserve advanced metadata and stable identities without mutating the source',()=>{
 const originals=[{title:'开场',seconds:8,content:'动作',dialogue:'原台词',future:{values:[1]}},{title:'结尾',seconds:7}];
 const copied=editor.editShots(originals,'copy',0);
 assert.equal(copied.length,3);assert.equal(copied[1].title,'开场（副本）');assert.equal(copied[1].dialogue,'原台词');
 assert.equal(copied[0].studioShotId,'0');assert.equal(copied[2].studioShotId,'1');assert.notEqual(copied[1].studioShotId,'0');
 copied[1].future.values.push(2);assert.deepEqual(originals[0].future.values,[1]);assert.equal(originals.length,2);
 const deleted=editor.editShots(copied,'delete',0);assert.equal(deleted[1].studioShotId,'1');
 const added=editor.editShots(deleted,'add');assert.equal(added.length,3);assert.equal(added[2].seconds,5);assert.equal(added[2].content,'');
 assert.equal(new Set(added.map(s=>s.studioShotId)).size,3);
 assert.throws(()=>editor.editShots([originals[0]],'delete',0),/至少保留/);
 assert.throws(()=>editor.editShots(originals,'copy',99),/不存在/);
});

test('candidate selection follows the original shot and clears when that shot is deleted',()=>{
 const original=[{title:'一'},{title:'二'},{title:'三'}];
 const config={shot:'2',content:'原提示词',seed:'0'};
 const copied=editor.editShots(original,'copy',0);
 assert.deepEqual(editor.remapCandidateShot(config,original,copied),{...config,shot:'3'});
 const removed=editor.editShots(original,'delete',2);
 assert.equal(editor.remapCandidateShot(config,original,removed).shot,'');
 assert.equal(config.shot,'2');assert.equal(editor.remapCandidateShot({...config,shot:''},original,copied).shot,'');
});
