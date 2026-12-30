import {createParkInteraction} from './park_interaction.js';
import {createTunnelMotion} from './tunnel.js';
import {createParkedTransition,bindParkedPanel} from './parked_view.js';
import {sceneCamera,sceneProjection} from './scene_camera.js';
import {createRearFraming} from './rear_framing.js';
import {createSteadyTracks,fading} from './steady_tracks.js';
import {drivingSurface} from './showroom.js';
import {createLaneChangePath} from '../drive/contents/vision/lane_change_path.js';
import {pathChevrons,roadColors} from '../drive/contents/vision/hud/road_scene_style.js';
import {drawSignal,signalSlots} from '../drive/contents/vision/hud/traffic_signal.js';
import {drawSceneObject} from '../drive/contents/vision/hud/driving_scene.js';
import {drawCockpitVehicle} from './vehicle.js';
import {displayed} from './spacing.js';

// Keep the view fixed while cars pass. Positive x is forward and positive y is right.
export function clusterProjection(width, height, zoom=1) {
  const metresToPx=Math.min(width*.066,height*.14)*zoom;
  return (x,y,z=0)=>{
    const depth=x>=0 ? 1/(1+x/19) : 1;
    const ground=x>=0 ? .57-.36*(1-depth) : .57+.40*(-x)/(8-x);
    return [width*.5+y*metresToPx*depth,height*(.57+(ground-.57)*zoom)-z*metresToPx*.58*depth];
  };
}

function polygon(ctx, points, color) {
  ctx.beginPath();
  points.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
  ctx.closePath();
  ctx.fillStyle=color;
  ctx.fill();
}

function marker(ctx,project,x,y,night) {
  const face=(vertices,color)=>polygon(ctx,vertices.map(([d,r,h])=>project(x+d,y+r,h)),color);
  face([[1.5,-.78,1],[1.5,.78,1],[-1.5,.78,1],[-1.5,-.78,1]],night?'#b7c6d1':'#eef3f5');
  const side=y>0?-.78:.78;
  face([[1.5,side,1],[-1.5,side,1],[-1.5,side,0],[1.5,side,0]],'#728595');
  face([[-1.5,-.78,1],[-1.5,.78,1],[-1.5,.78,0],[-1.5,-.78,0]],night?'#8796a3':'#a3b3bd');
}

