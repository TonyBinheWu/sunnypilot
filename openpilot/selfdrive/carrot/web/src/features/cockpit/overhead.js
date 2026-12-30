// The view from above while the car waits in traffic, the turn of the view by hand and the stripes on the path while it brakes.
// Display only. Same times and distances as on the C3X and C4 (ui/onroad/scene_overhead.py).
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n)),smooth=t=>{const n=clamp(t,0,1);return n*n*(3-2*n);};
const step=(value,goal,most)=>value+clamp(goal-value,-most,most);
const WAIT=2,WAY=1.2; // s standing before the view rises, s for the whole way

export function createOverhead(){
  let stood=0,way=0;
  return {
    /** car: a valid carState or null. A short gap keeps the view as it is. Returns 0 to 1. */
    update(car,dt,{allowed=true,reduced=false}={}){
      if(car)stood=car.gearShifter==='drive'&&Math.abs(car.vEgo)<.1?stood+dt:0;
      way=step(way,allowed&&stood>=WAIT?1:0,reduced?1:dt/WAY);
      return smooth(way);
    },
    get moving(){return way>0&&way<1;},
    reset(){stood=way=0;},
  };
}

export const HOME=34,STAY=5; // degrees the view looks down, s it stays where a finger has left it
/** One finger turns and tilts the view around our car, two change the distance. It returns by itself. */
export function createViewTurn(){
  const points=new Map();let yaw=0,pitch=HOME,zoom=1,left=Infinity,span=0,moved=0;
  const away=()=>yaw!==0||pitch!==HOME||zoom!==1;
  return {
    down(id,x,y){points.set(id,[x,y]);span=0;if(points.size===1)moved=0;},
    /** width, height: of the picture. */
    move(id,x,y,width,height){
      const from=points.get(id);if(!from||!(width>0)||!(height>0)||![x,y].every(Number.isFinite))return;
      const dx=x-from[0],dy=y-from[1];points.set(id,[x,y]);
      if(points.size===1){
        moved+=Math.hypot(dx,dy);if(moved<6)return; // a tap
        yaw=((yaw+dx/width*300+180)%360+360)%360-180;pitch=clamp(pitch+dy/height*80,18,60);left=0;
      }else if(points.size===2){
        const [a,b]=[...points.values()],d=Math.hypot(a[0]-b[0],a[1]-b[1]);
        if(span)this.zoomBy(d/span);span=d;
      }
    },
    zoomBy(factor){if(Number.isFinite(factor)&&factor>0){zoom=clamp(zoom*factor,.6,1.6);left=0;}},
    up(id){points.delete(id);span=0;},
    home(){points.clear();yaw=0;pitch=HOME;zoom=1;left=Infinity;},
    update(dt){
      if(points.size&&away())left=0;else left+=dt;
      if(left>STAY&&away()){
        const k=Math.exp(-dt/.35);yaw*=k;pitch=HOME+(pitch-HOME)*k;zoom=1+(zoom-1)*k;
        if(Math.abs(yaw)<.3&&Math.abs(pitch-HOME)<.2&&Math.abs(zoom-1)<.01){yaw=0;pitch=HOME;zoom=1;}
      }
      return {yaw,pitch,zoom,held:away()};
    },
    get moving(){return away()&&(points.size>0||left>STAY);},
  };
}

const BEGIN=.6,END=.3,STAGES=[3.2,2.4,1.7],HARDER=[1.5,2.6],EASE=.35,FLOW=3; // m/s², m, m/s², s, m/s
export function createBrakeStripes(){
  let on=false,level=0,stage=0,spacing=STAGES[0],phase=0;
  /** demand: m/s² of braking. Returns null or how the path is striped. */
  return function update(demand,dt){
    on=demand>(on?END:BEGIN);
    if(on){
      while(stage<2&&demand>HARDER[stage])stage++;
      while(stage>0&&demand<HARDER[stage-1]-.3)stage--;
    }else if(level===0){stage=0;spacing=STAGES[0];}
    level=step(level,on?1:0,dt/EASE);
    spacing+=(STAGES[stage]-spacing)*Math.min(1,dt/.3);
    phase=((phase-FLOW*dt/spacing)%1+1)%1;
    return level>0?{level,spacing,phase,on}:null;
  };
}
/** What the car is asked to brake with while it drives itself, otherwise what it does. m/s² */
export function brakeDemand(car,control,plan,enabled=false){
  if(!car||!(Math.abs(car.vEgo)>=.5))return 0;
  const wanted=control?.longActive===true&&Number.isFinite(plan?.accels?.[0])?plan.accels[0]:enabled||car.brakeLights===true?car.aEgo:0;
  return Number.isFinite(wanted)?Math.max(0,-wanted):0;
}
/** Distances of the stripes on the path. */
export function stripeTips({spacing,phase},start,end){
  return Array.from({length:Math.max(0,Math.floor((end-start)/spacing))},(_,i)=>start+(phase+i)*spacing);
}
