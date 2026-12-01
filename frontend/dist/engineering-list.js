/* Shared list rules: completion and delivery are distinct project states. */
(function(root){
 const ownerKey=e=>e.owner_user_id||(e.owner?'name:'+e.owner:'__unassigned__');
 const counts=projects=>({total:projects.length,pending:projects.filter(p=>p.status==='待审核').length,completed:projects.filter(p=>p.status==='已完成').length,delivery:projects.filter(p=>p.status==='已完成'&&p.delivery_status!=='delivered').length});
 function select(engineerings,settings){
  const search=(settings.search||'').trim().toLocaleLowerCase();
  const entries=engineerings.filter(e=>(!search||[e.name,e.theme,e.client,e.owner].join(' ').toLocaleLowerCase().includes(search))&&(!settings.owner||settings.owner==='all'||ownerKey(e)===settings.owner)&&(!settings.status||settings.status==='all'||e.status===settings.status));
  const order=settings.sort||'updated_desc';
  const text=(a,b)=>String(a||'').localeCompare(String(b||''),'zh-CN',{numeric:true,sensitivity:'base'});
  const timestamp=value=>{const parsed=Date.parse(value);return Number.isNaN(parsed)?0:parsed};
  return entries.sort((a,b)=>{
   let result=0;
   if(order.startsWith('owner')){
    if(!a.owner!==!b.owner)return a.owner?-1:1;
    result=text(a.owner,b.owner)*(order==='owner_desc'?-1:1);
   }else{
    const field=order.startsWith('created')?'created_at':'updated_at';
    result=(timestamp(a[field])-timestamp(b[field]))*(order.endsWith('_asc')?1:-1);
   }
   return result||text(a.name,b.name)||text(a.id,b.id);
  });
 }
 const api={ownerKey,counts,select};
 if(typeof module!=='undefined'&&module.exports)module.exports=api;
 else root.EngineeringList=api;
})(globalThis);