export function drawKiaCluster(canvas, traffic, model, car, skin, lamps, night, step=null, view=null, path=null, signals=[]) {
  const w=canvas.clientWidth,h=canvas.clientHeight;
  if(!w||!h)return;
  const scale=Math.min(globalThis.devicePixelRatio||1,1.5);
  if(canvas.width!==Math.round(w*scale)||canvas.height!==Math.round(h*scale)){
    canvas.width=Math.round(w*scale);
    canvas.height=Math.round(h*scale);
  }
  const ctx=canvas.getContext('2d');
  if(!ctx)return;
  ctx.setTransform(scale,0,0,scale,0,0);
  ctx.clearRect(0,0,w,h);
  const project=clusterProjection(w,h*(1-(view?.bottomFraction||0)),view?.driveZoom);
  if(step){
    ctx.save();
    ctx.globalAlpha=1-step.fade;
  }
  (model?.laneLines||[]).forEach((line,index)=>{
    if(!(model.laneLineProbs?.[index]>=.5))return;
    ctx.strokeStyle=night?'#b4c4cd':'#81929c';
    ctx.lineWidth=Math.max(1,w/450);
    ctx.beginPath();
    let connected=false;
    for(let i=0;i<line.x.length;i++){
      const d=line.x[i],y=line.y[i];
      if(!Number.isFinite(d)||!Number.isFinite(y)||d<0||d>110){connected=false;continue;}
      const point=project(d-1.52,y);
      if(connected)ctx.lineTo(...point);else ctx.moveTo(...point);
      connected=true;
    }
    ctx.stroke();
  });
  if(Number.isFinite(path?.laneChangeFrame)){
    const colors=roadColors(night);
    for(let i=1;i<path.x.length;i++){
      const a=path.x[i-1],b=path.x[i];
      if(a<0||b>100||b<=a)continue;
      polygon(ctx,[project(a,path.y[i-1]-.83),project(a,path.y[i-1]+.83),
        project(b,path.y[i]+.83),project(b,path.y[i]-.83)], colors.path);
    }
    const arrows=pathChevrons(path);
    for(let i=0;i<arrows.length;i+=9)polygon(ctx,[i,i+3,i+6].map(j=>project(arrows[j],arrows[j+1])),colors.chevron);
  }
  for(const slot of signalSlots(signals,w,h))drawSignal(ctx,slot);
  function drawTarget(target){
    const t=displayed(target,{ego:skin?.scale?.[0]||1});
    if(t.kind==='unknown'&&!t.nativeVehicleMarker)marker(ctx,project,t.x,t.y,night);
    else drawSceneObject(ctx,project,t,{night,labels:false});
  }
  for(const t of traffic)if(t.x>=0)drawTarget(t);
  if(step){
    ctx.restore();
    const orbit=sceneProjection(w,h,{...view,roadOverview:true,skinScale:skin?.scale});
    const blend=(x,y,z)=>{
      const a=project(x,y,z),b=orbit(x,y,z);
      return b?a.map((v,i)=>v+(b[i]-v)*step.orbit):a;
    };
    blend.view=orbit.view;
    drawCockpitVehicle(ctx,blend,{skin,lamps});
    ctx.save();
    ctx.globalAlpha=1-step.fade;
  }else drawCockpitVehicle(ctx,project,{skin,lamps});
  for(const t of traffic)if(t.x<0)drawTarget(t);
  for(const [sign,active] of [[-1,car?.leftBlindspot],[1,car?.rightBlindspot]]){
    if(active!==true)continue;
    const [cx,cy]=project(-1.6,sign*.7);
    const unit=Math.min(w*.025,h*.047);
    ctx.strokeStyle='#ff403d';
    ctx.lineWidth=unit*.24;
    for(const radius of [1,1.55,2.1]){
      const angle=sign<0?Math.PI:0;
      ctx.beginPath();
      ctx.arc(cx,cy,unit*radius,angle-.65,angle+.65);
      ctx.stroke();
    }
  }
  if(step)ctx.restore();
}


