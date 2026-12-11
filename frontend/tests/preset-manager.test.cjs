const {test}=require('node:test');
const assert=require('node:assert/strict');
const manager=require('../dist/preset-manager.js');
const editor=require('../dist/creation-modes.js');
function form(values){const f=new FormData();for(const [k,v] of Object.entries(values))f.set(k,v);return f;}

test('management payload preserves all advanced values and optionally removes sampling',()=>{
 const values={name:'  夜景对白  ',environment:'夜景',dialogue:'台词',background:'private/bg.png',overlay:'字幕',sampling:'on',steps:'36',seed:'0'};
 const result=manager.formPayload(form(values),{revision:7},editor.presetSnapshot);
 assert.equal(result.name,'夜景对白');assert.equal(result.revision,7);assert.equal(result.values.seed,0);assert.equal(result.values.steps,36);
 assert.equal(result.values.dialogue,'台词');assert.equal(result.values.background,'private/bg.png');
 delete values.sampling;
 const withoutSampling=manager.formPayload(form(values),{revision:7},editor.presetSnapshot);
 assert.ok(!Object.hasOwn(withoutSampling.values,'seed'));assert.ok(!Object.hasOwn(withoutSampling.values,'steps'));
});

test('invalid management inputs are rejected before mutation',()=>{
 assert.throws(()=>manager.formPayload(form({name:'   '}),{revision:1},editor.presetSnapshot));
 assert.throws(()=>manager.formPayload(form({name:'夜景',sampling:'on',steps:'36',seed:''}),{revision:1},editor.presetSnapshot));
});

test('return links are fixed to the originating storyboard and manager markup safely escapes saved names',()=>{
 assert.equal(manager.returnHref('VP-origin'),'#project/VP-origin/'+encodeURIComponent('剧本分镜'));
 const preset={id:'custom-1',name:'<img src=x onerror=alert(1)>',values:{dialogue:'</textarea><script>alert(1)</script>'},revision:1};
 for(const html of [manager.listHTML([preset],preset.id),manager.editorForm(preset,true)])assert.doesNotMatch(html,/<script>|<img/);
 assert.match(manager.editorForm(preset,true),/保存并返回剧本分镜/);
 assert.match(manager.page({id:'VP-origin'}),/返回剧本分镜/);
 assert.match(manager.page({id:'VP-origin'},'candidate'),/返回抽卡生成/);
 assert.equal(manager.returnHref('VP-origin','candidate'),'#project/VP-origin/'+encodeURIComponent('抽卡生成'));
});

test('switching between preset forms can restore independent unsaved names and values',()=>{
 const draft=manager.readDraft(form({name:'未保存名称',environment:'未保存环境',dialogue:'未保存台词',steps:'50',seed:'0'}));
 const rendered=manager.editorForm({id:'1',name:'服务器名称',values:{environment:'服务器环境'},revision:3},true,draft);
 assert.match(rendered,/未保存名称/);assert.match(rendered,/未保存环境/);assert.match(rendered,/未保存台词/);
 assert.match(rendered,/版本 3/);
});

test('new preset form supports both separate libraries without update-only controls',()=>{
 for(const kind of ['storyboard','candidate']){
  const preset=manager.newPreset(kind),html=manager.editorForm(preset,true);
  assert.match(manager.page({id:'p'},kind),/data-new-preset/);
  assert.match(html,/未保存/);assert.match(html,/保存预设/);assert.match(html,/data-cancel-new-preset/);
  assert.doesNotMatch(html,/data-delete-preset|版本 undefined/);
  const body=manager.formPayload(form({name:'  新预设 ',environment:'夜景',dialogue:'你好',sampling:'on',steps:'32',seed:'0'}),preset,editor.presetSnapshot);
  assert.equal(body.name,'新预设');assert.equal(body.kind,kind);assert.equal(body.values.dialogue,'你好');
  assert.equal(body.values.steps,32);assert.equal(body.values.seed,0);
  assert.equal(Object.hasOwn(body,'revision'),false);
 }
});

test('new preset drafts remain independent and use category-specific return buttons',()=>{
 const a=manager.newPreset('candidate'),b=manager.newPreset('storyboard');
 a.values.environment='只属于抽卡';assert.equal(b.values.environment,undefined);
 const draft=manager.readDraft(form({name:'新增草稿',environment:'保留环境'}));
 const html=manager.editorForm(a,true,draft);
 assert.match(html,/新增草稿/);assert.match(html,/保留环境/);assert.match(html,/保存并返回抽卡生成/);
 assert.match(manager.editorForm(b,true),/保存并返回剧本分镜/);
 assert.throws(()=>manager.formPayload(form({name:' '}),a,editor.presetSnapshot),/预设名称/);
});
