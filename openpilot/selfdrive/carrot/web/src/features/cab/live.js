// The live road picture with the planned path, lanes and the lead: the drive page of the web in its own frame, without its controls.
const EVERY=700,ROUTE=100,STUCK=15000,BLANK=20000,KEPT=60000; // ms: look, a session that shows nothing, a frame that did not load
const HIDE='html,body{background:#05080b!important;overflow:hidden!important}.topbar,.clive,.chud::before,#visionStartOverlay,.carrot-stage__controls,.nav-rail,.fab{display:none!important}html:root{--app-nav-left-gap:0px;--app-nav-bottom-gap:0px;--nav-bar-height:0px;--nav-bar-height-desktop:0px;--nav-rail-width:0px}';

/** changed(state): 'wait', 'live', 'busy' (another screen has the only stream) or 'off' (not allowed on the device). */
export function createLiveCamera(doc,target,host,changed,rainbow=()=>false,turn=()=>null,route=()=>null){
  let kept=null,leaving=null,frame=null,timer=null,began=0,tried=0,state='',busy=false,ready=false;
  const now=()=>target.performance.now();
  const say=next=>{if(next===state)return;state=next;if(frame)frame.style.visibility=next==='live'?'visible':'hidden';changed(next);};
  const page=()=>{try{const w=frame?.contentWindow;return typeof w?.showPage==='function'&&w.document.documentElement.hasAttribute('data-carrot-bootstrapped')?w:null;}catch{return null;}};
  function prepare(w){
    const d=w.document;
    Object.assign(d.body.dataset,{cockpitPanel:'vision',cockpitLive:'true',cockpitFraming:'crop',cabLive:'true'});
    const css=d.createElement('link');css.rel='stylesheet';css.href='/css/cockpit-embedded.css';d.head.append(css);
    const style=d.createElement('style');style.textContent=HIDE;d.head.append(style);
    w.showPage('carrot',false,null,true);
    w.CarrotVisionRaw?.syncDataActivity?.();w.CarrotVisionRaw?.markHudDirty?.();w.dispatchEvent(new w.Event('carrot:cockpitframing'));
    ready=true;
  }
  async function look(){
    const w=page(),at=now();
    if(!w){if(at-began>BLANK){load();}return;}
    if(!ready){prepare(w);tried=-Infinity;}
    const vision=w.CarrotVisionState,options=w.CarrotCockpitLiveOptions;
    if(options){options.path=rainbow()?'rainbow':'default';options.turn=turn();options.route=route();}
    if(vision?.active){
      if(vision.controlState==='live'){began=at;say('live');return;}
      say(vision.controlState==='blocked'||vision.ownership?.blocked?'busy':'wait');
      // The session reconnects by itself. Begin again only when it got nowhere.
      if(at-began>STUCK){began=at;await w.CarrotVisionStop?.('cab camera restart');}
      return;
    }
    if(at-tried<2500)return;
    tried=at;
    const allowed=await w.CarrotVisionSyncAvailability?.();
    if(page()!==w)return;
    if(!allowed){say(w.CarrotVisionState?.environment?.carrotVisionEnabled===0?'off':'wait');return;}
    began=now();if(state!=='busy')say('wait');
    await w.CarrotVisionStart?.({cockpitLive:true});
  }
  // The arrows on the road have to follow the picture, not the slow look at the session
  let quick=null;
  function guide(){quick=target.setTimeout(guide,ROUTE);const options=page()?.CarrotCockpitLiveOptions;if(options&&state==='live')options.route=route();}
  async function tick(){
    const mine=frame;
    if(!busy){busy=true;try{await look();}catch{}finally{busy=false;}}
    if(frame&&frame===mine||frame&&!timer){target.clearTimeout(timer);timer=target.setTimeout(tick,EVERY);}
  }
  function load(){
    frame?.remove();ready=false;began=now();
    frame=doc.createElement('iframe');frame.title='前方實況影像';frame.tabIndex=-1;frame.style.visibility='hidden';frame.src='/?cockpit_embed=1';
    host.prepend(frame);
  }
  return {
    start(){
      if(frame)return;
      target.clearTimeout(leaving);state='';
      if(kept){frame=kept;kept=null;frame.style.display='';began=now();tried=-Infinity;}else load();
      say('wait');guide();timer=target.setTimeout(tick,EVERY);},
    /** keep: the page stays loaded for a minute, without a picture, for somebody who comes back. */
    stop(keep=false){
      target.clearTimeout(leaving);if(!keep){kept?.remove();kept=null;}
      target.clearTimeout(timer);timer=null;target.clearTimeout(quick);quick=null;
      const w=page(),old=frame;frame=null;state='';
      try{if(w?.CarrotVisionState?.active)void w.CarrotVisionStop?.('cab camera closed');}catch{}
      if(keep&&old&&ready){
        kept?.remove();kept=old;kept.style.visibility='hidden';kept.style.display='none';
        leaving=target.setTimeout(()=>{kept?.remove();kept=null;},KEPT);
      }else old?.remove();
    },
    retry(){tried=-Infinity;},
    get state(){return state;},
  };
}

const FULL=140; // km/h at the end of the arc
/** What the instrument of the live picture shows besides the numbers. Without a fresh report nothing counts as active. */
export function liveCluster(speed,control){
  const lat=control?.latActive===true,long=control?.longActive===true;
  return {part:Number.isFinite(speed)?Math.round(Math.max(0,Math.min(1,speed/FULL))*1000)/10:0,active:lat||long,
    text:lat&&long?'轉向與車速控制中':lat?'轉向控制中':long?'車速控制中':control?'未啟用':''};
}
