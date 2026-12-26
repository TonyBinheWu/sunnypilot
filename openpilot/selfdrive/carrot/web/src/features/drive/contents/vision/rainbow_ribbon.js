// The planned path on the camera picture as one ribbon of light: the colors run along the road, away from the car. Display only.
import {rainbowHue} from './hud/rainbow_path.js';

const NEAR=2.6,FADE=.55; // m, and the part of the way after which it gets fainter
const STRONG=.7,FAINT=.1;
/** Bright and clear, without the dark blue that is lost on asphalt. */
export function rainbowRgb(hue){
  const f=n=>{const k=(n+hue*12)%12;return .6-.4*Math.max(-1,Math.min(k-3,9-k,1));};
  return [f(0),f(8),f(4)].map(v=>Math.round(v*255));
}
const css=(hue,alpha)=>`rgba(${rainbowRgb(hue).join(',')},${alpha.toFixed(3)})`;

/** [{y, distance, part}] from near to far: which height of the picture is how far away. */
export function depths(project,reach){
  const out=[];
  for(let i=0,d=NEAR;d<=reach&&i<90;i++,d+=Math.max(.7,d*.045)){
    const p=project(d);
    if(p&&Number.isFinite(p.y)&&(!out.length||p.y<out.at(-1).y-.8))out.push({y:p.y,distance:d});
  }
  const far=out.at(-1)?.distance||1;
  return out.map(p=>({...p,part:p.distance/far}));
}
const strength=part=>part<FADE?STRONG:STRONG+(FAINT-STRONG)*(part-FADE)/(1-FADE);
function at(list,y){
  let i=0;while(i<list.length-2&&list[i+1].y>y)i++;
  const a=list[i],b=list[i+1],t=Math.max(0,Math.min(1,(a.y-y)/Math.max(.001,a.y-b.y)));
  return {distance:a.distance+(b.distance-a.distance)*t,part:a.part+(b.part-a.part)*t};
}
/** A soft light beside the ribbon and the ribbon itself. Returns false without a usable path. */
export function drawRainbowRibbon(geometry,ribbon,{context,project,reach=70,now=0,gpu=false}={}){
  const {left,right}=ribbon||{};
  if(!Array.isArray(left)||left.length<2||left.length!==right?.length||typeof project!=='function')return false;
  const list=depths(project,reach);if(list.length<2)return false;
  const glow=[[-.26,1.26,.1],[-.18,1.18,.12],[-.11,1.11,.15],[-.05,1.05,.2],[0,1,1]];
  if(gpu||typeof context?.createLinearGradient!=='function'){
    // The fast renderer has no free gradients: many short pieces, each in its color
    for(let i=0;i<left.length-1;i++){
      const pieces=Math.max(1,Math.min(10,Math.ceil(Math.abs(left[i].y-left[i+1].y)/9)));
      for(let k=0;k<pieces;k++){
        const mix=(p,q,t)=>({x:p.x+(q.x-p.x)*t,y:p.y+(q.y-p.y)*t}),a=k/pieces,b=(k+1)/pieces;
        const l=[mix(left[i],left[i+1],a),mix(left[i],left[i+1],b)],r=[mix(right[i],right[i+1],a),mix(right[i],right[i+1],b)],where=at(list,(l[0].y+l[1].y+r[0].y+r[1].y)/4);
        for(const [from,to,alpha] of [[-.13,1.13,.28],[0,1,1]]){
          const wide=(p,q,t)=>({x:p.x+(q.x-p.x)*t,y:p.y+(q.y-p.y)*t});
          geometry.drawPolygon([wide(l[0],r[0],from),wide(l[1],r[1],from),wide(l[1],r[1],to),wide(l[0],r[0],to)],css(rainbowHue(where.distance,now),strength(where.part)*alpha),'',0);
        }
      }
    }
    return true;
  }
  const top=list.at(-1).y,bottom=list[0].y;
  for(const [from,to,alpha] of glow){
    const fill=context.createLinearGradient(0,bottom,0,top);
    for(const p of list)fill.addColorStop(Math.max(0,Math.min(1,(bottom-p.y)/(bottom-top))),css(rainbowHue(p.distance,now),strength(p.part)*alpha));
    const edge=t=>left.map((p,i)=>({x:p.x+(right[i].x-p.x)*t,y:p.y+(right[i].y-p.y)*t}));
    geometry.drawPolygon([...edge(from),...edge(to).reverse()],fill,'',0);
  }
  return true;
}
