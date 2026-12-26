// The flat map to choose on: places as numbers, routes to compare. Display only.
export function createPlanMap(win,host,{zh,failed,select}){
  let map=null,base=null,baseKey='',tile='https://tile.openstreetmap.org/{z}/{x}/{y}.png',offline=null,layers=[],wanted=null;
  const L=()=>win.L;
  function basemap(){
    if(!map)return;
    const info=offline?.info(),at=map.getCenter(),b=info?.bounds,local=b&&at.lat>=b[1]&&at.lat<=b[3]&&at.lng>=b[0]&&at.lng<=b[2],key=local?'local:'+info.version:'online';
    if(key===baseKey)return;
    if(base)map.removeLayer(base);baseKey=key;
    base=local?offline.layer(L()):L().tileLayer(tile,{maxZoom:19,keepBuffer:0,updateWhenIdle:true,referrerPolicy:'strict-origin-when-cross-origin'});
    base.on('tileerror',()=>failed?.(true)).on('load',()=>failed?.(false)).addTo(map);
  }
  function open(){
    if(map||!L())return !!map;
    map=L().map(host,{zoomControl:false,attributionControl:false,zoomSnap:.25}).setView([23.8,120.95],7);
    offline=win.CarrotOfflineMap?.start({tr:zh,onChange:basemap});void offline?.refresh();
    basemap();map.on('moveend',basemap);
    if(typeof win.ResizeObserver==='function')new win.ResizeObserver(()=>{map.invalidateSize({pan:false});if(wanted)fit(wanted);}).observe(host);
    return true;
  }
  const badge=(text,name)=>L().divIcon({className:'plan-pin '+name,html:'<i></i>',iconSize:[0,0]}),label=(marker,text)=>{const i=marker.getElement?.()?.firstElementChild;if(i)i.textContent=text;};
  function pin(at,text,name,action){
    const m=L().marker(at,{icon:badge(text,name),interactive:!!action,keyboard:false,zIndexOffset:name==='car'?500:name.includes('on')?400:0}).addTo(map);
    label(m,text);if(action)m.on('click',action);layers.push(m);
  }
  function fit({points,room}){
    if(!points.length)return;
    const size=map.getSize(),pad=[Math.min(room.left+40,size.x*.8),room.top+40],end=[room.right+40,Math.min(room.bottom+34,size.y*.84)];
    map.fitBounds(L().latLngBounds(points),{paddingTopLeft:pad,paddingBottomRight:end,maxZoom:16.5,animate:false});
  }
  return {
    /** car and end: places. pins: [{place, text, action}]. routes: [{coordinates, text, on}], room: pixels covered at the edges. */
    show({car=null,end=null,pins=[],stops=[],routes=[],room={left:0,right:0,top:0,bottom:0}}){
      if(!open())return;
      for(const l of layers)map.removeLayer(l);layers=[];
      const at=p=>[p.latitude,p.longitude],points=[];
      for(const r of [...routes].sort((a,b)=>a.on-b.on)){
        const line=r.coordinates.map(([lon,lat])=>[lat,lon]);points.push(...line);
        layers.push(L().polyline(line,{className:r.on?'plan-route on-edge':'plan-route edge',weight:r.on?13:9,interactive:false}).addTo(map));
        const way=L().polyline(line,{className:r.on?'plan-route on':'plan-route',weight:r.on?8:5}).addTo(map).on('click',()=>select?.(r.id));layers.push(way);
        // Where this way is on its own the time is easy to read
        const others=routes.filter(o=>o!==r).flatMap(o=>o.coordinates),apart=r.coordinates.map((p,i)=>[Math.min(1e9,...others.map(q=>Math.hypot(p[0]-q[0],p[1]-q[1]))),i]).sort((a,b)=>b[0]-a[0])[0];
        const middle=r.coordinates[apart&&others.length?apart[1]:Math.floor(r.coordinates.length/2)];
        if(middle)pin([middle[1],middle[0]],r.text,'time'+(r.on?' on':''),()=>select?.(r.id));
      }
      for(const p of pins){pin(at(p.place),p.text,'number',p.action);points.push(at(p.place));}
      for(const s of stops){pin(at(s),'','stop');points.push(at(s));}
      if(end){pin(at(end),'','end');points.push(at(end));}
      if(car){pin(at(car),'','car');points.push(at(car));}
      wanted={points,room};fit(wanted);
    },
    refresh:()=>map?.invalidateSize({pan:false}),
    stop(){offline?.stop();map?.remove();map=null;},
  };
}
