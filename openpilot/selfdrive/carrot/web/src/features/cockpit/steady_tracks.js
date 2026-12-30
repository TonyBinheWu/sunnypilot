// Presentation only: vehicles glide between two measurements and neither flash nor change places. Nothing measured is altered.
// The camera's results come five times a second and without a lasting number, the radar's ten to twenty times.
// Same times and steps as on the C3X and C4 (ui/onroad/scene_steady.py): fade in, move on for a moment without a measurement, fade out.
export const HOLD=900,FADE_IN=.25,FADE_OUT=.35; // ms, s and s
const KIND=800,SURE=200;             // ms: another class outweighs this one, something further away exists before it is shown
const GLIDE=.14,TURN=.3,AHEAD=300;   // s, s and ms that a measurement is moved on with its own speed
const CLOSE=15;                      // m, whatever is this near is shown at once
const LIGHT_HOLD=450;                // ms, traffic lights do not fade
const bodies=new Set(['car','van','bus','truck','vehicle','unknown']),riders=new Set(['motorcycle','bicycle','person']);
const alike=(a,b)=>a===b||bodies.has(a)&&bodies.has(b)||a==='unknown'||b==='unknown'||riders.has(a)&&riders.has(b);
const measured=o=>/^(?:radar|frontRadar|corner\d+|handover):/.test(String(o.id));
const light=o=>o.kind==='traffic light';
const turn=a=>Math.atan2(Math.sin(a),Math.cos(a));
const limited=(v,n)=>Math.max(-n,Math.min(n,v));

export function createSteadyTracks(){
  let held=[],last=null,number=0,first=true;
  function pairs(tracks){
    const out=[];
    held.forEach((h,i)=>tracks.forEach((o,j)=>{
      if(light(h.obs)!==light(o)||!alike(h.obs.kind,o.kind))return;
      const same=measured(o)&&o.id===h.obs.id,reach=same?2:1;
      const miss=Math.hypot((o.x-h.mx)/(2+.1*Math.abs(o.x)),(o.y-h.my)/(1.1+.02*Math.abs(o.x)))/reach;
      if(miss<1)out.push([miss-(same?1:0),i,j]);
    }));
    return out.sort((a,b)=>a[0]-b[0]);
  }
  function take(h,o,now){
    if(o.x!==h.rx||o.y!==h.ry){
      const gone=(now-h.at)/1000;
      if(gone>.03){
        const k=Math.min(1,gone/.4);
        h.vx+=k*(limited((o.x-h.rx)/gone,45)-h.vx);h.vy+=k*(limited((o.y-h.ry)/gone,4)-h.vy);
      }
      h.rx=o.x;h.ry=o.y;h.at=now;
    }
    // Pictures in which a car looks like a truck do not exchange it until they outweigh the others.
    const passed=Math.min(200,now-h.seen);
    if(h.kind==='unknown'){h.kind=o.kind;h.doubt=0;}
    else if(o.kind===h.kind)h.doubt=Math.max(0,h.doubt-passed);
    else if(o.kind!=='unknown'){
      h.doubt=o.kind===h.other?h.doubt+passed:passed;h.other=o.kind;
      if(h.doubt>=KIND){h.kind=o.kind;h.doubt=0;}
    }
    h.obs=o;h.seen=now;
  }
  return function steady(tracks,now){
    let dt=last===null?0:(now-last)/1000;last=now;
    const start=!(dt>=0&&dt<1.5)||first;first=false;
    if(start){held=[];dt=0;}
    const used=new Set(),taken=new Set();
    for(const h of held){const age=Math.min(AHEAD,now-h.at)/1000;h.mx=h.rx+h.vx*age;h.my=h.ry+h.vy*age;}
    for(const [,i,j] of pairs(tracks))if(!taken.has(i)&&!used.has(j)){taken.add(i);used.add(j);take(held[i],tracks[j],now);}
    // The same vehicle reported by another sensor, some way off: it takes the place of the one that was just lost
    tracks.forEach((o,j)=>{
      if(used.has(j)||light(o))return;
      let near=1,found=-1;
      held.forEach((h,i)=>{
        if(taken.has(i)||light(h.obs)||!(h.opacity>0)||!alike(h.kind,o.kind))return;
        const miss=Math.hypot((o.x-h.x)/(4+.1*Math.abs(o.x)),(o.y-h.y)/2);
        if(miss<near){near=miss;found=i;}
      });
      if(found<0)return;
      const h=held[found];taken.add(found);used.add(j);
      h.rx=o.x;h.ry=o.y;h.at=now; // glide there, this step is no speed
      take(h,o,now);
    });
    tracks.forEach((o,j)=>{
      if(used.has(j)||!Number.isFinite(o.x)||!Number.isFinite(o.y))return;
      number=number%99999+1;
      held.push({key:'steady:'+number,obs:o,kind:o.kind,other:null,doubt:0,rx:o.x,ry:o.y,mx:o.x,my:o.y,vx:0,vy:0,x:o.x,y:o.y,heading:o.heading,at:now,seen:now,first:now,opacity:0});
    });
    const present=held.filter(h=>h.seen===now),kept=[],out=[];
    const k=1-Math.exp(-dt/GLIDE),r=1-Math.exp(-dt/TURN);
    for(const h of held){
      const gone=now-h.seen,signal=light(h.obs),hold=signal?LIGHT_HOLD:HOLD;
      // Its successor under another number is there already
      if(gone>0&&present.some(o=>light(o.obs)===signal&&alike(o.kind,h.kind)&&Math.abs(o.x-h.x)<3&&Math.abs(o.y-h.y)<1.4))continue;
      const visible=gone<hold&&(signal||h.seen-h.first>=SURE||Math.abs(h.rx)<CLOSE);
      if(signal||start)h.opacity=visible?1:0;
      else h.opacity=visible?Math.min(1,h.opacity+dt/FADE_IN):Math.max(0,h.opacity-dt/FADE_OUT);
      if(gone>=hold&&h.opacity<=0)continue;
      kept.push(h);
      const age=Math.min(AHEAD,now-h.at)/1000,x=h.rx+h.vx*age,y=h.ry+h.vy*age;
      h.x+=h.vx*dt;h.y+=h.vy*dt;h.x+=(x-h.x)*k;h.y+=(y-h.y)*k;
      if(Number.isFinite(h.obs.heading))h.heading=Number.isFinite(h.heading)?turn(h.heading+turn(h.obs.heading-h.heading)*r):h.obs.heading;
      if(!(h.opacity>0))continue;
      const shown={...h.obs,id:h.key,trackingId:h.key,sourceId:h.obs.id,kind:h.kind,x:h.x,y:h.y};
      if(!signal)shown.opacity=h.opacity;
      if(gone>0)shown.lost=true; // shown without a measurement
      if(Number.isFinite(h.heading))shown.heading=h.heading;
      out.push(shown);
    }
    held=kept;
    return out.sort((a,b)=>b.x-a.x);
  };
}
/** Something is on its way in or out, a picture soon keeps that smooth. */
export const fading=tracks=>tracks.some(o=>o.opacity<1);
