// Presentation only: vehicles glide between two measurements and neither flash nor change places. Nothing measured is altered.
// The camera's results come five times a second and without a lasting number, the radar's ten to twenty times.
const HOLD=450,CONFIRM=250,KIND=600; // ms: kept without a measurement, seen before it is shown, before another kind is believed
const GLIDE=.14,TURN=.25,AHEAD=300;  // s, s and ms that a measurement is moved on with its own speed
const CLOSE=15;                      // m, whatever is this near is shown at once
const bodies=new Set(['car','van','bus','truck','vehicle','unknown']),riders=new Set(['motorcycle','bicycle','person']);
const alike=(a,b)=>a===b||bodies.has(a)&&bodies.has(b)||a==='unknown'||b==='unknown'||riders.has(a)&&riders.has(b);
const measured=o=>/^(?:radar|frontRadar|corner\d+|handover):/.test(String(o.id));
const turn=a=>Math.atan2(Math.sin(a),Math.cos(a));

export function createSteadyTracks(){
  let held=[],last=null,number=0;
  function pairs(tracks){
    const out=[];
    held.forEach((h,i)=>tracks.forEach((o,j)=>{
      if((h.obs.kind==='traffic light')!==(o.kind==='traffic light')||!alike(h.obs.kind,o.kind))return;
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
        const k=Math.min(1,gone/.4),limit=v=>Math.max(-45,Math.min(45,v));
        h.vx+=k*(limit((o.x-h.rx)/gone)-h.vx);h.vy+=k*(Math.max(-4,Math.min(4,(o.y-h.ry)/gone))-h.vy);
      }
      h.rx=o.x;h.ry=o.y;h.at=now;
    }
    // One picture in which a car looks like a truck does not exchange it.
    let kind=o.kind;
    if(kind!==h.kind&&h.kind!=='unknown'){
      if(h.other!==kind){h.other=kind;h.since=now;}
      if(kind==='unknown'||now-h.since<KIND)kind=h.kind;
    }else h.other=null;
    h.kind=kind;h.obs=o;h.seen=now;
  }
  return function steady(tracks,now){
    const dt=last===null?0:(now-last)/1000;last=now;
    if(!(dt>=0&&dt<1.5))held=[];
    const step=Math.min(Math.max(dt,0),.3),used=new Set(),taken=new Set();
    for(const h of held){const age=Math.min(AHEAD,now-h.at)/1000;h.mx=h.rx+h.vx*age;h.my=h.ry+h.vy*age;}
    for(const [,i,j] of pairs(tracks))if(!taken.has(i)&&!used.has(j)){taken.add(i);used.add(j);take(held[i],tracks[j],now);}
    tracks.forEach((o,j)=>{
      if(used.has(j)||!Number.isFinite(o.x)||!Number.isFinite(o.y))return;
      number=number%99999+1;
      held.push({key:'steady:'+number,obs:o,kind:o.kind,other:null,since:0,rx:o.x,ry:o.y,mx:o.x,my:o.y,vx:0,vy:0,x:o.x,y:o.y,heading:o.heading,at:now,seen:now,first:now});
    });
    const fresh=held.filter(h=>h.seen===now);
    held=held.filter(h=>h.seen===now||now-h.seen<HOLD&&
      // Its successor under another number is there already
      !fresh.some(o=>alike(o.kind,h.kind)&&Math.abs(o.mx-h.mx)<3&&Math.abs(o.my-h.my)<1.4));
    const k=1-Math.exp(-step/GLIDE),r=1-Math.exp(-step/TURN),out=[];
    for(const h of held){
      const age=Math.min(AHEAD,now-h.at)/1000,x=h.rx+h.vx*age,y=h.ry+h.vy*age;
      h.x+=h.vx*step;h.y+=h.vy*step;h.x+=(x-h.x)*k;h.y+=(y-h.y)*k;
      if(Number.isFinite(h.obs.heading))h.heading=Number.isFinite(h.heading)?turn(h.heading+turn(h.obs.heading-h.heading)*r):h.obs.heading;
      if(now-h.first<CONFIRM&&!measured(h.obs)&&!h.obs.rearRadar&&!(Math.abs(h.x)<CLOSE)&&h.obs.kind!=='traffic light')continue;
      const shown={...h.obs,id:h.key,trackingId:h.key,sourceId:h.obs.id,kind:h.kind,x:h.x,y:h.y};
      if(Number.isFinite(h.heading))shown.heading=h.heading;
      out.push(shown);
    }
    return out.sort((a,b)=>b.x-a.x);
  };
}
