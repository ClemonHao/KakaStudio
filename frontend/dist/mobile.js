/* Responsive presentation and accessible navigation; business permissions remain in accounts.js. */
(() => {
  const sidebar=document.querySelector('#sidebar');
  const main=document.querySelector('#main');
  const menu=document.querySelector('#menu');
  if(!sidebar||!main||!menu)return;
  const narrow=matchMedia('(max-width: 680px), (max-height: 500px) and (max-width: 1023px) and (pointer: coarse)');
  const shell=document.querySelector('.shell');
  const sourceNav=document.querySelector('#nav');
  const modal=document.querySelector('#modal');
  let expanded=false;
  const menuHome=document.createComment('Original desktop menu position');
  menu.before(menuHome);
  const originalMenuHTML=menu.innerHTML;
  const originalMenuLabel=menu.getAttribute('aria-label');
  const originalIcons=new WeakMap();
  const backdrop=document.createElement('button');
  backdrop.type='button';backdrop.className='mobile-nav-backdrop';backdrop.tabIndex=-1;
  backdrop.setAttribute('aria-label','收起菜单遮罩');backdrop.hidden=true;
  document.body.append(backdrop);


  function syncSidebar(){
    const mobile=narrow.matches;
    const overlay=mobile&&expanded;
    if(mobile&&menu.parentElement!==sidebar){
      sidebar.prepend(menu);
      menu.innerHTML='<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
    }else if(!mobile&&menu.parentElement===sidebar){
      menuHome.after(menu);menu.innerHTML=originalMenuHTML;
    }
    backdrop.hidden=!overlay;
    document.body.classList.toggle('sidebar-expanded',overlay);
    document.body.classList.toggle('mobile-drawer-open',overlay);
    sidebar.classList.toggle('is-expanded',overlay);
    shell.inert=overlay;
    if(mobile){
      menu.setAttribute('aria-controls','nav');menu.setAttribute('aria-expanded',String(expanded));
      menu.setAttribute('aria-label',expanded?'收起菜单':'展开菜单');menu.title=expanded?'收起菜单':'展开菜单';
    }else{
      menu.removeAttribute('aria-controls');menu.removeAttribute('aria-expanded');menu.removeAttribute('title');
      menu.setAttribute('aria-label',originalMenuLabel||'展开导航');
    }
    if(overlay){
      sidebar.setAttribute('role','dialog');sidebar.setAttribute('aria-modal','true');sidebar.setAttribute('aria-label','工作空间导航');
    }else{
      sidebar.removeAttribute('role');sidebar.removeAttribute('aria-modal');sidebar.removeAttribute('aria-label');
    }
  }
  function setExpanded(open,restore=true){
    const wasOpen=expanded;
    expanded=open;syncSidebar();
    if(wasOpen&&!open&&restore)menu.focus();
  }
  menu.onclick=()=>{if(narrow.matches)setExpanded(!expanded);};
  backdrop.onclick=()=>setExpanded(false);
  sidebar.addEventListener('keydown',event=>{
    if(!narrow.matches||!expanded)return;
    if(event.key==='Escape'){event.preventDefault();setExpanded(false);}
    if(event.key==='Tab'&&narrow.matches){
      const focusable=[...sidebar.querySelectorAll('a[href],button:not(:disabled)')].filter(el=>el.getClientRects().length);
      const first=focusable[0],last=focusable.at(-1);
      if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}
      else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}
    }
  });
  sourceNav.addEventListener('click',event=>{if(narrow.matches&&event.target.closest('a'))setExpanded(false,false);});
  sidebar.querySelector('#profile')?.addEventListener('click',()=>{if(narrow.matches)setExpanded(false,false);});
  window.addEventListener('hashchange',()=>{if(narrow.matches)setExpanded(false,false);});

  const railIcons={
    users:'<circle cx="9" cy="8" r="3"/><path d="M3 21v-2a6 6 0 0 1 12 0v2m1-16a3 3 0 0 1 0 6m2 4a5 5 0 0 1 3 4v2"/>',
    permissions:'<path d="m12 3 8 3v6c0 5-8 9-8 9s-8-4-8-9V6z"/><circle cx="12" cy="10" r="2"/><path d="M12 12v4"/>',
    system:'<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 7h1m-1 10h1m5-10h4m-4 10h4"/>',
    audit:'<path d="M14 3H5v18h14V8zM14 3v5h5M8 12h8m-8 4h6"/>',
    account:'<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/>',
    login:'<path d="M14 4h6v16h-6M3 12h12m-4-4 4 4-4 4"/>',
    apply:'<circle cx="9" cy="8" r="4"/><path d="M2 21v-2a7 7 0 0 1 12-5m4 1v6m-3-3h6"/>'
  };
  function prepareNavigation(){
    for(const link of sourceNav.querySelectorAll('a[href]')){
      if(!narrow.matches){
        const saved=originalIcons.get(link);
        if(saved){
          const label=link.querySelector('.sidebar-link-label');
          if(label)label.replaceWith(document.createTextNode(label.textContent));
          link.querySelector('svg')?.remove();
          if(saved.svg)link.prepend(saved.svg.cloneNode(true));
          for(const [key,value] of Object.entries(saved.attributes)){
            if(value===null)link.removeAttribute(key);else link.setAttribute(key,value);
          }
          delete link.dataset.railIcon;originalIcons.delete(link);
        }
        continue;
      }
      if(!originalIcons.has(link))originalIcons.set(link,{
        svg:link.querySelector('svg')?.cloneNode(true),
        attributes:Object.fromEntries(['title','aria-label','aria-current'].map(key=>[key,link.getAttribute(key)]))
      });
      // Accounts redraws this menu after route/permission changes. Keep its exact links.
      if(!link.querySelector('.sidebar-link-label')){
        const label=document.createElement('span');label.className='sidebar-link-label';
        const text=[...link.childNodes].filter(node=>node.nodeType===Node.TEXT_NODE);
        label.textContent=text.map(node=>node.textContent).join('').trim();
        text.forEach(node=>node.remove());link.append(label);
      }
      const label=link.querySelector('.sidebar-link-label').textContent;
      const route=link.hash.slice(1);
      if(railIcons[route]&&link.dataset.railIcon!==route){
        link.querySelector('svg')?.remove();
        link.insertAdjacentHTML('afterbegin','<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true">'+railIcons[route]+'</svg>');
        link.dataset.railIcon=route;
      }
      link.setAttribute('aria-label',label);link.title=label;
      if(link.classList.contains('active'))link.setAttribute('aria-current','page');else link.removeAttribute('aria-current');
      link.querySelector('svg')?.setAttribute('aria-hidden','true');
      // Guest login/application links also need a recognisable icon in the collapsed rail.
      if(!link.querySelector('svg')){
        link.insertAdjacentHTML('afterbegin','<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/></svg>');
      }
    }
    const profile=sidebar.querySelector('#profile');
    if(profile){profile.setAttribute('aria-label','个人账号');profile.title='个人账号';}
    const signedIn=!!sourceNav.querySelector('a[href="#account"]');
    document.body.classList.toggle('mobile-auth',!signedIn);
  }
  new MutationObserver(prepareNavigation).observe(sourceNav,{childList:true,subtree:true});

  function prepareFilters(){
    const toolbar=main.querySelector('.engineering-list-toolbar');
    if(!toolbar||toolbar.querySelector('.mobile-filter-toggle'))return;
    const controls=[...toolbar.children].filter(el=>el.matches('label,button'));
    if(!controls.length)return;
    const panel=document.createElement('div');panel.className='mobile-filter-fields';panel.id='mobile-engineering-filters';
    panel.setAttribute('role','group');panel.setAttribute('aria-label','工程筛选与排序');
    controls.forEach(control=>panel.append(control));
    const toggle=document.createElement('button');toggle.type='button';toggle.className='mobile-filter-toggle';
    toggle.innerHTML='<span>筛选与排序</span><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
    toggle.setAttribute('aria-controls',panel.id);
    const setFilters=open=>{panel.hidden=narrow.matches&&!open;toggle.setAttribute('aria-expanded',String(!panel.hidden));};
    toggle.onclick=()=>setFilters(panel.hidden);
    panel.addEventListener('change',()=>{
      const active=[...panel.querySelectorAll('select')].filter(el=>el.id==='engineering-sort'?el.value!=='updated_desc':el.value!=='all').length;
      toggle.querySelector('span').textContent='筛选与排序'+(active?' · 已选 '+active+' 项':'');
    });
    toolbar.append(toggle,panel);setFilters(false);
  }
  let tableNumber=0;
  function prepareTables(){
    for(const table of main.querySelectorAll('table')){
      if(!table.dataset.mobileId)table.dataset.mobileId='mobile-table-'+(++tableNumber);
      const headers=[...table.querySelectorAll('thead th')];
      if(!headers.length)continue;
      const matrix=headers[0].textContent.includes('业务权限');
      table.classList.toggle('mobile-card-table',!matrix);
      table.dataset.mobileActions=headers.at(-1).textContent.trim()==='操作'?'true':'false';
      table.classList.toggle('mobile-permission-matrix',matrix);
      table.setAttribute('role','table');
      headers.forEach((header,index)=>{header.id=table.dataset.mobileId+'-col-'+index;header.setAttribute('scope','col');header.setAttribute('role','columnheader');});
      table.querySelectorAll('thead,tbody').forEach(group=>group.setAttribute('role','rowgroup'));
      table.querySelectorAll('tr').forEach(row=>row.setAttribute('role','row'));
      for(const row of table.querySelectorAll('tbody tr')){
        row.classList.toggle('mobile-empty-row',row.cells.length===1&&row.cells[0].colSpan>1);
        [...row.cells].forEach((cell,index)=>{
          cell.dataset.label=headers[index]?.textContent.trim()||'';
          cell.setAttribute('role','cell');cell.setAttribute('headers',headers[index]?.id||'');
        });
      }
      if(matrix){
        const wrapper=table.closest('.table-wrap');
        if(wrapper){wrapper.tabIndex=0;wrapper.setAttribute('role','region');wrapper.setAttribute('aria-label','角色权限矩阵，可横向滚动');}
      }
    }
  }
  function prepareTabs(){
    if(!narrow.matches)return;
    const tabs=main.querySelector('.detail-tabs');
    const active=tabs?.querySelector('.active');
    if(active)tabs.scrollLeft=active.offsetLeft-tabs.offsetLeft-(tabs.clientWidth-active.offsetWidth)/2;
  }
  let pending=false;
  new MutationObserver(()=>{
    if(!pending){pending=true;requestAnimationFrame(()=>{pending=false;prepareTables();prepareFilters();prepareTabs();});}
  }).observe(main,{childList:true,subtree:true});
  narrow.addEventListener('change',()=>{setExpanded(false,false);prepareNavigation();const panel=document.querySelector('.mobile-filter-fields');if(panel){panel.hidden=false;document.querySelector('.mobile-filter-toggle')?.setAttribute('aria-expanded','true');}});
  let updateViewport=()=>{};
  if(window.visualViewport){
    const viewport=window.visualViewport;
    updateViewport=()=>{
      document.body.classList.toggle('mobile-keyboard',narrow.matches&&viewport.height<window.innerHeight*.72);
      document.documentElement.style.setProperty('--mobile-visible-height',viewport.height+'px');
      if(modal)modal.style.bottom=narrow.matches&&modal.open?Math.max(0,innerHeight-viewport.height-viewport.offsetTop)+'px':'';
    };
    viewport.addEventListener('resize',updateViewport);
    viewport.addEventListener('scroll',updateViewport);
    updateViewport();
  }
  if(modal){
    modal.setAttribute('aria-labelledby','mobile-dialog-title');
    new MutationObserver(()=>{
      updateViewport();
      if(!modal.open)return;
      const title=modal.querySelector('.modal-heading h2');if(title)title.id='mobile-dialog-title';
    }).observe(modal,{attributes:true,attributeFilter:['open']});
  }
  syncSidebar();prepareNavigation();prepareTables();prepareFilters();
})();
