(function(){
'use strict';
const protocol='kaka-director/v1';
let active=null;
const newId=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,'0')).join('');
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function destroy(){active?.dispose();active=null;}
function page(project,shots){const requested=Number(location.hash.split('/')[3]||0),index=Number.isInteger(requested)&&requested>=0&&requested<shots.length?requested:0;return `<section id="director-embed" data-shot="${index}" data-shot-key="${esc(shots[index]?.studioShotId??String(index))}"><div class="creation-storyboard-heading"><h3>3D 导演台</h3><a class="btn" href="#project/${encodeURIComponent(project.id)}/${encodeURIComponent('剧本分镜')}">返回剧本分镜</a></div><p class="notice">独立预演与本地导出阶段：场景草稿保存在当前浏览器，JSON 不包含模型文件。PNG 暂不上传或用于生成任务。</p><div class="inline-buttons"><label>当前镜头 <select data-director-shot>${shots.map((s,i)=>`<option value="${i}" ${i===index?'selected':''}>镜头 ${String(i+1).padStart(2,'0')} · ${esc(s.title)}</option>`).join('')}</select></label><button class="btn" data-director-command="export-json" disabled>导出 JSON 工程</button><button class="btn primary" data-director-command="capture-png" disabled>导出 PNG 参考图</button><button class="btn" data-director-fullscreen>全屏导演台</button></div><p data-director-status role="status" aria-live="polite">正在加载导演台…</p><iframe title="3D 导演台场景编辑器" allow="fullscreen" class="director-frame"></iframe><figure data-director-preview hidden><img alt="最近导出的 3D 参考图"><figcaption>本地参考图预览</figcaption></figure></section>`;}
function mount({ownerId,projectId}){
 destroy();const root=document.getElementById('director-embed');if(!root)return;
 const frame=root.querySelector('iframe'),session=newId(),pending=new Map();let preview=null,disposed=false,ready=false;
 const status=text=>{root.querySelector('[data-director-status]').textContent=text;};
 const buttons=()=>root.querySelectorAll('[data-director-command]').forEach(b=>b.disabled=!ready||pending.size>0);
 const send=msg=>frame.contentWindow?.postMessage({protocol,session,...msg},location.origin);
 const download=(blob,ext)=>{const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=`${projectId.replace(/[^a-zA-Z0-9_-]/g,'_')}-shot-${Number(root.dataset.shot)+1}-${Date.now()}.${ext}`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
 const receive=event=>{
 const m=event.data;if(disposed||event.source!==frame.contentWindow||event.origin!==location.origin||m?.protocol!==protocol||m.session!==session)return;
 if(m.type==='ready'){ready=true;send({type:'init',scope:JSON.stringify([ownerId,projectId,root.dataset.shotKey??root.dataset.shot])});status('导演台已就绪。可编辑场景并导出工程或参考图。');buttons();return;}
 if(m.type==='notice'){if(typeof m.message==='string')status(m.message);return;}
 if(!pending.has(m.requestId))return;
 if(m.type!=='artifact'&&m.type!=='error')return;
 const task=pending.get(m.requestId);clearTimeout(task.timer);pending.delete(m.requestId);buttons();
 if(m.type==='error'){status(m.message||'导出失败，请重试。');return;}
 if(task.action==='export-json'&&m.kind==='json'&&m.document&&typeof m.document==='object'){download(new Blob([JSON.stringify(m.document,null,2)],{type:'application/json'}),'json');status('JSON 工程已导出。请同时保留本地导入的模型和动作文件。');}
 else if(task.action==='capture-png'&&m.kind==='png'&&m.bytes instanceof ArrayBuffer){const b=new Uint8Array(m.bytes);if(b.length<8||b[0]!==137||b[1]!==80||b[2]!==78||b[3]!==71){status('图片格式异常，请重试。');return;}const blob=new Blob([m.bytes],{type:'image/png'});download(blob,'png');if(preview)URL.revokeObjectURL(preview);preview=URL.createObjectURL(blob);root.querySelector('[data-director-preview] img').src=preview;root.querySelector('[data-director-preview]').hidden=false;status('PNG 参考图已导出到本机。');}
 else status('导出响应不符合预期，请重试。');
 };
 window.addEventListener('message',receive);
 const loadTimer=setTimeout(()=>{if(!ready)status('加载时间较长。请检查浏览器 WebGL 是否启用，以及导演台静态资源是否已构建。');},30000);
 root.querySelectorAll('[data-director-command]').forEach(b=>b.onclick=()=>{if(!ready||pending.size)return;const requestId=newId(),action=b.dataset.directorCommand;pending.set(requestId,{action,timer:setTimeout(()=>{pending.delete(requestId);buttons();status('导出超时，请等待画布就绪后重试。');},30000)});buttons();status('正在导出…');send({type:'command',requestId,action});});
 root.querySelector('[data-director-shot]').onchange=e=>{location.hash=`project/${encodeURIComponent(projectId)}/${encodeURIComponent('3D导演台')}/${e.target.value}`;};
 root.querySelector('[data-director-fullscreen]').onclick=async()=>{try{await frame.requestFullscreen();}catch{status('浏览器未允许全屏，可继续在当前页面编辑。');}};
 frame.src='/director/index.html?session='+encodeURIComponent(session);
 active={dispose(){disposed=true;clearTimeout(loadTimer);window.removeEventListener('message',receive);pending.forEach(t=>clearTimeout(t.timer));pending.clear();if(preview)URL.revokeObjectURL(preview);frame.remove();}};
}
window.DirectorEmbed={page,mount,destroy};
})();
