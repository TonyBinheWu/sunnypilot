// Arrows of the route at the next turn and a plate with its name, drawn with the camera's own projection.
const GAP=9,FIRST=10,REACH=130,NEAR=12,FAR=40; // m
const lerp=(list,along,s)=>{let i=1;while(i<along.length-1&&along[i]<s)i++;const t=Math.max(0,Math.min(1,(s-along[i-1])/Math.max(.001,along[i]-along[i-1])));return list[i-1]+(list[i]-list[i-1])*t;};

/** Places of the arrows: {x, y, angle, s}. Close to the car the planned path of the model is more exact than the map. */
export function arrowPlaces(route,pathY,shift=0){
  const end=Math.min(REACH,route.along.at(-1)-3),out=[];
  const at=s=>{
    const x=lerp(route.x,route.along,s),y=lerp(route.y,route.along,s),own=x>0?pathY(x):null,k=Math.max(0,Math.min(1,(s-NEAR)/(FAR-NEAR)));
    return [x,Number.isFinite(own)&&Math.abs(own-y)<6?own*(1-k)+y*k:y];
  };
  for(let s=FIRST-shift%GAP;s<end;s+=GAP){
    if(s<5)continue;
    const [x,y]=at(s),[ax,ay]=at(Math.max(0,s-1.5)),[bx,by]=at(s+1.5);
    out.push({x,y,angle:Math.atan2(by-ay,bx-ax),s});
  }
  return out;
}

const SHAPE=[[-2,-1.3],[-.4,-1.3],[2,0],[-.4,1.3],[-2,1.3],[.4,0]]; // m, along and across
const SIGN={right:[[-.42,.5],[-.42,-.12],[-.2,-.36],[.12,-.36],[.12,-.62],[.58,-.2],[.12,.22],[.12,-.06],[-.1,-.06],[-.1,.5]]};
SIGN.left=SIGN.right.map(([x,y])=>[-x,y]);

const STANDS=6,APART=6,AHEAD=110,ASIDE=14,HIGH=7; // arrows, m between them. Where the plate of a turn stands that is still too far to be seen

/** Standing arrows from the turn on into the other road: {x, y}. A ramp begins beside lanes that GPS cannot tell apart, so there they are a row to its side. */
export function standingPlaces(route){
  const out=[];if(route.turn===null||route.turn===undefined)return out;
  if(route.sign?.exit){
    const way=route.side==='left'?-1:1,x=Math.max(8,lerp(route.x,route.along,route.turn));
    for(let i=0;i<STANDS-1;i++)out.push({x,y:way*(5.5+i*3.2),s:route.turn});
    return out;
  }
  for(let s=route.turn+2;s<route.along.at(-1)-1&&out.length<STANDS;s+=APART)out.push({x:lerp(route.x,route.along,s),y:lerp(route.y,route.along,s),s});
  return out;
}
let shownAt=-Infinity,shown=null;
/** The part of the picture that is on the screen, the rest is cut off. */
function onScreen(context,height){
  const now=globalThis.performance?.now?.()??0;
  if(now-shownAt>500||!shown){
    shownAt=now;const r=context.canvas?.getBoundingClientRect?.(),w=globalThis.innerWidth,h=globalThis.innerHeight;
    shown=r?.width>0&&r.height>0&&w>0&&h>0?{wide:r.width/r.height,left:Math.max(0,-r.left/r.width),right:Math.min(1,(w-r.left)/r.width),top:Math.max(0,-r.top/r.height),bottom:Math.min(1,(h-r.top)/r.height)}:{wide:16/9,left:0,right:1,top:0,bottom:1};
  }
  const width=height*shown.wide;
  return {left:shown.left*width,right:shown.right*width,top:shown.top*height,bottom:shown.bottom*height};
}
/** The plate: name, distance and arrow, with a line to the place it means. It leaves the corner to the card of the turn and the middle to the road. */
function drawPlate(context,geometry,sign,side,foot,from,height){
  const see=onScreen(context,height),tall=see.bottom-see.top,size=Math.max(11,Math.min(tall*.046,(see.right-see.left)*.05)),pad=size*.7;
  context.save();context.textBaseline='middle';context.textAlign='left';
  context.font=`700 ${size}px system-ui,sans-serif`;const a=sign.name?context.measureText(sign.name).width:0;
  context.font=`500 ${size*(sign.name?.74:1)}px system-ui,sans-serif`;const b=context.measureText(sign.far).width;
  const w=Math.max(a,b)+pad*2+size*2,h=size*(sign.name?2.55:1.9),half=w/2;
  // On a wide screen the card of the turn is in the upper left corner, on a tall one it is above
  const wide=see.right-see.left>tall,clear=see.left+(side==='left'&&wide?(see.right-see.left)*.37:0);
  const middle=(see.left+see.right)/2,x=Math.max(clear+half+pad,Math.min(see.right-half-pad,side==='left'?Math.min(foot.x,middle-half*.4):Math.max(foot.x,middle+half*.4)));
  const y=Math.max(see.top+tall*(wide?.2:.3),Math.min(from.y-h*.9,see.top+tall*.5));
  context.strokeStyle='rgba(191,230,255,.85)';context.lineWidth=Math.max(1.5,size*.09);context.beginPath();context.moveTo(x,y+h/2);context.lineTo(from.x,from.y);context.stroke();
  context.beginPath();context.roundRect(x-half,y-h/2,w,h,size*.45);context.fillStyle='rgba(21,73,127,.95)';context.fill();context.strokeStyle='rgba(255,255,255,.95)';context.stroke();
  context.fillStyle='#fff';
  if(sign.name){context.font=`700 ${size}px system-ui,sans-serif`;context.fillText(sign.name,x-half+pad,y-h*.19);context.font=`500 ${size*.74}px system-ui,sans-serif`;context.fillStyle='#cfe6fa';context.fillText(sign.far,x-half+pad,y+h*.26);}
  else context.fillText(sign.far,x-half+pad,y);
  context.restore();
  geometry.drawPolygon(SIGN[side].map(([u,v])=>({x:x+half-pad-size*.7+u*size*1.15,y:y+v*size*1.15})),'rgba(255,255,255,.98)','',0);
}

