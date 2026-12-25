// Presentation only: open the view for vehicles behind without following every measurement.
import {displayX} from './spacing.js';
export const REAR_FRAMING=12; // m on the screen, a more distant follower does not move the camera back
const CONFIRM=600,RELEASE=4000,GAP=500; // ms, GAP: between two updates over the network
export function createRearFraming(){
  let depth=0,side=0,since=null,seen=-Infinity,last=null;
  /** Vehicles behind in, one eased point for sceneCamera out. Measured positions are not changed. */
  return function frame(tracks,now){
    const near=tracks.filter(o=>o.rearRadar&&o.x<0).map(o=>({x:displayX(o.x,o.kind),y:o.y})).filter(o=>o.x<0&&o.x>=-REAR_FRAMING);
    const dt=last===null||now<last?0:Math.min(300,now-last)/1000;last=now;
    if(near.length){since??=now;seen=now;}else if(now-seen>GAP)since=null;
    const far=near.reduce((n,o)=>Math.max(n,-o.x),0),wide=near.reduce((n,o)=>Math.max(n,Math.abs(o.y)),0);
    if(near.length&&since!==null&&now-since>=CONFIRM){
      if(far>depth)depth=Math.min(far,depth+8*dt);
      if(wide>side)side=Math.min(wide,side+4*dt);
    }
    // Traffic behind comes and goes. Close the view slowly once it has been clear for a while.
    if(now-seen>=RELEASE){depth=Math.max(0,depth-3*dt);side=Math.max(0,side-2*dt);}
    return depth>0?[{x:-depth,y:side,rearRadar:true}]:[];
  };
}
