import {FLIP} from './driving_intent.js';
// Presentation only: vehicles glide between two measurements and neither flash nor change places. Nothing measured is altered.
// The camera's results come five times a second and without a lasting number, the radar's ten to twenty times.
// Same times and steps as on the C3X and C4 (ui/onroad/scene_steady.py): fade in, move on for a moment without a measurement, fade out.
export const MEMORY=3500;              // ms that a vehicle is remembered behind another one
const KNOWN=1000,LOOK=300,HALF=.9,TAIL=-4.7; // ms measured before, ms to find it once the view is free, m half the width that hides, m to our rear bumper
export const HOLD=900,FADE_IN=.25,FADE_OUT=.35; // ms, s and s
const KIND=800,SURE=200;             // ms: another class outweighs this one, something further away exists before it is shown
const GLIDE=.24,TURN=.3,AHEAD=300;   // s, s and ms that a measurement is moved on with its own speed
const CLOSE=15;                      // m, whatever is this near is shown at once
const LIGHT_HOLD=450;                // ms, traffic lights do not fade
const bodies=new Set(['car','van','bus','truck','vehicle','unknown']),riders=new Set(['motorcycle','bicycle','person']);
const alike=(a,b)=>a===b||bodies.has(a)&&bodies.has(b)||a==='unknown'||b==='unknown'||riders.has(a)&&riders.has(b);
const measured=o=>/^(?:radar|frontRadar|corner\d+|handover):/.test(String(o.id));
const light=o=>o.kind==='traffic light';
// Every sensor and every reflection of a vehicle reports it somewhere else. Two bodies never overlap, so whatever lies within
// the body of a vehicle that is shown belongs to it.
const BODY={truck:8.2,bus:10.5,motorcycle:2,bicycle:2,person:.8},CAR=4.4,WIDE=1.3; // m from its near end that belong to it, half of the room to the side
const LANES=4.5,SIDEWAYS=1.8;       // m to the side up to which cars drive one behind the other, m between cars parked side by side beyond
const BESIDE=9,DOUBTED=600;         // m from a vehicle in the same lane in which another has to exist for longer before it is shown, ms
const REPEATED=150; // ms
const OTHER=1,ENDS=280,SETTLED=800;  // m that a measurement is off, ms until it counts, ms after which the speed is known
const CLASH=.2,NEARER=.4;           // s that two overlap before one goes, that a nearer end is seen before the vehicle is drawn there
const sourceOf=o=>o.kind==='unknown'?'radar':measured(o)||o.ranged===true?'both':'camera';
const fits=(h,o,source)=>alike(h.kind,o.kind)||source==='radar';
/** Within the body of a vehicle measured at h.rx: its near end ahead of us, about its middle behind us. */
function inside(h,x,y,source='radar',part=1){
  let length=BODY[h.kind]??CAR;const side=(bodies.has(h.kind)?WIDE:.7)+.008*Math.abs(x);
  if(source==='camera'&&!h.ranged&&Math.min(Math.abs(y),Math.abs(h.ry))>LANES)length=Math.min(length,SIDEWAYS); // one picture tells them apart
  const back=Math.min(length,CAR),d=x-h.rx;
  return d>-back*part&&d<(h.rx>0?length:back)*part&&Math.abs(y-h.ry)<side;
}
/** A radar without a class and an estimate of the camera that nothing else explains: they disagree about the range. */
const explains=(h,x,y)=>h.ranged&&h.alone&&Math.abs(x-h.rx)<3+.15*Math.abs(x)&&Math.abs(y-h.ry)<1.4+.02*Math.abs(x);
/** Pictures in which a car looks like a truck do not exchange it until they outweigh the others. */
/** rider: seen together with it. */
function vote(h,kind,passed,rider=false){
  if(kind==='unknown')return;
  if(h.kind==='unknown'){h.kind=kind;h.doubt=0;}
  else if(kind==='person'&&(h.kind==='motorcycle'||h.kind==='bicycle')&&(rider||h.went)){/* who sits on it */}
  else if(kind===h.kind)h.doubt=Math.max(0,h.doubt-passed);
  else{h.doubt=kind===h.other?h.doubt+passed:passed;h.other=kind;if(h.doubt>=(h.kind==='person'?KIND/2:KIND)){h.kind=kind;h.doubt=0;}}
}
const turn=a=>Math.atan2(Math.sin(a),Math.cos(a));
const QUIET=1,GOES=1.8,SPAN=1000,RESTS=.6,WENT=.3; // m/s over ground: stands, moves. ms that it is measured, s until it counts
const LINES=2,LINE_RANGE=45,AMBER_AFTER=3;      // m/s from which its way is shown, m, s ahead that a crossing vehicle is looked for
const limited=(v,n)=>Math.max(-n,Math.min(n,v));

