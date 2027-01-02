// The active route as metres on the built map. Display only.
export const ROUTE_REACH=1600; // m drawn ahead

/** The part of the route from the place nearest to us. points: [north, east] metres. */
export function routeAhead(points,here,reach=ROUTE_REACH){
  if(!here||!Array.isArray(points)||points.length<2)return [];
  let best=null;
  for(let i=1;i<points.length;i++){
    const a=points[i-1],b=points[i],n=b[0]-a[0],e=b[1]-a[1],size=n*n+e*e;
    const t=size?Math.max(0,Math.min(1,((here[0]-a[0])*n+(here[1]-a[1])*e)/size)):0;
    const at=[a[0]+n*t,a[1]+e*t],gap=Math.hypot(at[0]-here[0],at[1]-here[1]);
    if(!best||gap<best.gap)best={gap,i,at,behind:t>0?a:null};
  }
  if(best.gap>400)return [];
  const out=[best.at];let length=0;
  // A little of the way already driven, so that it does not begin under the car
  const from=points[best.i-1],d=Math.hypot(best.at[0]-from[0],best.at[1]-from[1]);
  if(d>1){const k=Math.min(1,45/d);out.unshift([best.at[0]+(from[0]-best.at[0])*k,best.at[1]+(from[1]-best.at[1])*k]);}
  for(let i=best.i;i<points.length&&length<reach;i++){
    const last=out.at(-1),step=Math.hypot(points[i][0]-last[0],points[i][1]-last[1]);
    if(step<.5)continue;
    length+=step;out.push(points[i]);
  }
  return out.length>1?out:[];
}

/** The way through the next turn for a white arrow on the route: [north, east] metres. points: as from routeAhead, distance: m to the turn.
    The turn is taken where the route bends most near that distance. Empty without a bend. */
export function turnArrow(points,here,distance,{before=42,after=34}={}){
  if(!here||!Number.isFinite(distance)||distance<0||!(points?.length>2))return [];
  const at=[0];for(let i=1;i<points.length;i++)at.push(at[i-1]+Math.hypot(points[i][0]-points[i-1][0],points[i][1]-points[i-1][1]));
  const point=d=>{let i=1;while(i<at.length-1&&at[i]<d)i++;const k=Math.max(0,Math.min(1,(d-at[i-1])/(at[i]-at[i-1]||1)));return [points[i-1][0]+(points[i][0]-points[i-1][0])*k,points[i-1][1]+(points[i][1]-points[i-1][1])*k];};
  const course=(a,b)=>{const p=point(a),q=point(b);return Math.atan2(q[1]-p[1],q[0]-p[0]);},bend=d=>{const c=course(d,d+18)-course(d-18,d);return Math.abs(Math.atan2(Math.sin(c),Math.cos(c)));};
  let own=0,near=Infinity;points.forEach((p,i)=>{const d=Math.hypot(p[0]-here[0],p[1]-here[1]);if(d<near){near=d;own=at[i];}});
  let best=null,most=.3;const wanted=own+distance;
  for(let d=Math.max(own+1,wanted-30);d<=Math.min(at.at(-1)-20,wanted+30);d+=3){const b=bend(d);if(b>most){most=b;best=d;}}
  if(best===null)return [];
  const out=[];for(let d=Math.max(0,best-before);d<=Math.min(at.at(-1),best+after);d+=3)out.push(point(d));
  return out;
}

export function routeCoordinates(view){
  return (Array.isArray(view?.coordinates)?view.coordinates:[]).filter(p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&Math.abs(p[1])<=85&&Math.abs(p[0])<=180);
}

const SHORT=['左急轉','右急轉','靠左','靠右','左轉','右轉','直行','迴轉','圓環','左側出口','右側出口','抵達目的地'];
export function turnKind({modifier='',type=''}={}){
  if(type==='arrive')return 'end';
  if(['roundabout','rotary'].includes(type))return 'round';
  if(modifier==='uturn')return 'uturn';
  const side=modifier.includes('left')?'left':modifier.includes('right')?'right':'';
  if(!side)return 'straight';
  return modifier.startsWith('slight')||['fork','off ramp','on ramp','merge'].includes(type)?'slight-'+side:modifier.startsWith('sharp')?'sharp-'+side:side;
}
export const TURN_WORDS=Object.freeze({'sharp-left':SHORT[0],'sharp-right':SHORT[1],'slight-left':SHORT[2],'slight-right':SHORT[3],left:SHORT[4],right:SHORT[5],
  straight:SHORT[6],uturn:SHORT[7],round:SHORT[8],end:SHORT[11]});
export function distanceText(metres,metric=true){
  if(!Number.isFinite(metres))return '';
  if(!metric)return metres<161?Math.round(metres*3.28084/10)*10+' ft':(metres/1609.344).toFixed(1)+' mi';
  if(metres<1000)return (metres<50?Math.round(metres):Math.round(metres/10)*10)+' m';
  return (metres/1000).toFixed(metres<10000?1:0)+' 公里';
}
/** Arrival time, remaining minutes and distance. */
export function tripSummary(instruction,now=new Date(),metric=true){
  const s=instruction?.remaining_s,m=instruction?.remaining_m;
  if(!Number.isFinite(s)||!Number.isFinite(m)||s<0||m<0)return null;
  const at=new Date(now.getTime()+s*1000),minutes=Math.max(1,Math.round(s/60));
  return {arrival:String(at.getHours()).padStart(2,'0')+':'+String(at.getMinutes()).padStart(2,'0'),
    time:minutes<60?minutes+' 分':Math.floor(minutes/60)+' 時 '+minutes%60+' 分',distance:distanceText(m,metric)};
}
