// Still pictures of a camera or of the device's own screen, one after the other and only while they are looked at.
const TEXTS={start:'正在取得影像…',403:'車機的鏡頭影像尚未開啟',204:'車機畫面在行駛時顯示',wait:'等待即時影像…'};
export function createFramePoller(target,{image,notice,status=()=>{},tr=text=>text}){
  let source=null,request=null,timer=null,url=null,frameId='';
  const say=text=>{const t=tr(text);if(notice.textContent!==t)notice.textContent=t;};
  function clear(){image.hidden=true;image.removeAttribute('src');if(url)target.URL.revokeObjectURL(url);url=null;frameId='';}
  function stop(){source=null;request?.abort();request=null;target.clearTimeout(timer);clear();say('');}
  async function next(){
    if(!source)return;
    const mine=source,control=request=new target.AbortController(),limit=target.setTimeout(()=>control.abort(),1500);
    let wait=230;
    try{
      const device=mine==='device',response=await target.fetch(device?'/api/driving-screen/frame':'/api/cockpit/camera/'+mine,{cache:'no-store',signal:control.signal,
        headers:device?{'X-Carrot-View':'driving',...(frameId?{'X-Last-Frame':frameId}:{})}:{'X-Cockpit-Preview':'1'}});
      if(source!==mine)return;
      status(response.status);
      if(response.status===200){
        const blob=await response.blob();if(source!==mine)return;
        const old=url;url=target.URL.createObjectURL(blob);image.src=url;image.hidden=false;if(old)target.URL.revokeObjectURL(old);
        frameId=response.headers.get('X-Frame-Id')||'';say('');
      }else if(response.status!==304){clear();say(TEXTS[response.status]||TEXTS.wait);wait=900;}
    }catch{if(source===mine){clear();say(TEXTS.wait);wait=900;}}
    finally{target.clearTimeout(limit);if(source===mine){request=null;timer=target.setTimeout(next,wait);}}
  }
  return {stop,start(what){if(source===what)return;stop();source=what;say(TEXTS.start);void next();},get source(){return source;}};
}