/** Forward and right in m/s from the way of about a second, null before that is known. turn: ours in rad/s to the left. */
function overGround(h,now,dt,speed,turn){
  h.ox+=(speed+turn*h.ry)*dt;h.oy-=turn*(h.rx+3)*dt;
  if(h.at===now||!h.track.length||now-h.track.at(-1)[0]>=250)h.track.push([now,h.rx+h.ox,h.ry+h.oy]);
  while(now-h.track[0][0]>SPAN)h.track.shift();
  if(h.track.at(-1)[0]-h.track[0][0]<SPAN/2)return null;
  const n=Math.max(1,Math.floor(h.track.length/3)),mean=rows=>[0,1,2].map(i=>rows.reduce((s,r)=>s+r[i],0)/n);
  const a=mean(h.track.slice(0,n)),b=mean(h.track.slice(-n)),t=(b[0]-a[0])/1000;
  return t>0?[(b[1]-a[1])/t,(b[2]-a[2])/t]:null;
}
const eased=(value,goal,most)=>value+limited(goal-value,most);
/** Who stands at the side, where the others go, and whom we brake for or who crosses our way. */
function judge(h,now,dt,gone,{speed,turn=0,path=null,cause=null}){
  const known=gone<=0?overGround(h,now,dt,speed,turn):null;if(gone>0)h.track.length=0;
  const [x,y]=known||[0,0],pace=Math.hypot(x,y),blur=.01*Math.abs(h.x),found=path?.(h.x),at=Number.isFinite(found)?found:0;
  if(known){
    h.going=pace>GOES+blur?h.going+dt:0;if(h.going>=WENT)h.went=true;
    // Only while we move ourselves something parked differs from someone who waits at the light like us
    if(pace>QUIET+blur)h.rest=0;else if(speed>2)h.rest+=dt;
  }
  const stands=h.rest>=RESTS&&!h.went&&Math.abs(h.y-at)>1.6&&bodies.has(h.kind);
  h.still=eased(h.still,stands?1:0,dt/.4);
  let goes=h.went&&pace>LINES&&Math.abs(h.x)<LINE_RANGE&&h.kind!=='person';
  if(goes){
    h.way=Number.isFinite(h.heading)?h.heading:Math.abs(y)>.25*Math.abs(x)?Math.atan2(y,x):x>0?0:Math.PI;
    goes=!(Math.abs(h.y-at)<1.3&&Math.abs(h.way)<.35); // its way would lie on ours
  }
  h.line+=((goes?Math.max(2.5,Math.min(9,.8*pace)):0)-h.line)*(1-Math.exp(-dt/.3));
  let crosses=false;
  if(h.went&&h.x>0&&Math.abs(y)>1&&h.kind!=='person'){
    const t=(at-h.y)/y,ahead=h.x+x*Math.max(0,t);
    crosses=(t>=0&&t<AMBER_AFTER||Math.abs(h.y-at)<1.5)&&ahead>0&&ahead<Math.max(20,3.5*speed);
  }
  const caused=!!cause&&Math.abs(h.x-cause[0])<3&&Math.abs(h.y-cause[1])<1.5;
  h.mark+=Math.max(-dt/.4,Math.min(dt/.25,(crosses||caused?1:0)-h.mark));
}