// Source geometry and classes have already been computed by the device.
// This renderer only consumes the active cockpit subscription and planner feed.
export function createKiaRenderer(doc){
  const displayPath=createLaneChangePath();
  const root=doc.getElementById('kiaCluster'),flat=doc.getElementById('kiaRoad');
  const win=doc.defaultView,transition=createParkedTransition();
  const rearFraming=createRearFraming(),tunnelMotion=createTunnelMotion(),steadyTracks=createSteadyTracks();
  const interaction=createParkInteraction(root,()=>win.performance.now(),schedule);
  const panel=bindParkedPanel(doc,root,interaction);
  const reduced=win.matchMedia?.('(prefers-reduced-motion: reduce)');
  const motion=doc.getElementById('parkMotion');
  const motionKey='carrot_cockpit_park_motion';
  try{
    const value=win.localStorage.getItem(motionKey);
    if(value==='orbit'||value==='still')motion.value=value;
  }catch{}
  motion.addEventListener('change',()=>{
    try{win.localStorage.setItem(motionKey,motion.value);}catch{}
  });
  let owner=null,scene=null,animation=null,sample=null,start=null,soon=null;
  function schedule(){
    if(sample&&animation===null)animation=win.requestAnimationFrame(paint);
  }
  function pause(){
    if(!sample)return;
    if(animation!==null)win.cancelAnimationFrame(animation);
    if(soon!==null)win.clearTimeout(soon);
    soon=null;
    animation=sample=start=null;
    transition.reset();interaction.clear();
    panel(null,null);
    scene?.pause();
  }
  function releaseScene(){pause();scene?.destroy();owner=scene=null;}
  function destroy(){releaseScene();interaction.destroy();}
  function paint(){
    animation=null;
    if(!sample||!root.clientWidth||!root.clientHeight||doc.hidden){pause();return;}
    const {model,car,skin,lamps,night,stamp}=sample;
    const instant=motion.value==='still'||(motion.value!=='orbit'&&!!reduced?.matches);
    const time=win.performance.now(),traffic=steadyTracks(sample.traffic,time);
    const step=transition.update(car,stamp,time,instant);
    const clusterMesh=scene?drivingSurface(doc,skin.id):null;
    const pose=interaction.sample(step,skin.id,clusterMesh&&root.dataset.backend==='webgl2',instant,time);
    panel(step,skin,car);
    const scale=Math.min(Math.max(win.devicePixelRatio||1,1.25),1.75,1920/root.clientWidth,1080/root.clientHeight);
    const w=Math.round(root.clientWidth*scale),h=Math.round(root.clientHeight*scale);
    const view={distance:7.2,pitch:25,driveZoom:interaction.driveZoom,rearPoints:rearFraming(traffic,time)};
    // Account for Live View in both the split and expanded layouts. A short
    // display can lose almost a third of the scene to this bottom button.
    const live=doc.getElementById('ccLive');
    if(live?.offsetHeight){
      const overlap=root.getBoundingClientRect().bottom-live.getBoundingClientRect().top;
      view.bottomFraction=Math.min(.4,Math.max(0,overlap/root.clientHeight-.09));
    }
    if(step){
      start??=sceneCamera(w,h,{...view,skinScale:skin.scale,roadOverview:true});
      if(step.returning)start=sceneCamera(w,h,{...view,skinScale:skin.scale,roadOverview:true});
      view.parkStart=start;
      view.parkYaw=pose.yaw;
      view.parkPitch=16+55*(pose.parts.driver||0);
      view.parkZoom=pose.zoom;
      view.parkOrbit=step.orbit;
    }else start=null;
    const clear=step?.fade===1;
    const data={cluster:true,model:clear?null:model,tracks:clear?[]:traffic,
      clusterMesh,parts:pose?.parts,parkFade:step?.fade||0};
    data.displayPath=displayPath(data.model);
    data.signals=clear?[]:sample.signals;
    const tunnel=tunnelMotion(sample.light,car?.vEgo,time);
    data.tunnel=clear?null:tunnel;
    const egoMotion=!step&&car?{speed:car.vEgo,reverse:car.gearShifter==='reverse',steer:sample.steer}:{};
    const drawn=!!scene?.render(w,h,data,{night,skin,lamps,view,egoMotion});
    flat.hidden=drawn;
    root.dataset.backend=drawn?'webgl2':'canvas';
    if(!drawn)drawKiaCluster(flat,data.tracks,data.model,car,skin,lamps,night,step,view,data.displayPath,data.signals);
    if(step&&(!step.done||pose.moving))schedule();
    // The data comes ten times a second, twice as many pictures make a vehicle fade smoothly
    else if(!clear&&soon===null&&fading(traffic))soon=win.setTimeout(()=>{soon=null;schedule();},50);
  }
  function render(frame,traffic,model,car,skin,lamps,night,stamp,signals=[],steer=null,light=null){
    for(const [id,on] of [['kiaLeft',lamps.left],['kiaRight',lamps.right],['kiaBrake',lamps.brake]]){
      doc.getElementById(id).hidden=!on;
    }
    root.dataset.leftBlind=String(car?.leftBlindspot===true);
    root.dataset.rightBlind=String(car?.rightBlindspot===true);
    const factory=frame?.CarrotCreateDrivingScene3D;
    if(owner!==factory)releaseScene();
    if(!root.clientWidth||!root.clientHeight||doc.hidden){pause();return false;}
    if(factory && !scene){
      owner=factory;
      scene=factory(doc,frame,{localScene:true,onChange:schedule});
      scene.canvas.classList.add('kia-world');
      root.prepend(scene.canvas);
    }
    sample={traffic,model,car,skin,lamps,night,stamp,signals,steer,light};
    if(animation===null)paint();
  }
  // A backgrounded Android WebView may discard its drawing surface without
  // sending webglcontextlost. Recreate that surface on the next visible render.
  return {render,pause,suspend:releaseScene,destroy,resetDrive:interaction.resetDrive};
}
