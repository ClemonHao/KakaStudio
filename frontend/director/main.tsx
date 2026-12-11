import React from 'react';
import {createRoot} from 'react-dom/client';
import {reaction} from 'mobx';
import {DirectorDesk} from '@/ui/shell/DirectorDesk';
import type {DirectorDeskStores} from '@/ui/shell/DirectorDeskContext';
import type {DeskDocument} from '@/document/DeskDocument';
import type {CaptureProduct} from '@/capture/CaptureProduct';
import './style.css';

const protocol='kaka-director/v1';
class ScenePersistence {
  stop: (()=>void)|undefined;
  constructor(private stores:DirectorDeskStores,private key:string,private notify:(text:string)=>void){}
  start(){
    try{const raw=localStorage.getItem(this.key);if(raw){const result=this.stores.dispatcher.dispatch({type:'desk.import-document',payload:{document:JSON.parse(raw)}},this.stores,{record:false});if(!result.ok)this.notify('场景草稿无法恢复，请导入另存的 JSON。');}}catch{this.notify('无法读取浏览器场景草稿，请手动导出 JSON。');}
    this.stop=reaction(()=>this.stores.documentImports.isRestoring?null:this.stores.dispatcher.query({type:'desk.export-document',payload:{}},this.stores),r=>{
      if(!r?.ok)return;
      this.persist(r.value as DeskDocument);
    },{delay:500});
  }
  private persist(d:DeskDocument){
    try{if(d.entities.some(e=>e.sourceUrl?.startsWith('blob:'))||d.actions.some(a=>a.url.startsWith('blob:'))){localStorage.removeItem(this.key);this.notify('本地模型/动作不能跨刷新恢复，请另存 JSON 并保留源文件。');return;}localStorage.setItem(this.key,JSON.stringify(d));}catch{this.notify('浏览器存储空间不足或不可用，请手动导出 JSON。');}
  }
  dispose(){
    this.stop?.();
    if(!this.stores.documentImports.isRestoring){
      const r=this.stores.dispatcher.query({type:'desk.export-document',payload:{}},this.stores);
      if(r.ok)this.persist(r.value as DeskDocument);
    }
  }
}

class DeskHost {
  stores:DirectorDeskStores|undefined;
  persistence:ScenePersistence|undefined;
  disposed=false;
  session=new URLSearchParams(location.search).get('session');
  send(type:string,payload:object={}){if(!this.disposed)parent.postMessage({protocol,session:this.session,type,...payload},location.origin);}
  onImportModel(){return ()=>{};}
  onRegisterAssets(){return ()=>{};}
  reportReady(){}
  async reportCapture(product:CaptureProduct){
    if(product.kind!=='image')return;
    try{const blob=await(await fetch(product.blobUrl)).blob();const bytes=await blob.arrayBuffer();if(!this.disposed)parent.postMessage({protocol,session:this.session,type:'artifact',requestId:product.requestId,kind:'png',bytes},location.origin,[bytes]);}catch{this.send('error',{requestId:product.requestId,message:'截图失败，请稍后重试。'});}
  }
  ready=(stores:DirectorDeskStores)=>{this.stores=stores;this.send('ready');};
  receive=(event:MessageEvent)=>{
    const m=event.data;
    if(event.source!==parent||event.origin!==location.origin||m?.protocol!==protocol||m.session!==this.session||!this.stores)return;
    if(m.type==='init'&&typeof m.scope==='string'&&m.scope.length<1024&&!this.persistence){this.persistence=new ScenePersistence(this.stores,'kaka.director.v1.'+m.scope,text=>this.send('notice',{message:text}));this.persistence.start();return;}
    if(m.type!=='command'||typeof m.requestId!=='string'||m.requestId.length>100)return;
    try{
      if(m.action==='export-json'){const r=this.stores.dispatcher.query({type:'desk.export-document',payload:{}},this.stores);if(!r.ok)throw Error();this.send('artifact',{kind:'json',requestId:m.requestId,document:r.value});}
      else if(m.action==='capture-png'){const r=this.stores.dispatcher.dispatch({type:'capture.frame',payload:{requestId:m.requestId,hideHelpers:true}},this.stores);if(!r.ok)throw Error();}
    }catch{this.send('error',{requestId:m.requestId,message:'操作暂不可用，请等待画布加载完成后重试。'});}
  };
  dispose(){this.disposed=true;this.persistence?.dispose();window.removeEventListener('message',this.receive);}
}
class DeskErrorBoundary extends React.Component<React.PropsWithChildren, {failed:boolean}>{state={failed:false};static getDerivedStateFromError(){return {failed:true};}render(){return this.state.failed?<p role="alert">3D 导演台加载失败，请检查浏览器 WebGL 支持并刷新页面。</p>:this.props.children;}}
const host=new DeskHost();
window.addEventListener('message',host.receive);
const root=createRoot(document.getElementById('root')!);
root.render(<DeskErrorBoundary><DirectorDesk host={host} onReady={host.ready} builtinAssetBaseUrl="/director/builtin-assets" width="100%" height="100%" presentation={{captureImage:{label:'导出 PNG 参考图'},captureFeedback:'default'}}/></DeskErrorBoundary>);
window.addEventListener('pagehide',()=>{host.dispose();root.unmount();},{once:true});
