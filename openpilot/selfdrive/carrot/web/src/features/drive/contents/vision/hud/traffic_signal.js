// A depthless observation belongs in the HUD, never on the road surface.
export const lampPaint = {red:'#ff414a',yellow:'#ffcf36',green:'#39ed99'};
const lampIndex = {red:0,yellow:1,green:2};

export function signalModel({horizontal=false,color,fraction}={}) {
  const known = Object.hasOwn(lampIndex,color);
  const index = known ? (Number.isFinite(fraction) && fraction>=0 && fraction<=1 ?
    Math.min(2,Math.floor(fraction*3)) : lampIndex[color]) : -1;
  return {kind:'traffic light', horizontal:horizontal===true, color:known?color:'unknown', index};
}

export function signalIndicators(intent, imageHeads=[]) {
  const rows=(intent?.signalHeads||[]).filter(r=>Array.isArray(r) && r.length>=6 && typeof r[3]==='boolean');
  const world=rows.filter(r=>Number.isFinite(r[0]));
  const directions=rows.filter(r=>r[0]==='image'||r[0]==='bearing'||r[0]==='hud');
  if(directions.length || world.length)return directions.slice(0,6).map(([ref,x,,horizontal,color,fraction])=>{
    const offset=ref==='bearing'?x:ref==='image'?x-.5:0;
    return {...signalModel({horizontal,color,fraction}),offset:Number.isFinite(offset)?Math.max(-.36,Math.min(.36,offset)):0};
  });
  if(imageHeads.length)return imageHeads.slice(0,6).map(head=>{
    const lamps=head.signalState||[];
    return signalModel({color:lamps.length===1?lamps[0].color:null});
  });
  if(!Array.isArray(intent?.signalHint))return [];
  const [horizontal,color,fraction]=intent.signalHint;
  return [signalModel({horizontal,color,fraction})];
}

export function signalSlots(signals,width,height) {
  const size=Math.min(height*.079,width/(signals.length*2+1));
  const ordered=[...signals].sort((a,b)=>(a.offset||0)-(b.offset||0));
  const spacing=size*1.86;
  const available=Math.max(0,width-spacing*ordered.length);
  return ordered.map((signal,i)=>({...signal,size,
    x:width*.5+(signal.offset||0)*available*.66+(i-(ordered.length-1)/2)*spacing,y:height*.175}));
}

export function drawSignal(ctx,{x,y,size,horizontal,index,color}) {
  ctx.save();
  ctx.translate(x,y);
  if(horizontal)ctx.rotate(-Math.PI/2);
  ctx.scale(size,size);
  ctx.fillStyle='#778ca2';ctx.fillRect(-.316,-.81,.632,1.62);
  ctx.fillStyle='#152131';ctx.fillRect(-.284,-.775,.568,1.55);
  for(let i=0;i<3;i++){
    const lit=i===index;
    ctx.fillStyle=lit?lampPaint[color]:'#435567';
    ctx.shadowColor=ctx.fillStyle;ctx.shadowBlur=lit?size*.23:0;
    ctx.beginPath();ctx.arc(0,(i-1)*.5,.198,0,2*Math.PI);ctx.fill();
  }
  ctx.restore();
}
