// Coordinates are normalized edges on the uncropped ROAD image. The device
// publishes sparse observations, so never reuse them across camera sessions.
const names = {car:'汽車', bus:'巴士', truck:'貨車', person:'行人', motorcycle:'機車', bicycle:'自行車', 'traffic light':'交通號誌'};

export function validRoadSample(row) {
  return row?.lens==='road' && Number.isSafeInteger(row.frame) && row.frame>=0 && row.frame<=0xffffffff &&
    Number.isFinite(row.eof) && row.eof>0 && Number.isFinite(row.ttl) && row.ttl>0 && row.ttl<=650 &&
    Array.isArray(row.size) && row.size.length===2 && row.size.every(x=>Number.isInteger(x)&&x>0&&x<=4096) &&
    Array.isArray(row.boxes) && row.boxes.length<=24 && row.boxes.every(b=>Array.isArray(b) && b.length===5 &&
      typeof b[0]==='string' && Object.hasOwn(names,b[0]) && b.slice(1).every(Number.isInteger) &&
      0<=b[1] && b[1]<b[3] && b[3]<=10000 && 0<=b[2] && b[2]<b[4] && b[4]<=10000);
}

export function matchRoadSample(rows,frame,now,width,height) {
  if(frame?.source!=='live'||frame.imageMapping!=='rtp'||!Number.isInteger(frame.frameId)||
    !(width>0&&height>0)||!(now>=frame.at&&now-frame.at<150))return null;
  for(let i=rows.length-1;i>=0;i--){
    const row=rows[i], gap=frame.frameId-row.frame;
    if(gap<0)continue; // metadata can arrive ahead of the WebRTC picture
    if(now>=row.until || gap>2 || Math.abs(row.size[0]*height/(row.size[1]*width)-1)>.01)return null;
    // A late result can cover at most two subsequent 20 Hz frames, and only
    // with corroborating exposure time. An unmapped clock needs an exact ID.
    if(frame.clockMappingConfidence==='exact-frame' && Number.isFinite(frame.cameraTimestampEof)){
      if(Math.abs(frame.cameraTimestampEof-row.eof-gap*50e6)>12e6)return null;
    }else if(gap!==0)return null;
    return row;
  }
  return null;
}

export function createLiveYolo(doc,target,report) {
  let feed=null,layer=null,observer=null,frame=null,painted=null,expiry=null,unsubscribe=null;
  let rows=[],lastSample=-Infinity;
  const now=()=>target.performance.now();
  const live=()=>!doc.hidden && doc.body.dataset.cockpitLive==='true' &&
    target.CarrotVisionState?.controlState==='live' && !target.CarrotVisionReplay?.isActive?.() &&
    !target.CarrotVisionReplay?.status?.()?.active;
  function clear(){
    clearTimeout(expiry);
    if(layer)layer.style.display='none';
    painted=null;
  }
  function stop(){
    clear();
    unsubscribe?.();unsubscribe=null;
    feed?.close();feed=null;
    observer?.disconnect();observer=null;
    layer?.remove();layer=null;
    rows=[];frame=null;lastSample=-Infinity;
  }
  function update(enabled){
    if(!enabled || !live()){
      if(feed)stop();
      if(enabled)report('等待即時影像');
      return;
    }
    if(feed)return;
    const canvas=doc.getElementById?.('carrotOverlayCanvas');
    const video=doc.getElementById?.('carrotRoadVideo');
    if(!canvas || !video || !target.EventSource || !target.DriveVisionPresentedFrames?.subscribe){
      report('目前無法接收車機框線');return;
    }
    report('等待車機 YOLO 資料');
    let source;
    try { source=new target.EventSource('/api/cockpit/live-yolo'); }
    catch { report('目前無法接收車機框線');return; }
    feed=source;
    layer=doc.createElement('div');
    layer.className='carrot-stage__canvas clive-yolo';
    layer.setAttribute('aria-hidden','true');
    layer.style.display='none';
    canvas.after(layer);
    // Use the exact same coordinate system as the road canvas, including
    // letterboxing, crop, zoom, projected displays and fullscreen changes.
    function align(){
      if(feed!==source)return;
      const {width,height,transform}=canvas.style;
      Object.assign(layer.style,{width,height,transform});
    }
    align();
    observer=new target.MutationObserver(align);
    observer.observe(canvas,{attributes:true,attributeFilter:['style']});
    function draw(){
      if(feed!==source)return;
      if(!live()){stop();report('等待即時影像');return;}
      const time=now();
      const row=matchRoadSample(rows,frame,time,video.videoWidth,video.videoHeight);
      if(!row){
        clear();
        report(time-lastSample>1800?'等待車機 YOLO 資料':'等待同步影格');
        return;
      }
      report(row.boxes.length?'已同步 · '+row.boxes.length+' 個物件':'已同步 · 無物件');
      if(painted===row)return;
      clear();
      painted=row;
      expiry=setTimeout(()=>{
        clear();
        report('等待同步影格');
      },Math.min(150,row.until-time));
      if(!row.boxes.length)return;
      layer.replaceChildren(...row.boxes.map(([kind,x,y,r,b])=>{
        const box=doc.createElement('div');
        box.className='clive-yolo-box';
        if(['person','motorcycle','bicycle'].includes(kind))box.className+=' clive-yolo-small';
        Object.assign(box.style,{left:x/100+'%',top:y/100+'%',width:(r-x)/100+'%',height:(b-y)/100+'%'});
        box.title=names[kind];
        return box;
      }));
      layer.style.display='block';
    }
    unsubscribe=target.DriveVisionPresentedFrames.subscribe(detail=>{
      if(feed!==source)return;
      if(detail.source!=='live'){stop();return;}
      if(detail.reason==='late-rtp-mapping'&&!frame)return;
      if(detail.reason!=='late-rtp-mapping' && Number.isFinite(detail.frameId) && Number.isFinite(frame?.frameId) &&
        detail.frameId<frame.frameId)rows=[];
      frame={...detail,at:detail.reason==='late-rtp-mapping'?frame.at:now()};
      draw();
    });
    source.onmessage=event=>{
      if(feed!==source)return;
      let row;
      try{row=JSON.parse(event.data);}catch{return;}
      if(!validRoadSample(row))return;
      const last=rows.at(-1);
      if(last && row.eof<=last.eof)return;
      if(last && row.frame<=last.frame)rows=[];
      lastSample=now();
      rows=rows.filter(r=>r.until>lastSample).slice(-3);
      rows.push({...row,until:lastSample+row.ttl});
      draw();
    };
    source.onerror=()=>{
      if(feed!==source)return;
      clear();rows=[];lastSample=-Infinity;
      report('等待車機重新連線');
    };
  }
  return {update,stop};
}