/** route: {x,y,along,turn,side,sign}, or only {side,sign} while the turn is far away. geometry: projection and drawing of the live picture. */
export function drawArRoute(geometry,transform,route,path,zOffset,height,onColors=false,context=null){
  if(!route||typeof geometry.projectPoint!=='function')return false;
  const plate=route.sign?.far&&SIGN[route.side]&&typeof context?.roundRect==='function';
  if(!route.along){
    const at=plate&&geometry.projectPoint(transform,AHEAD,route.side==='left'?-ASIDE:ASIDE,geometry.samplePathZ(path,AHEAD)+zOffset);
    if(at)drawPlate(context,geometry,route.sign,route.side,at,at,height);
    return !!at;
  }
  const z=x=>geometry.samplePathZ(path,Math.max(0,x))+zOffset,spot=(x,y,up=0)=>x>2.5?geometry.projectPoint(transform,x,y,z(x)-up):null;
  let drawn=0;
  // Towards a turn they stand where it goes, over the other road. Nothing lies on our own lane that could be taken for the lane to use
  const turns=route.turn!==null&&SIGN[route.side],way=route.side==='left'?-1:1;
  if(turns)for(const p of standingPlaces(route).reverse()){
    const points=[[-.75,-1],[0,-1],[.75,0],[0,1],[-.75,1],[0,0]].map(([u,v])=>spot(p.x,p.y+way*u*.75,1-v*.75));
    if(points.some(q=>!q))continue;
    geometry.drawPolygon(points,onColors?'rgba(255,255,255,.95)':'rgba(53,182,255,.95)',onColors?'rgba(12,40,72,.95)':'rgba(234,248,255,.95)',p.x<40?2.4:1.6);drawn++;
  }
  const places=turns?[]:arrowPlaces(route,x=>geometry.samplePathY(path,x));
  for(const p of places.reverse()){ // far ones first
    const c=Math.cos(p.angle),s=Math.sin(p.angle),
      // Lying on a road that runs across the view an arrow would only be a line: there it stands
      points=Math.abs(s)>.45?SHAPE.map(([u,v])=>spot(p.x+u*c*.8,p.y+u*s*.8,1.5-v*.95)):SHAPE.map(([u,v])=>spot(p.x+u*c-v*s,p.y+u*s+v*c));
    if(points.some(q=>!q))continue;
    const alpha=Math.max(.25,.95-Math.max(0,p.s-50)/130);
    geometry.drawPolygon(points,onColors?`rgba(255,255,255,${alpha.toFixed(2)})`:`rgba(64,156,255,${alpha.toFixed(2)})`,onColors?`rgba(12,40,72,${alpha.toFixed(2)})`:`rgba(255,255,255,${alpha.toFixed(2)})`,p.s<40?2.4:1.4);drawn++;
  }
  if(route.turn!==null&&SIGN[route.side]){
    const x=lerp(route.x,route.along,route.turn),y=lerp(route.y,route.along,route.turn),foot=spot(x,y),top=spot(x,y,4.2),wide=spot(x,y+1);
    if(plate&&foot&&top){drawPlate(context,geometry,route.sign,route.side,foot,top,height);drawn++;}
    else if(foot&&top&&wide){
      const r=Math.max(height*.03,Math.min(height*.085,Math.abs(wide.x-foot.x)*1.5)),cy=Math.min(top.y,foot.y-r*1.4);
      geometry.drawPolygon([{x:foot.x-r*.06,y:foot.y},{x:foot.x+r*.06,y:foot.y},{x:foot.x+r*.06,y:cy},{x:foot.x-r*.06,y:cy}],'rgba(255,255,255,.8)','',0);
      geometry.drawPolygon(geometry.circlePolygon(foot.x,cy,r,28),'rgba(21,73,127,.95)','rgba(255,255,255,.95)',Math.max(2,r*.09));
      geometry.drawPolygon(SIGN[route.side].map(([u,v])=>({x:foot.x+u*r*1.05,y:cy+v*r*1.05})),'rgba(255,255,255,.98)','',0);
      drawn++;
    }
  }
  return drawn>0;
}