/** Without a measurement it keeps its speed over ground, whatever we do meanwhile. */
function remember(h,now,dt,gone,ours){
  if(!ours||!Number.isFinite(ours.speed))return;
  const {speed,turn=0}=ours;
  if(gone>0&&h.pace!==null){
    h.vx+=h.pace-speed;[h.rx,h.ry]=[h.rx-turn*h.ry*dt,h.ry+turn*(h.rx+3)*dt];
    if(gone>AHEAD){const age=Math.min(AHEAD,now-h.at)/1000;h.rx+=h.vx*age;h.ry+=h.vy*age;h.at=now;
      if(h.seen-h.first<SETTLED)h.vx=h.vy=0;} // seen too briefly to know its speed: it must not run past us
  }
  h.pace=speed;
}
/** Whether one of the measured vehicles stands between it and us. */
function hidden(h,others){
  const ahead=h.rx>0,far=ahead?h.rx:TAIL-h.rx;if(far<=2)return false;
  const side=Math.atan2(h.ry,far);
  return others.some(p=>{
    const near=ahead?p.rx:TAIL-p.rx;
    return p!==h&&bodies.has(p.kind)&&near>1&&near<far-2&&Math.abs(side-Math.atan2(p.ry,near))<Math.atan2(HALF,near);
  });
}

const GAP=[-7,11],GAP_SIDE=[1.3,5.5],GAP_MEMORY=2500,REAR_MEMORY=2000,ASLEEP=4000; // m, m and ms beside us, ms behind us, ms that it is known without being shown
/** How long it is shown without a measurement, where nothing would tell that it has gone. */
function memory(h,others){
  if(hidden(h,others))return MEMORY;
  if(h.rx>GAP[0]&&h.rx<GAP[1]&&Math.abs(h.ry)>GAP_SIDE[0]&&Math.abs(h.ry)<GAP_SIDE[1])return GAP_MEMORY;
  return h.rx<=GAP[0]?REAR_MEMORY:0;
}

