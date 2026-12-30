// Presentation only: orbit a fixed vehicle pivot and fit its complete envelope.
const finite=Number.isFinite,clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
const ABOVE=25; // m from the viewer to our car, seen from above
export function sceneCamera(width,height,view={}){
 const w=finite(width)&&width>0?width:1,fullHeight=finite(height)&&height>0?height:1,h=fullHeight*(1-clamp(finite(view?.bottomFraction)?view.bottomFraction:0,0,.45)),aspect=w/h;
 const framed=view?.roadOverview===true, overview=framed&&view.parking!==true;
 // One metre has the same apparent size relative to the short edge after rotation.
 const shortSide=Math.min(w,h);
 const orbit=framed && finite(view.parkOrbit)?clamp(view.parkOrbit,0,1):0;
 // Start at the exact driving pose, including any rear-radar framing.
 const start=orbit?(view.parkStart||sceneCamera(width,height,{...view,parkOrbit:0})):null;
 const parkYaw=finite(view?.parkYaw)?view.parkYaw:135;
 const yaw=(orbit?parkYaw*orbit:finite(view?.yaw)?view.yaw:0)*Math.PI/180;
 const requestedPitch=finite(view?.pitch)?view.pitch:25;
 const scale=Array.isArray(view?.skinScale)&&view.skinScale.length===3&&view.skinScale.every(n=>finite(n)&&n>.5&&n<2)?view.skinScale:framed?[1,1,1.08]:[1.25,1.15,1.55];
 const magnification=orbit&&finite(view.parkZoom)?clamp(view.parkZoom,.65,1.8):1;
 // At high magnification keep the front wheel above the Live View button.
 const lift=.025*Math.max(0,magnification-1);
 // Vehicles behind need room below the car: move it up and look down more steeply, instead of far away.
 const depth0=(view?.rearPoints||[]).reduce((n,o)=>o.rearRadar&&o.x<0&&o.x>=-26?Math.max(n,-o.x):n,0),open=overview?clamp(depth0/9,0,1)*(1-orbit):0;
 // From above: 0 driving view, 1 straight down with our car below the middle
 const above=overview&&finite(view.above)?clamp(view.above,0,1)*(1-orbit):0;
 const pivot=[0,0,.78*scale[2]],anchor=framed ? .72-.18*open*(1-above)-.06*above-(.26+lift)*orbit : view?.parking===true ? .62 : clamp((finite(view?.anchorY)?view.anchorY:.80)-.20,.56,.65);
 // Preserve space for both touch columns on narrow split screens.
 // A full-width panel can use more of its height than a split pane.
 const parkedZoom=Math.min(1.42,Math.max(1,aspect)*.98,1.30+Math.max(0,aspect-1.65)*.28);
 const zoom=1.07+(parkedZoom-1.07)*orbit;
 const fov=framed ? 2*Math.atan(h/(2*shortSide*zoom))*180/Math.PI : Math.max(50,Math.min(100,2*Math.atan(Math.tan(Math.PI/8)/Math.max(.25,aspect))*180/Math.PI));
 const tan=Math.tan(fov*Math.PI/360),centreAngle=Math.atan((anchor*2-1)*tan);
 // Frame the vanishing point at one third of the usable height. A portrait
 // screen needs a higher camera elevation for the same composition.
 const referencePitch=(Math.atan(.36*tan)+centreAngle)*180/Math.PI;
 const drivingPitch=clamp(framed&&requestedPitch<80?referencePitch+requestedPitch-25+20*open:requestedPitch,12,view?.parking===true?82:60)*Math.PI/180*(1-above)+(84*Math.PI/180+centreAngle)*above;
 const parkPitch=finite(view?.parkPitch)?clamp(view.parkPitch,16,71):16;
 const pitch=orbit?((1-orbit)*Math.asin((start.position[2]-start.pivot[2])/start.range)+orbit*parkPitch*Math.PI/180):drivingPitch;
 const theta=pitch-centreAngle;
 const cy=Math.cos(yaw),sy=Math.sin(yaw),ct=Math.cos(theta),st=Math.sin(theta);
 const right=[-sy,-cy,0];
 let forward=[ct*cy,-ct*sy,-st],up=[st*cy,-st*sy,ct];
 let range=clamp(finite(view?.distance)?view.distance:9,5,26)*(overview?1.38:framed?1:.80),position;
 // Correct the off-axis depth of the pivot as the screen rotates.
 if(framed)range*=Math.max(1,scale[0],.85*scale[2])/Math.cos(centreAngle);
 if(above)range=1/((1-above)/range+above/(ABOVE*Math.max(1,aspect<1?.92:1)));
 if(orbit){
   const parkedRange=8.35*Math.max(scale[0],scale[1],scale[2]*.78);
   // Interpolate inverse distance so apparent vehicle size grows smoothly
   // even when the driving camera had pulled back to show a rear track.
   range=1/((1-orbit)/start.range+orbit/parkedRange);
 }
 const depth=(p)=>p.reduce((n,v,i)=>n+v*forward[i],0);
 const extents=[2.42*scale[0],1.16*scale[1],1.66*scale[2]];
 const envelope=[];
 for(const x of [-extents[0],extents[0]])for(const y of [-extents[1],extents[1]])for(const z of [0,extents[2]])envelope.push([x,y,z]);
 if(view?.parking===true)for(const p of (view.parkingPoints||[]).slice(0,48))if(Array.isArray(p)&&p.length===2&&p.every(finite)&&p[0]>=1&&p[0]<=18&&Math.abs(p[1])<=8)envelope.push([p[0],-p[1],.065]);
 if(!orbit)for(const o of view?.rearPoints||[])if(o.rearRadar)envelope.push([o.x-1.5,-o.y,0],[o.x+2,-o.y,1.6]);
 // Establish the normal rear-aware composition first. A manual dolly then
 // follows the same car pivot. Fit the ego body, never move a measured object.
 const manual=overview&&!orbit&&finite(view.driveZoom)?clamp(view.driveZoom,.6,1.8):1;
 function place(r){
  position=[-r*Math.cos(pitch)*cy,r*Math.cos(pitch)*sy,pivot[2]+r*Math.sin(pitch)];
 }
 function fits(points){
  for(const [x,y,z] of points){
   const p=[x-position[0],y-position[1],z-position[2]],d=depth(p);
   const px=p.reduce((n,v,i)=>n+v*right[i],0)/(d*tan*aspect),py=p.reduce((n,v,i)=>n+v*up[i],0)/(d*tan);
   if(d<=.1||Math.abs(px)>.90||Math.abs(py)>.84)return false;
  }
  return true;
 }
 // Small steps, so that the view opens smoothly while a vehicle behind is framed.
 const step=open?1.01:1.09,attempts=open?360:40;
 for(let attempt=0;attempt<attempts;attempt++){
  place(range);
  if(fits(envelope)||attempt===attempts-1)break;
  range*=step;
 }
 if(manual!==1){
  const home=range;
  range=home/manual;
  place(range);
  if(manual>1){
   const ego=envelope.slice(0,8);
   // At close range aim slightly lower to keep the rear bumper in frame.
   // The dolly axis still goes through the ego pivot even during an orbit.
   function frameEgo(r){
    place(r);
    const front=r*Math.cos(pitch)-extents[0]*Math.abs(cy)-extents[1]*Math.abs(sy);
    const angle=clamp(Math.atan2(position[2],front)-Math.atan(.839*tan),theta,pitch);
    const c=Math.cos(angle),s=Math.sin(angle);
    forward=[c*cy,-c*sy,-s];
    up=[s*cy,-s*sy,c];
   }
   frameEgo(range);
   if(!fits(ego)){
    // Find a fixed closest distance, independent of the pinch step size.
    let near=0,far=home;
    for(let i=0;i<14;i++){
     const mid=(near+far)/2;
     frameEgo(mid);
     if(fits(ego))far=mid;
     else near=mid;
    }
    range=Math.max(range,far);
    frameEgo(range);
   }
  }
 }
 // Apply intentional pinch magnification after fitting the unzoomed envelope.
 const factor=1+(magnification-1)*orbit;
 const lens=factor===1?fov:2*Math.atan(tan/factor)*180/Math.PI;
 return {position,target:position.map((p,i)=>p+forward[i]*20),pivot,aspect,fov:lens,range,forward,right,up,viewportHeight:h,bottomInset:fullHeight-h};
}
export function sceneProjection(width,height,view){
 const spec=sceneCamera(width,height,view),tan=Math.tan(spec.fov*Math.PI/360);
 const transform=(x,y,z)=>[x-spec.position[0],-y-spec.position[1],z-spec.position[2]];
 const dot=(p,v)=>p.reduce((sum,n,i)=>sum+n*v[i],0);
 const project=(x,y,z=0)=>{const p=transform(x,y,z),d=dot(p,spec.forward);return d>.1?[width/2+dot(p,spec.right)/(d*tan*spec.aspect)*width/2,spec.viewportHeight/2-dot(p,spec.up)/(d*tan)*spec.viewportHeight/2]:null;};
 project.view=[spec.position[0],-spec.position[1],spec.position[2]];
 project.depth=(x,y,z=0)=>dot(transform(x,y,z),spec.forward);
 return project;
}
