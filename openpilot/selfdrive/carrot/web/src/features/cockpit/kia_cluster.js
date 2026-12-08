import {drawSceneObject} from '../drive/contents/vision/hud/driving_scene.js';
import {drawCockpitVehicle} from './vehicle.js';

// Keep the view fixed while cars pass. Positive x is forward and positive y is right.
export function clusterProjection(width, height) {
  const metresToPx=Math.min(width*.066,height*.14);
  return (x,y,z=0)=>{
    const depth=x>=0 ? 1/(1+x/19) : 1;
    const ground=x>=0 ? .57-.36*(1-depth) : .57+.40*(-x)/(8-x);
    return [width*.5+y*metresToPx*depth,height*ground-z*metresToPx*.58*depth];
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

export function drawKiaCluster(canvas, traffic, model, car, skin, lamps, night) {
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
  const project=clusterProjection(w,h);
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
  function drawTarget(t){
    if(t.kind==='unknown')marker(ctx,project,t.x,t.y,night);
    else drawSceneObject(ctx,project,t,{night,labels:false});
  }
  for(const t of traffic)if(t.x>=0)drawTarget(t);
  drawCockpitVehicle(ctx,project,{skin,lamps});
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
}