export function createSteadyTracks(){
  let held=[],last=null,number=0,first=true;
  function pairs(tracks,sources){
    const out=[];
    held.forEach((h,i)=>tracks.forEach((o,j)=>{
      const source=sources[j];
      if(light(h.obs)!==light(o)||h.out||!fits(h,o,source))return;
      const same=measured(o)&&o.id===h.obs.id,reach=same?2:1;
      const miss=Math.hypot((o.x-h.mx)/(2+.1*Math.abs(o.x)),(o.y-h.my)/(1.1+.02*Math.abs(o.x)))/reach;
      // The estimate of the camera does not move what a radar measures
      if(miss<1)out.push([miss-(same?1:0)+(source==='camera'&&h.ranged&&!light(o)?1:0),i,j]);
    }));
    return out.sort((a,b)=>a[0]-b[0]);
  }
  function take(h,o,now){
    if(!light(o)&&now-h.seen>AHEAD){h.rx=o.x;h.ry=o.y;h.at=now;h.track.length=0;} // found again: the step from where it was expected is no speed
    const source=sourceOf(o),since=now-h.at,signal=light(o);
    // Another reflection of the same vehicle, for a picture or two, does not make it jump
    const away=!signal&&Math.abs(o.x-(h.rx+h.vx*Math.min(AHEAD,since)/1000))>OTHER&&now-h.first>SETTLED&&since<AHEAD&&source!=='camera'&&h.ranged;
    h.otherEnd=away?h.otherEnd+Math.min(200,now-h.seen):0;
    if(away&&h.otherEnd<ENDS){/* keep it on its way */}
    else if(away){h.rx=o.x;h.ry=o.y;h.at=now;h.otherEnd=0;h.track.length=0;}
    else if(o.x!==h.rx||o.y!==h.ry||since>REPEATED&&source!=='camera'&&!signal){ // a radar that repeats a place means it, the camera has no new picture
      const gone=since/1000;
      if(gone>.03){
        const k=Math.min(1,gone/.4);
        h.vx+=k*(limited((o.x-h.rx)/gone,45)-h.vx);h.vy+=k*(limited((o.y-h.ry)/gone,4)-h.vy);
      }
      h.rx=o.x;h.ry=o.y;h.at=now;
    }
    vote(h,o.kind,Math.min(200,now-h.seen));h.ranged=source!=='camera';h.alone=source==='radar';
    h.obs=o;h.seen=now;
  }
  const byRange=(tracks,sources,used)=>tracks.map((_,j)=>j).filter(j=>!used.has(j)&&Number.isFinite(tracks[j].x)&&Number.isFinite(tracks[j].y))
    .sort((a,b)=>(sources[a]==='camera')-(sources[b]==='camera')||Math.abs(tracks[a].x)-Math.abs(tracks[b].x));
  /** Give what lies within the body of a vehicle to it, and let one of two go that overlap. */
  function absorb(tracks,sources,used,now,dt){
    const present=held.filter(h=>h.seen===now&&!light(h.obs)),nearer=new Set(),clashing=new Set();
    for(const j of byRange(tracks,sources,used)){
      const o=tracks[j],source=sources[j];if(light(o))continue;
      let best=null,least=9;
      for(const h of present){
        if(!fits(h,o,source))continue;
        const dx=Math.abs(o.x-h.rx),dy=Math.abs(o.y-h.ry);
        if(!inside(h,o.x,o.y,source)&&!(source==='camera'&&explains(h,o.x,o.y)))continue;
        const miss=dx/4+dy;if(best===null||miss<least){best=h;least=miss;}
      }
      if(!best)continue;
      used.add(j);
      if(source==='camera')best.alone=false;
      if(source!=='radar'){vote(best,o.kind,dt*1000,true);if(!Number.isFinite(best.heading)&&Number.isFinite(o.heading))best.heading=o.heading;}
      if(source!=='camera'&&o.x>0&&o.x<best.rx-1){
        nearer.add(best);best.nearer+=dt;
        if(best.nearer>=NEARER){best.rx=o.x;best.ry=o.y;best.at=now;best.nearer=0;best.track.length=0;} // its real end, glide there
      }
    }
    for(const h of present)if(!nearer.has(h))h.nearer=Math.max(0,h.nearer-dt);
    present.forEach((h,i)=>{for(const p of present.slice(i+1)){
      if(!alike(h.kind,p.kind))continue;
      const [weak,strong]=h.ranged!==p.ranged?(h.ranged?[p,h]:[h,p]):h.first>p.first?[h,p]:[p,h];
      if(inside(strong,weak.rx,weak.ry,weak.ranged?'radar':'camera',.95)||!weak.ranged&&explains(strong,weak.rx,weak.ry))clashing.add(weak);
    }});
    for(const h of present){h.clash=clashing.has(h)?h.clash+dt:Math.max(0,h.clash-dt);if(h.clash>=CLASH)h.out=true;}
  }
  /** ours: {speed, turn, path(x), cause: [x, y]}, to tell who moves over ground. */
  return function steady(tracks,now,ours=null){
    let dt=last===null?0:(now-last)/1000;last=now;
    const start=!(dt>=0&&dt<1.5)||first;first=false;
    if(start){held=[];dt=0;}
    const used=new Set(),taken=new Set(),sources=tracks.map(sourceOf);
    for(const h of held){const age=Math.min(AHEAD,now-h.at)/1000;h.mx=h.rx+h.vx*age;h.my=h.ry+h.vy*age;}
    for(const [,i,j] of pairs(tracks,sources))if(!taken.has(i)&&!used.has(j)){taken.add(i);used.add(j);take(held[i],tracks[j],now);}
    // The same vehicle reported by another sensor, some way off: it takes the place of the one that was just lost
    tracks.forEach((o,j)=>{
      if(used.has(j)||light(o))return;
      let near=1,found=-1;
      held.forEach((h,i)=>{
        if(taken.has(i)||light(h.obs)||h.out||!(h.opacity>0||h.asleep)||!fits(h,o,sources[j]))return;
        const miss=Math.hypot((o.x-h.x)/(4+.1*Math.abs(o.x)+1.5*Math.max(0,(now-h.seen-HOLD)/1000)),(o.y-h.y)/2);
        if(miss<near){near=miss;found=i;}
      });
      if(found<0)return;
      const h=held[found];taken.add(found);used.add(j);
      h.rx=o.x;h.ry=o.y;h.at=now; // glide there, this step is no speed
      if(h.asleep){h.x=o.x;h.y=o.y;}
      h.track.length=0;
      take(h,o,now);
    });
    absorb(tracks,sources,used,now,dt);
    // What is left is new. The nearest reflection first, the others of the same vehicle belong to it
    for(const j of byRange(tracks,sources,used)){
      const o=tracks[j],source=sources[j],signal=light(o);
      const same=signal?null:held.find(h=>h.first===now&&!light(h.obs)&&fits(h,o,source)&&(inside(h,o.x,o.y,source)||source==='camera'&&explains(h,o.x,o.y)));
      if(same){if(source==='camera')same.alone=false;continue;}
      const doubted=!signal&&held.some(h=>h.opacity>0&&!h.out&&now-h.seen<HOLD&&!light(h.obs)&&alike(h.kind,o.kind)&&Math.abs(h.rx-o.x)<BESIDE&&Math.abs(h.ry-o.y)<1.6);
      number=number%99999+1;
      held.push({key:'steady:'+number,obs:o,kind:o.kind,other:null,doubt:0,rx:o.x,ry:o.y,mx:o.x,my:o.y,vx:0,vy:0,x:o.x,y:o.y,heading:o.heading,at:now,seen:now,first:now,opacity:0,
        ranged:source!=='camera',alone:source==='radar',sure:doubted?DOUBTED:SURE,clash:0,nearer:0,otherEnd:0,out:false,track:[],ox:0,oy:0,rest:0,going:0,went:false,still:0,mark:0,line:0,way:0,until:0,asleep:false,pace:null});
    }
    const present=held.filter(h=>h.seen===now&&!h.out),kept=[],out=[];
    const k=1-Math.exp(-dt/GLIDE),r=1-Math.exp(-dt/TURN);
    for(const h of held){
      const gone=now-h.seen,signal=light(h.obs);
      // Its successor under another number is there already
      if(gone>0&&!h.out&&present.some(o=>light(o.obs)===signal&&alike(o.kind,h.kind)&&Math.abs(o.x-h.x)<(signal?3:CAR)&&Math.abs(o.y-h.y)<(signal?1.4:1.6)))continue;
      // A remembered one gives way to whatever was seen since
      if(!signal&&gone>HOLD&&held.some(p=>p!==h&&p.opacity>0&&p.seen>h.seen&&!light(p.obs)&&alike(h.kind,p.kind)&&Math.abs(h.x-p.x)<(BODY[p.kind]??CAR)+.6&&Math.abs(h.y-p.y)<1.6))continue;
      if(gone<=0){h.until=HOLD;h.asleep=false;}else if(!signal&&h.opacity>0&&h.seen-h.first>=KNOWN)h.until=Math.max(h.until,Math.min(memory(h,present),gone+LOOK));
      const hold=signal?LIGHT_HOLD:h.until||HOLD,visible=gone<hold&&!h.out&&(signal||h.seen-h.first>=h.sure||h.sure===SURE&&Math.abs(h.rx)<CLOSE);
      if(signal||start)h.opacity=visible?1:0;
      else h.opacity=visible?Math.min(1,h.opacity+dt/FADE_IN):Math.max(0,h.opacity-dt/(h.out?.12:FADE_OUT));
      if((gone>=hold||h.out)&&h.opacity<=0){h.asleep=!signal&&Number.isFinite(ours?.speed)&&!h.out&&gone<ASLEEP&&h.seen-h.first>=KNOWN;if(!h.asleep)continue;}
      kept.push(h);if(!signal)remember(h,now,dt,gone,ours);
      const age=Math.min(AHEAD,now-h.at)/1000,x=h.rx+h.vx*age,y=h.ry+h.vy*age;
      h.x+=h.vx*dt;h.y+=h.vy*dt;h.x+=(x-h.x)*k;h.y+=(y-h.y)*k;
      if(Number.isFinite(h.obs.heading))h.heading=Number.isFinite(h.heading)&&Math.abs(turn(h.obs.heading-h.heading))<FLIP?turn(h.heading+turn(h.obs.heading-h.heading)*r):h.obs.heading;
      if(ours&&!signal&&Number.isFinite(ours.speed))judge(h,now,dt,gone,ours);
      if(!(h.opacity>0))continue;
      const shown={...h.obs,id:h.key,trackingId:h.key,sourceId:h.obs.id,kind:h.kind,x:h.x,y:h.y};
      if(!signal)Object.assign(shown,{opacity:h.opacity,still:h.still,mark:h.mark,line:h.line,way:h.way});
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
