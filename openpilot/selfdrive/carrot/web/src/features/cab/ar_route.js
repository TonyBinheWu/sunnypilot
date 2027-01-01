// The route as it lies on the road in front of the car, for the arrows on the live picture. Display only.
const LENGTH=170,STEP=2,HERE=8;              // m
const UNSURE=.7;                             // rad
const wrap=a=>Math.atan2(Math.sin(a),Math.cos(a)),clamp=(n,a,b)=>Math.max(a,Math.min(b,n));

/** The place on the route, only on a part that runs our way. points: [north, east] in metres. */
export function onRoute(points,{north,east,heading}){
  let best=null;
  for(let i=1;i<points.length;i++){
    const a=points[i-1],b=points[i],n=b[0]-a[0],e=b[1]-a[1],size=n*n+e*e;if(size<.01)continue;
    const t=clamp(((north-a[0])*n+(east-a[1])*e)/size,0,1),gap=Math.hypot(a[0]+n*t-north,a[1]+e*t-east),off=Math.abs(wrap(Math.atan2(e,n)-heading));
    const cost=gap+(off>1.75?1000:off>.9?15:0);
    if(!best||cost<best.cost)best={cost,gap,i,t};
  }
  return best&&best.gap<30&&best.cost<100?best:null;
}
/**
 * {x: [ahead], y: [to the right], turn} in metres from the car, or null. to: metres to the next turn.
 * turning: the steering wheel says that the car turns. Only then the angle between the car and the road is real; at low speed and after
 * parking the direction of the car is known within 10 or 20 degrees only, and would turn the whole route aside.
 * GPS does not know our lane, so the route begins under the car and only its shape and direction are taken from the map.
 */
export function arRoute(points,view,to=null,turning=true){
  if(!view||!Array.isArray(points)||points.length<2)return null;
  const at=onRoute(points,view);if(!at)return null;
  const a=points[at.i-1],b=points[at.i],line=[[a[0]+(b[0]-a[0])*at.t,a[1]+(b[1]-a[1])*at.t]];
  let length=0;
  for(let i=at.i;i<points.length&&length<LENGTH;i++){
    const last=line.at(-1),n=points[i][0]-last[0],e=points[i][1]-last[1],way=Math.hypot(n,e);
    if(way<.01)continue;
    const count=Math.ceil(way/STEP);for(let k=1;k<=count&&length+way*(k-1)/count<LENGTH;k++)line.push([last[0]+n*k/count,last[1]+e*k/count]);
    length+=way;
  }
  if(line.length<3)return null;
  // The direction of the road right here, not of the corner ahead
  let back=[a[0],a[1]],gone=Math.hypot(line[0][0]-a[0],line[0][1]-a[1]);
  for(let i=at.i-1;i>0&&gone<HERE;i--){const p=points[i-1];gone+=Math.hypot(back[0]-p[0],back[1]-p[1]);back=[p[0],p[1]];}
  const mark=gone>1?line[Math.min(line.length-1,1)]:line[Math.min(line.length-1,3)],from=gone>1?(gone>HERE?[line[0][0]+(back[0]-line[0][0])*HERE/gone,line[0][1]+(back[1]-line[0][1])*HERE/gone]:back):line[0];
  const road=Math.atan2(mark[1]-from[1],mark[0]-from[0]),off=wrap(view.heading-road);
  if(!turning&&Math.abs(off)>UNSURE)return null; // neither the road nor the direction can be trusted
  // A few degrees between the car and the road are the compass, not a turn
  const real=turning?Math.sign(off)*Math.max(0,Math.abs(off)-.07):0;
  const c=Math.cos(road+real),s=Math.sin(road+real),x=[],y=[],along=[0];
  for(let i=0;i<line.length;i++){
    const n=line[i][0]-line[0][0],e=line[i][1]-line[0][1];x.push(n*c+e*s);y.push(e*c-n*s);
    if(i)along.push(along[i-1]+Math.hypot(line[i][0]-line[i-1][0],line[i][1]-line[i-1][1]));
  }
  return {x,y,along,turn:Number.isFinite(to)&&to>=0&&to<=along.at(-1)?to:null};
}

const EXITS=['off ramp','fork'],EXIT=2000,SAME=200; // m: how far ahead an exit is announced, and how far the map and the route may differ on it
/**
 * What the plate over the next turn says, or null: {side, name, exit, lanes}. hint: the next exit that the map knows, from roadHint().
 * It is often an exit before ours, so its name and lanes count only where the route leaves too. lanes: '0' goes on, '1' out to our side.
 */
export function routeSign(step,distance,hint=null,words=[]){
  const side=/left$/.test(step?.modifier||'')?'left':/right$/.test(step?.modifier||'')?'right':'';
  if(!side||!Number.isFinite(distance)||distance<0)return null;
  const exit=EXITS.includes(step.type),ours=exit&&hint?.kind==='exit'&&Math.abs(hint.distance-distance)<Math.max(SAME,distance*.12)?hint:null;
  const text=typeof step.text==='string'&&!words.includes(step.text)?step.text:'',out=side==='left'?'2':'1';
  const lanes=ours?.lanes?.includes(out)?[...ours.lanes].map(l=>l===out?'1':'0').join(''):'';
  return {side,exit,name:(ours?.name||text).slice(0,14),lanes};
}
/** Whether the plate is shown this far away. Exits are announced early, a corner only when it can be told from the others. */
export const signShown=(sign,distance,speed)=>!!sign&&distance<=(sign.exit?EXIT:Math.max(150,speed*11));
/** Which lanes to take, in words for tr(). */
export function laneWords(sign){
  if(!sign?.lanes)return '';
  const many=[...sign.lanes].filter(l=>l==='1').length>1;
  return sign.side==='left'?many?'走左側車道':'走最左側':many?'走右側車道':'走最右側';
}
