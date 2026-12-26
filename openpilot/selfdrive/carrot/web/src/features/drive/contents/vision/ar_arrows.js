// Arrows of the route on the road and a sign over the next turn, drawn with the camera's own projection.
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

/** route: {x,y,along,turn,side}. geometry: projection and drawing of the live picture. */
export function drawArRoute(geometry,transform,route,path,zOffset,height,onColors=false){
  if(!route||typeof geometry.projectPoint!=='function')return false;
  const z=x=>geometry.samplePathZ(path,Math.max(0,x))+zOffset,spot=(x,y,up=0)=>x>2.5?geometry.projectPoint(transform,x,y,z(x)-up):null;
  const places=arrowPlaces(route,x=>geometry.samplePathY(path,x));let drawn=0;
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
    if(foot&&top&&wide){
      const r=Math.max(height*.03,Math.min(height*.085,Math.abs(wide.x-foot.x)*1.5)),cy=Math.min(top.y,foot.y-r*1.4);
      geometry.drawPolygon([{x:foot.x-r*.06,y:foot.y},{x:foot.x+r*.06,y:foot.y},{x:foot.x+r*.06,y:cy},{x:foot.x-r*.06,y:cy}],'rgba(255,255,255,.8)','',0);
      geometry.drawPolygon(geometry.circlePolygon(foot.x,cy,r,28),'rgba(21,73,127,.95)','rgba(255,255,255,.95)',Math.max(2,r*.09));
      geometry.drawPolygon(SIGN[route.side].map(([u,v])=>({x:foot.x+u*r*1.05,y:cy+v*r*1.05})),'rgba(255,255,255,.98)','',0);
      drawn++;
    }
  }
  return drawn>0;
}
