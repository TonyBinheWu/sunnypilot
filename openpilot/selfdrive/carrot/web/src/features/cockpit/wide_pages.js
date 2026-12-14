// Enhance the same-origin cockpit frames only. All original inputs, listeners,
// confirmations, list virtualization and history remain with their original apps.
const wide='(min-width: 1000px) and (min-height: 345px) and (min-aspect-ratio: 3/2)';
function node(doc,tag,style,text){
  const el=doc.createElement(tag);
  el.className=style||'';
  if(text)el.textContent=text;
  if(tag==='button')el.type='button';
  return el;
}

export function pageSlice(count,capacity,index){
  const pages=Math.max(1,Math.ceil(count/capacity));
  const page=Math.max(0,Math.min(pages-1,index));
  return {page,pages,start:page*capacity,end:Math.min(count,(page+1)*capacity)};
}

function pager(doc,label,turn){
  const bar=node(doc,'nav','cc-pager');
  bar.setAttribute('aria-label',label);
  const prev=node(doc,'button','','‹'),position=node(doc,'span'),next=node(doc,'button','','›');
  prev.setAttribute('aria-label',label+'上一頁');next.setAttribute('aria-label',label+'下一頁');
  position.setAttribute('aria-live','polite');
  prev.onclick=()=>turn(-1);next.onclick=()=>turn(1);
  bar.append(prev,position,next);
  return {bar,show(page,pages){
    bar.hidden=pages<=1;prev.disabled=page<=0;next.disabled=page>=pages-1;
    const value=(page+1)+' / '+pages;
    if(position.textContent!==value)position.textContent=value;
  }};
}

// Keep virtualized lists in their original scroll container. On wide screens
// the dashcam panel fits two full rows, including one 10px gutter.
export function scrollPage(height,total,offset,fullRows=false){
  const limit=Math.max(0,total-height);
  const step=Math.max(1,height+(fullRows?10:-32));
  const last=height&&limit>3?Math.ceil((limit-2)/step):0;
  const page=offset>=limit-2?last:Math.max(0,Math.min(last-1,Math.round(offset/step)));
  return {page,pages:last+1,step,limit};
}

function viewportPager(doc,host,mount,label){
  const win=doc.defaultView;
  const current=()=>scrollPage(host.clientHeight,host.scrollHeight,host.scrollTop,
    host.id==='dashcamRoutes'&&win.matchMedia(wide).matches);
  const control=pager(doc,label,delta=>{
    const {page,step,limit}=current();
    host.scrollTo({top:Math.min(limit,Math.max(0,page+delta)*step),
      behavior:win.matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
  });
  mount.append(control.bar);
  function sync(){
    const {page,pages}=current();
    control.show(page,pages);
  }
  host.addEventListener('scroll',sync,{passive:true});
  new win.ResizeObserver(sync).observe(host);
  new win.MutationObserver(sync).observe(host,{childList:true,subtree:true});
  sync();
}

function installSettings(doc){
  const host=doc.getElementById('items'),title=doc.getElementById('itemsTitle');
  const win=doc.defaultView,media=win.matchMedia(wide);
  const list=doc.getElementById('groupList');
  let index=0,heading='';
  const pages=pager(doc,'設定項目',delta=>{index+=delta;refresh();});
  title.parentElement.append(pages.bar);
  const category=doc.getElementById('carrotTabContent');
  viewportPager(doc,list,category,'設定分類');
  const devices=doc.getElementById('deviceTabContent');
  viewportPager(doc,doc.getElementById('deviceGroupList'),devices,'裝置分類');
  function refresh(){
    const rows=[...host.querySelectorAll('.setting')];
    if(title.textContent!==heading){index=0;heading=title.textContent;}
    const available=host.closest('#settingScreenItems').clientHeight;
    const enabled=media.matches && available>200 && !host.hidden && rows.length>0 &&
      !host.querySelector('.setting-profile-section') && !host.closest('.is-detail');
    const large=Number(doc.documentElement.dataset.textScale)>125;
    const capacity=large||available<470?2:4;
    const slice=pageSlice(rows.length,capacity,index);
    index=slice.page;
    host.classList.toggle('cc-control-grid',enabled);
    host.classList.toggle('cc-one-row',capacity===2||rows.length<=2);
    for(const [i,row] of rows.entries()){
      row.classList.toggle('cc-offpage',enabled&&(i<slice.start||i>=slice.end));
      const section=row.closest('.setting-section-block');
      const group=section?.querySelector('.setting-group-card__title')?.textContent;
      if(group && row.dataset.ccGroup!==group)row.dataset.ccGroup=group;
    }
    pages.show(index,enabled?slice.pages:1);
    if(enabled)host.parentElement.scrollTop=0;
  }
  new win.MutationObserver(refresh).observe(host,{childList:true,subtree:true});
  new win.ResizeObserver(refresh).observe(host.parentElement);
  media.addEventListener('change',refresh);
  refresh();
}

export function installWidePages(doc){
  if(!doc.defaultView?.ResizeObserver || !doc.getElementById('items') || doc.getElementById('ccLogsRail'))return;
  installSettings(doc);
  const logs=doc.getElementById('pageLogs');
  const rail=logs.querySelector('.logs-tabbar');
  rail.id='ccLogsRail';
  const heading=node(doc,'h2','cc-log-title','行車紀錄');
  rail.prepend(heading);
  const dash=doc.getElementById('logsDashcamPanel');
  const detail=dash.querySelector('details');
  const access=node(doc,'button','cc-preferences','駕駛偏好回放');
  function sync(){
    access.setAttribute('aria-pressed',String(detail.open));
    dash.classList.toggle('cc-playback',detail.open);
  }
  detail.addEventListener('toggle',sync);sync();
  rail.insertBefore(access,doc.getElementById('logsMenu'));
  access.onclick=()=>{
    if(dash.hidden)doc.getElementById('logsTabDashcam').click();
    detail.open=!detail.open;
  };
  for(const [id,label] of [['dashcamRoutes','行車影像'],['screenrecordVideos','螢幕錄影']]){
    const host=doc.getElementById(id),panel=host.parentElement;
    const row=node(doc,'header','cc-list-head');
    row.append(node(doc,'h2','',label));
    panel.insertBefore(row,panel.firstChild);
    viewportPager(doc,host,row,label);
  }
}

export function installWideNavigation(doc){
  const title=doc.getElementById('searchTitle');
  if(!title||!doc.defaultView?.MutationObserver||doc.getElementById('ccRoutes'))return;
  const sheet=title.parentElement;
  const search=node(doc,'section','cc-search'),saved=node(doc,'section','cc-saved'),route=node(doc,'section','cc-route');
  search.id='ccRoutes';
  const get=id=>doc.getElementById(id);
  const actions=get('clear').parentElement;
  const config=get('mapConfig');
  search.append(title,get('form'),get('status'),get('results'));
  saved.append(get('favoritesTitle'),get('addFavorite'),get('favoritesNote'),get('favoritesStatus'),get('retryFavorites'),get('favorites'),get('favoriteForm'));
  route.append(node(doc,'h2','cc-route-title','目前導航'),get('current'),actions,get('note'),config);
  sheet.append(search,saved,route);
  sheet.classList.add('cc-nav-panel');
  const editor=get('favoriteForm');
  const showEditor=()=>saved.classList.toggle('cc-editing',!editor.hidden);
  new doc.defaultView.MutationObserver(showEditor).observe(editor,{attributes:true,attributeFilter:['hidden']});
  showEditor();
  config.addEventListener('toggle',()=>route.classList.toggle('cc-map-options',config.open));
}
