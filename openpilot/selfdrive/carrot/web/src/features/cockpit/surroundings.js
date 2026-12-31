// Which places around us are taken: below every vehicle, what stands beside the road, and why a lane change waits. Display only.
// Same as on the C3X and C4 (ui/onroad/scene_surroundings.py). A place without a mark is not known to be free.
import {slotOutline} from './motion_marks.js';
const finite=Number.isFinite,clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
const AMBER=[1,.69,.18],STONE=[[[.725,.757,.784],[.475,.514,.549]],[[.596,.635,.67],[.35,.388,.424]]]; // top and sides, by day and night
const ROOM=.5,LINE=.07,FAR=48,FADE=14;           // m around a body, half its outline, where the marks end
const BLOCK=[.5,.7,.85],HOLD=[-9,14],HOLD_HALF=.13; // m
const WHY=['coming','beside','solid','double','yellow','unclear'];

/** What the device tells, checked. Null without an answer. */
export function readSurroundings(value){
  if(!value||typeof value!=='object')return null;
  const pair=row=>Array.isArray(row)&&row.length===2&&row.every(finite),hold=value.hold;
  const lane=pair(value.lane)&&value.lane.every(Number.isInteger)&&value.lane[1]>=2&&value.lane[1]<=7&&value.lane[0]>=0&&value.lane[0]<=value.lane[1]?value.lane:null;
  return {on:value.on===true,marks:pair(value.marks)?value.marks:[0,0],still:(Array.isArray(value.still)?value.still:[]).filter(pair).slice(0,16),lane,
    hold:hold&&['left','right'].includes(hold.side)&&WHY.includes(hold.why)?{side:hold.side,why:hold.why,at:pair(hold.at)?hold.at:null}:null};
}
/** The paint of our two lines without the short mistakes of the camera, else as the car reports it. */
export const steadyCodes=(codes,marks)=>codes.length&&marks?.every(code=>code>0)?[null,marks[0],marks[1],null]:codes;

const fade=x=>clamp((FAR-Math.abs(x))/FADE,0,1);
/** Rows of [corners as x, y, height; color; opacity]. actors as in markQuads, front: m to our front bumper. */
export function surroundingQuads({still=[],hold=null,actors=[],model=null,front=2.35,night=false}={}){
  const out=[];
  for(const o of actors){
    const k=fade(o.x)*(o.opacity??1);if(!(k>.02)||o.mark>.02)continue; // whom we brake for has a frame already
    const c=Math.cos(o.turn),s=Math.sin(o.turn),at=([r,w])=>[o.x+c*r-s*w,o.y+s*r+c*w,.03],a=o.half+ROOM,b=o.width+ROOM,corner=Math.min(.7,b*.9);
    const inner=slotOutline(a-LINE,b-LINE,corner),outer=slotOutline(a+LINE,b+LINE,corner),m=outer.length;
    for(let i=1;i<m-1;i++)out.push([[at(inner[0]),at(inner[i]),at(inner[i+1]),at(inner[i+1])],AMBER,(night?.23:.2)*k]);
    for(let i=0;i<m;i++){const j=(i+1)%m;out.push([[at(outer[i]),at(outer[j]),at(inner[j]),at(inner[i])],AMBER,(night?.6:.8)*k]);}
  }
  const [wide,long,high]=BLOCK,[top,side]=STONE[night?1:0];
  for(const [d,y] of still){
    const x=front+d,k=fade(x);if(!(k>.02)||actors.some(o=>Math.abs(o.x-x)<2.6&&Math.abs(o.y-y)<1.4))continue;
    const p=(a,b,h)=>[x+a*long,y+b*wide,h],near=y<0?1:-1;
    out.push([[p(-1,near,0),p(1,near,0),p(1,near,high),p(-1,near,high)],side,.92*k],[[p(-1,-1,0),p(-1,1,0),p(-1,1,high),p(-1,-1,high)],side,k],[[p(-1,-1,high),p(-1,1,high),p(1,1,high),p(1,-1,high)],top,k]);
  }
  if(hold){
    const i=hold.side==='right'?2:1,sign=hold.side==='right'?1:-1,line=model?.laneLines?.[i],n=Math.min(line?.x?.length||0,line?.y?.length||0);
    if(n>1&&(model.laneLineProbs?.[i]??0)>.3){
      const at=x=>{if(x<=line.x[0])return line.y[0];for(let j=1;j<n;j++)if(line.x[j]>=x)return line.y[j-1]+(line.y[j]-line.y[j-1])*(x-line.x[j-1])/(line.x[j]-line.x[j-1]||1);return line.y[n-1];};
      for(let j=0;j<6;j++){
        const a=front+HOLD[0]+j*(HOLD[1]-HOLD[0])/6,b=a+(HOLD[1]-HOLD[0])/6;
        out.push([[[a,at(a)-HOLD_HALF,.05],[a,at(a)+HOLD_HALF,.05],[b,at(b)+HOLD_HALF,.05],[b,at(b)-HOLD_HALF,.05]],AMBER,.96*(j<3?1:1-(j-3)/3)]);
      }
      const end=front-4.7,start=hold.at?front+hold.at[0]+2.3:end;
      if(end-start>.5){const y=at(0)+sign*1.7;out.push([[[start,y-1,.02],[start,y+1,.02],[end,y+.6,.02],[end,y-.6,.02]],AMBER,night?.3:.26]);}
    }
  }
  return out.filter(([corners])=>corners.flat().every(finite));
}

/** Words for the small sign: how many lanes go our way, ours when it is known. */
export function laneSign(around){
  if(!around?.on||!around.lane)return null;
  const [own,count]=around.lane,held=around.hold&&own?own+(around.hold.side==='right'?1:-1):0;
  return {own,count,held:held>=1&&held<=count?held:0};
}
