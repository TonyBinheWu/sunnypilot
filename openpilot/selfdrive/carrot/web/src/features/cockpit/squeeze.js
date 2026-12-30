// A vehicle very close to ours presses it a little: ours gives way and gets slimmer, and the drawn bodies always keep some room.
// Display only. Same numbers as on the C3X and C4 (ui/onroad/scene_squeeze.py).
const FEEL=1.05,FULL=.25,KEEP=.28,PUSH=.30,NUDGE=.22,SLIM=.08,SHORT=.05,REACH=1.2,SOFT=.16;
const pressed=gap=>{const t=Math.min(1,Math.max(0,(FEEL-gap)/(FEEL-FULL)));return t*t*(3-2*t);};

export function createSqueeze(){
  const now={side:0,along:0,slim:0,short:0};
  return {now,
    reset(){Object.assign(now,{side:0,along:0,slim:0,short:0});},
    /** bodies: {x forward, y right, half, width: half}, own: {rear, front, width: half}. Returns where to draw them to the right. */
    update(bodies,own,dt){
      let left=0,right=0,ahead=0,behind=0;
      const beside=bodies.map(({x,y,half,width})=>{
        const apart=Math.max(x-half-own.front,own.rear-x-half),room=Math.abs(y)-own.width-width;
        const part=room>-.4||apart<0&&Math.abs(y)>.8?Math.min(1,Math.max(0,1-apart/REACH)):0;
        if(part>0){const force=part*pressed(room);if(y<0)left=Math.max(left,force);else right=Math.max(right,force);}
        else if(Math.abs(y)<own.width+width-.3&&apart>-1){if(x>own.front)ahead=Math.max(ahead,pressed(apart));else behind=Math.max(behind,pressed(apart));}
        return part;
      });
      const k=1-Math.exp(-dt/SOFT);
      now.side+=(PUSH*(left-right)-now.side)*k;now.along+=(NUDGE*(behind-ahead)-now.along)*k;
      now.slim+=(SLIM*Math.max(left,right)-now.slim)*k;now.short+=(SHORT*Math.max(ahead,behind)-now.short)*k;
      return bodies.map(({y,width},i)=>{
        if(!(beside[i]>0))return y;
        const side=y>0?1:-1,missing=side*now.side+own.width*(1-now.slim)+width+KEEP-side*y;
        return y+side*Math.max(0,missing)*Math.min(1,beside[i]*2);
      });
    },
  };
}
