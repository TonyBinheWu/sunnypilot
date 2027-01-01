import * as T from 'three';
import {preloadTemplates} from '../../../../cockpit/scene_assets.js';
import {drivingSurface} from '../../../../cockpit/showroom.js';
import {createParkedStudio} from '../../../../cockpit/parked_studio.js';
import {createRoadFacts} from '../../../../cockpit/road_facts.js';
import {createRouteMarks} from '../../../../cockpit/route_marks.js';
import {belowCeiling,createTunnel} from '../../../../cockpit/tunnel.js';
import {createClusterBody} from '../../../../cockpit/cluster_body.js';
import {parkingObservation, parkingDistanceText, parkingWheelTicks} from './parking_environment.js';
import {createEgoVehicle3D} from '../../../../cockpit/ego_vehicle_3d.js';
import {GLOW,WIDTH,rainbowMaterial,rainbowPhase,rainbowSides} from './rainbow_path.js';
import {createParkingSpaces} from './parking_spaces.js';
import {createNearGround,createReverseGround} from '../../../../cockpit/reverse_view.js';
import {createDeviceLook,deviceColors} from './device_look.js';
import {displayX,parkedX} from '../../../../cockpit/spacing.js';
import {createRoadLibrary} from './road_model_library.js';
import {displayHeading,metricSize,roadModelKind,roadModelLod} from './road_model_selection.js';
import {createGpuSceneReceiver} from './gpu_scene_receiver.js';
import {createSceneModels} from './scene_3d_models.js';
import {surroundingTargets} from './scene_objects.js';
import {paintStripes,stripePattern} from './road_paint.js';
import {signalModel,signalSlots} from './traffic_signal.js';
import {roadColors, pathChevrons, pathLateral, nearPathSurface, nearPathCar, parkingOutline, dashedRibbon} from './road_scene_style.js';
import {ROAD_CLASSES} from './object_classes.js';
import {createOsmWorld,outdoorColors} from './osm_world.js';
import {createMapCredit} from './osm_credit.js';
import {REAR_RANGE} from '../../../../cockpit/traffic.js';
import {ZONE_AT} from '../../../../cockpit/lane_slot.js';
import {surroundingQuads} from '../../../../cockpit/surroundings.js';
import {createSqueeze} from '../../../../cockpit/squeeze.js';
import {createDimmer,createMotionMarks,STRIPED} from '../../../../cockpit/motion_marks.js';
import {createFader} from '../../../../cockpit/fade_materials.js';

const finite=n=>typeof n==='number'&&Number.isFinite(n);
const clamp=(n,a,b)=>Math.max(a,Math.min(b,n));
// A vehicle that moves on without a measurement may pass us or leave the measured range while it fades.
const LEAVING=15; // m
const placed=o=>{
  const more=finite(o.opacity)?LEAVING:0;
  return (o.x>0||(o.origin==='device_scene'&&o.x>=(o.parked===true?-17:-.52))||((o.rearRadar===true||more>0)&&o.x>=-REAR_RANGE-more))
    &&o.x<=(o.nativeVehicleMarker||o.measuredClass||o.origin==='device_signal'?110:75)+more&&Math.abs(o.y)<=(o.origin==='device_signal'?28:20);
};
export function sceneTargets(scene){
  return (scene?.tracks??[...surroundingTargets(scene?.radar),...(scene?.vision?.objects||[]),...(scene?.road?.objects||[])])
    .filter(o=>o&&(!o.state||o.state==='confirmed'||o.state==='predicted')&&(o.origin==='device_signal'||o.kind==='unknown'||ROAD_CLASSES.includes(o.kind)||roadModelKind(o)!==null)
      &&finite(o.x)&&finite(o.y)&&placed(o)).slice(0,80);
}
export {sceneCamera} from '../../../../cockpit/scene_camera.js';
import {sceneCamera} from '../../../../cockpit/scene_camera.js';
const RAINBOW=7; // the ribbon with flowing colors
export function roadRibbon(path,left,right,{behind=false}={}){
  const points=[];
  for(let i=0;i<Math.min(path?.x?.length||0,path?.y?.length||0,256);i++){
    const x=path.x[i],y=path.y[i];points.push(finite(x)&&finite(y)&&x>=0&&x<=100&&Math.abs(y)<=30?[x,y]:null);
  }
  // Only continue the nearest observed segment under the camera, not beyond
  // the measured forward horizon. This removes the floating miniature stage.
  if(behind&&points[0]&&points[1]&&points[0][0]<=4&&points[1][0]>points[0][0]){
    const [a,b]=points,slope=clamp((b[1]-a[1])/(b[0]-a[0]),-.3,.3);points.unshift([-12,a[1]+(-12-a[0])*slope]);
  }
  const out=[];
  for(let i=1;i<points.length;i++){
    const a=points[i-1],b=points[i];if(!a||!b)continue;
    for(const [x,y] of [[a[0],a[1]+left],[a[0],a[1]+right],[b[0],b[1]+right],[a[0],a[1]+left],[b[0],b[1]+right],[b[0],b[1]+left]])out.push(x,y,.025);
  }return out;
}

export function createDrivingScene3D(doc,target,{onChange=()=>{},scenery=null,localScene=false,look=null,rendererFactory=options=>new T.WebGLRenderer(options)}={}){
  const canvas=doc.createElement('canvas');canvas.className='tesla-scene tesla-scene-3d';canvas.hidden=true;canvas.setAttribute('aria-label','即時 3D 駕駛視覺');
  if(!localScene && target.__CARROT_BOOTSTRAP__?.visionGpuScene===true){
    const receiver=createGpuSceneReceiver(target,canvas);
    const pause=()=>{receiver.update(false);canvas.hidden=true;};
    return {canvas,pause,render(width,height,data,options={}){
      if(options.view?.rearPoints?.length||options.skin?.manual){pause();return false;}
      const active=options.enabled!==false&&!doc.hidden;
      canvas.hidden=!active;if(active)receiver.setView(width,height,options);receiver.update(active);return active;
    },snapshot(){const s=receiver.snapshot();return {...s,environmentCells:s.cells,raisedCells:s.raised};},
    destroy(){receiver.destroy();canvas.remove();}};
  }
  // Without a server there is no position, so tools and tests never start the map.
  // look 'device': the plain scene of the C3X and C4, without the streets of the map.
  const surroundings=target.fetch&&look!=='device'?createOsmWorld(target):null,credit=createMapCredit(doc,target,canvas);
  let mapShown=false,mapRaise=0,mapRaiseAt=0,mapFrame=null,mapPainted=0,mapRendered=0,mapGap=33,hudShown=false;
  let renderer=null,failed=false,lost=false,closed=false,scene,world,camera,models,ego,egoKey='',active=false,hud,hudCamera,ground;
  let studio=null,tunnel=null,facts=null,routeMarks=null,egoPivot,wheelTicks, proximityMarker=null, distanceSprite=null, distanceLabel='';
  const clusterBody=createClusterBody();
  const egoModel=createEgoVehicle3D(target,doc,onChange);
  let library=createRoadLibrary(target,doc,onChange);
  let packed=null;
  if(localScene){
    library.ensure();
    egoModel.preload();
    preloadTemplates(target,doc).then(value=>{
      if(!value||closed)return;
      packed=value;
      if(models){
        for(const node of objectNodes.values())world.remove(node);
        for(const node of hudNodes.values())hud.remove(node);
        objectNodes.clear();pool.clear();hudNodes.clear();pooled=0;
        if(ego)egoPivot.remove(ego);
        ego=null;egoKey='';
        models.dispose();models=createSceneModels(packed);
      }
      onChange();
    });
  }
  const hudNodes=new Map(),parkingNodes=[];let spaces=null,reverseGround=null,nearGround=null,device=null,marks=null,squeezedAt=0;const dimmer=createDimmer(),squeeze=createSqueeze();
  const objectNodes=new Map(),pool=new Map(),ribbons=[];
  const fader=createFader(21); // after the road and the shadows
  let volume=null,lastPositions=null,rangeLines=null,lastRanges=null;
  let cloud=null,lastPoints=null;
  function updatePoints(points,motion){
    if(!points?.length){
      if(cloud)cloud.geometry.setDrawRange(0,0);
      lastPoints=null;return;
    }
    if(!cloud){
      const geometry=new T.BufferGeometry();
      geometry.setAttribute('position',new T.BufferAttribute(new Float32Array(64*36*3),3).setUsage(T.DynamicDrawUsage));
      cloud=new T.Points(geometry,new T.PointsMaterial({color:'#08acbc',size:3,sizeAttenuation:false,
        transparent:true,opacity:.78,depthWrite:false}));
      cloud.frustumCulled=false;cloud.userData.owned=true;world.add(cloud);
    }
    if(lastPoints!==points){
      const buffer=cloud.geometry.attributes.position;
      buffer.array.set(points);
      buffer.clearUpdateRanges();buffer.addUpdateRange(0,points.length);
      buffer.needsUpdate=true;cloud.geometry.setDrawRange(0,points.length/3);lastPoints=points;
    }
    cloud.position.set(motion?.x||0,motion?.y||0,0);
    cloud.rotation.z=motion?.angle||0;
  }
  function updateRanges(ranges){
    if(!ranges?.length){if(rangeLines)rangeLines.geometry.setDrawRange(0,0);lastRanges=null;return;}
    if(lastRanges===ranges)return;
    if(!rangeLines){
      const geometry=new T.BufferGeometry();
      geometry.setAttribute('position',new T.BufferAttribute(new Float32Array(16*9*6),3).setUsage(T.DynamicDrawUsage));
      rangeLines=new T.LineSegments(geometry,new T.LineBasicMaterial({color:'#aa90e1',transparent:true,opacity:.55,depthWrite:false}));
      rangeLines.userData.owned=true;rangeLines.frustumCulled=false;world.add(rangeLines);
    }
    const points=rangeLines.geometry.attributes.position;
    points.array.set(ranges);points.needsUpdate=true;rangeLines.geometry.setDrawRange(0,ranges.length/3);
    lastRanges=ranges;
  }
  let parkingPalette=false;
  const voxelTransform=new T.Matrix4(), voxelColor=new T.Color();
  function updateVolume(positions,parking) {
    if(!positions?.length){if(volume)volume.count=0;lastPositions=null;return;}
    if(lastPositions===positions&&parkingPalette===parking)return;
    parkingPalette=parking;
    if(!volume){
      volume=new T.InstancedMesh(new T.BoxGeometry(.94,.94,.94),
        new T.MeshLambertMaterial({color:'#ffffff',transparent:true,opacity:.42,depthWrite:false}),64*36);
      volume.instanceMatrix.setUsage(T.DynamicDrawUsage);volume.frustumCulled=false;
      volume.userData.owned=true;world.add(volume);
    }
    volume.material.opacity=parking ? .78 : .42;
    volume.count=Math.min(64*36,Math.floor(positions.length/3));
    for(let i=0;i<volume.count;i++){
      const z=positions[3*i+2];
      // Show ground-height cells as tiles, so a flat surface never becomes a row of bollards.
      voxelTransform.makeScale(1,1,z===0?.05:1).setPosition(positions[3*i],positions[3*i+1],z);
      volume.setMatrixAt(i,voxelTransform);
      volume.setColorAt(i,voxelColor.set(parking && z>0 ? '#748998' : '#429fa6'));
    }
    if(volume.instanceColor)volume.instanceColor.needsUpdate=true;
    volume.instanceMatrix.needsUpdate=true;lastPositions=positions;
  }
  let shadow, highlightedCar, mapContext, lastMapLines;
  const shadowMatrix=new T.Matrix4();
  function placeShadow(i,x,y,heading,length,width,opacity=1){
    shadow.geometry.attributes.shade.array[i]=opacity;
    shadowMatrix.makeRotationZ(heading);shadowMatrix.scale(shadowScale.set(length,width,1));shadowMatrix.setPosition(x,y,.035);
    shadow.setMatrixAt(i,shadowMatrix);
  }
  const shadowScale=new T.Vector3();
  let pooled=0,allocated=0,reused=0,discarded=0,predictedMesh,predictedLine,roadCache=null;
  function acquire(kind) {
    const bin=pool.get(kind);let node;
    if(bin?.length){node=bin.pop();pooled--;reused++;}
    else {node=models.get(kind==='barrier'||kind==='drum'?'unknown':kind);node.userData.poolKind=kind;allocated++;}
    node.scale.set(1,1,1);delete node.userData.roadLod;delete node.userData.sizeAt;
    world.add(node);return node;
  }
  function recycle(node) {
    if(pooled>=40){discarded++;return;}
    const kind=node.userData.poolKind;
    if(!pool.has(kind))pool.set(kind,[]);
    pool.get(kind).push(node);pooled++;
  }
  function release(key,node){fader.restore(node);dimmer.restore(node);world.remove(node);objectNodes.delete(key);recycle(node);}
  function changeKind(node,kind){
    const replacement=acquire(kind),oldParts=node.children.slice(),oldData=node.userData;
    world.remove(replacement);node.clear();node.add(...replacement.children.slice());replacement.add(...oldParts);
    node.userData=replacement.userData;replacement.userData=oldData;node.scale.set(1,1,1);recycle(replacement);
  }
  function appearance(node,predicted) {
    if(Boolean(node.userData.predicted)===predicted)return;
    node.userData.predicted=predicted;
    node.traverse(part=>{
      if(!part.material)return;
      if(predicted){part.userData.confirmedMaterial=part.material;part.material=part.isLine?predictedLine:predictedMesh;}
      else {part.material=part.userData.confirmedMaterial;delete part.userData.confirmedMaterial;}
    });
  }
  let renderWidth=0,renderHeight=0,lastStats={backend:'not-started',objects:0,classified:0,unknown:0};
  const dispose=()=>{fader.dispose();dimmer.dispose();marks?.dispose();marks=null;spaces?.dispose();spaces=null;reverseGround?.dispose();reverseGround=null;nearGround?.dispose();nearGround=null;tunnel?.dispose();tunnel=null;facts?.dispose();facts=null;routeMarks?.dispose();routeMarks=null;device?.dispose();device=null;studio?.dispose();studio=null;clusterBody.dispose();distanceSprite?.material.map.dispose();distanceSprite?.material.dispose();distanceSprite=null;distanceLabel='';proximityMarker=null;for(const m of ribbons){m.geometry.dispose();m.material.dispose();}ribbons.length=0;models?.dispose();models=null;scene?.traverse(o=>{if(o.userData?.owned){o.geometry?.dispose();o.material?.dispose();}});renderer?.dispose();renderer=null;discarded+=objectNodes.size+pooled;objectNodes.clear();pool.clear();pooled=0;predictedMesh?.dispose();predictedLine?.dispose();highlightedCar?.dispose();highlightedCar=null;shadow=null;roadCache=null;hudNodes.clear();parkingNodes.length=0;ego=null;renderWidth=renderHeight=0;};
  const contextLost=e=>{e.preventDefault();lost=true;canvas.hidden=true;lastStats={...lastStats,backend:'context-lost'};onChange();};
  const contextRestored=()=>{if(closed)return;lost=false;failed=false;volume?.dispose();volume=null;lastPositions=null;rangeLines=null;lastRanges=null;cloud=null;lastPoints=null;dispose();library.dispose();library=createRoadLibrary(target,doc,onChange);onChange();};
  canvas.addEventListener('webglcontextlost',contextLost);canvas.addEventListener('webglcontextrestored',contextRestored);
  function start(){
    if(failed||lost||closed||!target.WebGL2RenderingContext)return false;if(renderer)return true;
    try{
      renderer=rendererFactory({canvas,antialias:true,alpha:false,powerPreference:'low-power'});renderer.setPixelRatio(1);renderer.outputColorSpace=T.SRGBColorSpace;
      scene=new T.Scene();scene.background=new T.Color();scene.fog=new T.Fog(0,33,108);
      predictedMesh=new T.MeshPhongMaterial({color:'#94b0c3',opacity:.47,transparent:true,depthWrite:false});
      predictedLine=new T.LineBasicMaterial({color:'#94b0c3',opacity:.47,transparent:true,depthWrite:false});
      camera=new T.PerspectiveCamera(50,1,.1,420);camera.up.set(0,0,1);models=createSceneModels(packed);
      // Sensor x-forward/y-right/z-up is left-handed. Reflect exactly once at
      // the render boundary; keep all observations and vehicle lamp sides intact.
      world=new T.Group();world.scale.y=-1;scene.add(world);egoPivot=new T.Group();world.add(egoPivot);
      const mapGeometry=new T.BufferGeometry();
      mapGeometry.setAttribute('position',new T.BufferAttribute(new Float32Array(24*12*6),3).setUsage(T.DynamicDrawUsage));
      mapGeometry.setDrawRange(0,0);
      mapContext=new T.LineSegments(mapGeometry,new T.LineBasicMaterial({color:'#7692a6',transparent:true,opacity:.55,depthWrite:false}));
      mapContext.frustumCulled=false;mapContext.userData.owned=true;world.add(mapContext);lastMapLines=null;
      const tickGeometry=new T.BufferGeometry();
      tickGeometry.setAttribute('position',new T.BufferAttribute(new Float32Array(12),3).setUsage(T.DynamicDrawUsage));
      wheelTicks=new T.LineSegments(tickGeometry,new T.LineBasicMaterial({color:'#3289c5'}));
      wheelTicks.userData.owned=true;wheelTicks.frustumCulled=false;egoPivot.add(wheelTicks);if(scenery)world.add(scenery);
      scene.add(new T.HemisphereLight('#fffcf7','#a5a5a6',1.68));const light=new T.DirectionalLight('#fffaf4',1.68);light.position.set(-8,-12,22);scene.add(light);
      hud=new T.Scene();hud.add(new T.HemisphereLight('#eff8ff','#556c88',2));hudCamera=new T.OrthographicCamera(0,1,1,0,1,1000);hudCamera.position.z=500;
      ground=new T.Mesh(new T.PlaneGeometry(600,600),new T.MeshBasicMaterial({color:'#e8edf5'}));ground.position.set(70,0,-.04);ground.userData.owned=true;scene.add(ground);
      // Fixed reusable geometry; no per-frame GPU allocations or shadow maps.
      shadow=new T.InstancedMesh(new T.PlaneGeometry(1,1),new T.ShaderMaterial({transparent:true,depthWrite:false,side:T.DoubleSide,
        vertexShader:'attribute float shade; varying vec2 p; varying float s; void main(){p=uv*2.-1.;s=shade;gl_Position=projectionMatrix*modelViewMatrix*instanceMatrix*vec4(position,1.);}',
        fragmentShader:'varying vec2 p;varying float s;void main(){float a=1.-smoothstep(.25,1.,dot(p*p,p*p));gl_FragColor=vec4(.024,.025,.029,.56*a*s);}' }),81);
      shadow.geometry.setAttribute('shade',new T.InstancedBufferAttribute(new Float32Array(81).fill(1),1).setUsage(T.DynamicDrawUsage));
      shadow.userData.owned=true;shadow.frustumCulled=false;shadow.renderOrder=20;world.add(shadow);
      for(let i=0;i<20;i++){
        const geometry=new T.BufferGeometry();geometry.setAttribute('position',new T.BufferAttribute(new Float32Array((256+18)*18),3).setUsage(T.DynamicDrawUsage));geometry.setDrawRange(0,0);
        const mesh=new T.Mesh(geometry,new T.MeshBasicMaterial({color:'#ffffff',side:T.DoubleSide,depthWrite:false,transparent:true,opacity:.9}));mesh.frustumCulled=false;mesh.renderOrder=i===16||i===17?-2:(i===19?17.5:i);world.add(mesh);ribbons.push(mesh);
      }
      const flowing=ribbons[RAINBOW];flowing.material.dispose();flowing.material=rainbowMaterial(T);
      flowing.geometry.setAttribute('side',new T.BufferAttribute(rainbowSides((256+18)*6),1));
      for(let i=0;i<12;i++){
        const g=new T.BufferGeometry();g.setAttribute('position',new T.BufferAttribute(new Float32Array(72),3).setUsage(T.DynamicDrawUsage));
        const node=new T.Mesh(g,new T.MeshBasicMaterial({color:'#e9bf72',side:T.DoubleSide}));node.userData.owned=true;node.frustumCulled=false;world.add(node);parkingNodes.push(node);
      }
      spaces=createParkingSpaces(T,doc);world.add(spaces.group);reverseGround=createReverseGround(T);world.add(reverseGround.group);nearGround=createNearGround(T);world.add(nearGround.group);
      tunnel=createTunnel();world.add(tunnel.group);facts=createRoadFacts();world.add(facts.group);routeMarks=createRouteMarks(T,doc);world.add(routeMarks.group);
      marks=createMotionMarks(T);world.add(marks.mesh);
      if(look==='device'){device=createDeviceLook(T);world.add(device.group);ground.visible=false;}
      return true;
    }catch{failed=true;dispose();lastStats={...lastStats,backend:'canvas-fallback'};return false;}
  }
  function markProximity(cue) {
    if(!cue){if(proximityMarker)proximityMarker.visible=distanceSprite.visible=false;return;}
    if(!proximityMarker){
      proximityMarker=new T.Mesh(new T.RingGeometry(.58,.75,40),new T.MeshBasicMaterial({side:T.DoubleSide,depthTest:true,depthWrite:false}));
      proximityMarker.userData.owned=true;proximityMarker.renderOrder=25;world.add(proximityMarker);
      const label=doc.createElement('canvas');label.width=192;label.height=64;
      const texture=new T.CanvasTexture(label);texture.colorSpace=T.SRGBColorSpace;
      distanceSprite=new T.Sprite(new T.SpriteMaterial({map:texture,depthTest:false,depthWrite:false}));
      distanceSprite.renderOrder=26;distanceSprite.scale.set(2.55,.85,1);distanceSprite.center.set(0,0);scene.add(distanceSprite);
    }
    proximityMarker.visible=distanceSprite.visible=true;proximityMarker.position.set(cue.x,cue.y,.08);
    distanceSprite.position.set(cue.x,-cue.y,1.65);
    proximityMarker.material.color.set(cue.color);
    const labelText=parkingDistanceText(cue);
    if(labelText!==distanceLabel){
      const texture=distanceSprite.material.map,label=texture.image,ctx=label.getContext('2d');
      ctx.fillStyle='#17232b';ctx.fillRect(0,0,label.width,label.height);
      ctx.font='bold 40px system-ui';ctx.textAlign='center';ctx.fillStyle='#ffffff';ctx.fillText(labelText,96,46);
      texture.needsUpdate=true;distanceLabel=labelText;
    }
  }
  function geometryAt(index,positions,color){
    const mesh=ribbons[index];const attribute=mesh.geometry.getAttribute('position');
    attribute.array.set(positions);attribute.needsUpdate=true;mesh.geometry.setDrawRange(0,positions.length/3);mesh.material.color?.set(color);mesh.visible=positions.length>0;
  }
  const clock=()=>target.performance?.now?.()??Date.now();
  function present(){
    if(ribbons[RAINBOW]?.visible)ribbons[RAINBOW].material.uniforms.phase.value=rainbowPhase(clock());
    renderer.autoClear=true;
    if(mapShown){
      // The surroundings are a backdrop. Detected vehicles and lanes are never hidden behind a building.
      renderer.render(surroundings.scene,camera);
      renderer.autoClear=false;renderer.clearDepth();
      const sky=scene.background;scene.background=null;ground.visible=false;
      renderer.render(scene,camera);
      scene.background=sky;ground.visible=true;
    }else renderer.render(scene,camera);
    renderer.autoClear=true;
  }
  function presentHud(){
    if(!hudShown)return;
    renderer.setViewport?.(0,0,renderWidth,renderHeight);renderer.autoClear=false;renderer.clearDepth();renderer.render(hud,hudCamera);renderer.autoClear=true;
  }
  function stopMap(){if(mapFrame!==null)(doc.defaultView||target).cancelAnimationFrame?.(mapFrame);mapFrame=null;}
  // The scene data arrives ten times a second. In between only the road moves on below the car.
  function animateMap(){
    const view=doc.defaultView||target;
    if(mapFrame!==null||!view.requestAnimationFrame)return;
    mapFrame=view.requestAnimationFrame(()=>{
      mapFrame=null;
      const now=clock();
      if(!mapShown||!active||closed||lost||!renderer||doc.hidden||now-mapRendered>700)return;
      if(now-mapPainted>=mapGap){
        mapPainted=now;
        try{if(!surroundings.place(now))return;present();presentHud();}catch{return;}
      }
      animateMap();
    });
  }
  /** Road between two outlines of the model, metres to the right. */
  function between(left,right){
    const out=[],at=(path,x)=>{for(let i=1;i<path.x.length;i++)if(path.x[i-1]<=x&&path.x[i]>=x)return path.y[i-1]+(path.y[i]-path.y[i-1])*(x-path.x[i-1])/(path.x[i]-path.x[i-1]||1);return NaN;};
    const near=[left?.y?.[0],at(right,left?.x?.[0])];
    if(left?.x?.[0]>=0&&left.x[0]<4&&near.every(finite)&&near[1]>near[0]){
      const [l,r]=near,b=left.x[0];for(const [x,y] of [[-12,l],[-12,r],[b,r],[-12,l],[b,r],[b,l]])out.push(x,y,.01);
    }
    for(let i=1;i<Math.min(left?.x?.length||0,256);i++){
      const a=left.x[i-1],b=left.x[i];if(!(a>=0&&b>a&&b<=100))continue;
      const p=[left.y[i-1],left.y[i],at(right,a),at(right,b)];if(!p.every(finite)||p[2]<=p[0]||p[3]<=p[1])continue;
      for(const [x,y] of [[a,p[0]],[a,p[2]],[b,p[3]],[a,p[0]],[b,p[3]],[b,p[1]]])out.push(x,y,.01);
      if(out.length>=(256+18)*18-36)break;
    }
    return out;
  }
  function ribbon(index,path,left,right,color,behind){geometryAt(index,roadRibbon(path,left,right,{behind}),color);}
  return {canvas,render(width,height,data,{night=false,rainbow=false,view=null,skin=null,lamps={},egoMotion={},enabled=true,imageSlots=[],quality='auto'}={}){
    active=enabled&&!doc.hidden;canvas.hidden=!active;if(!active)return false;
    if(!start()){canvas.hidden=true;return false;}
    try{
      if(renderWidth!==width||renderHeight!==height){renderer.setSize(width,height,false);renderWidth=width;renderHeight=height;}
      let palette=data.cluster && night?
        {sky:'#1c2b37',road:'#13212c',verge:'#1c303c',edge:'#547385',lane:'#a8c2d2',path:'#125758',near:'#166c70',chevron:'#6bd2cc'}:
        device?deviceColors(night):roadColors(night);
      const mapNow=clock(),mapWanted=!!surroundings&&!view?.parking&&!(data.parkFade>0)&&!(data.tunnel?.low>0)&&target.CarrotWebSettingsState?.vision_osm_world!==false
        &&target.CarrotVisionReplay?.status?.()?.active!==true;
      const outdoors={...palette,...outdoorColors(night)};
      mapShown=mapWanted&&surroundings.update(mapNow,{model:data.model,palette:outdoors,night,low:quality==='low'});
      if(mapShown)palette=outdoors;
      mapRendered=mapPainted=mapNow;mapGap=quality==='low'?50:33;
      // At speed look further down on the road, the way a navigation view does. Standing still keeps the normal view.
      // A vehicle behind already opens the view.
      const behind=(view?.rearPoints||[]).reduce((n,o)=>Math.max(n,-o.x),0);
      const raise=mapShown?clamp(surroundings.speed/9,0,1)*(1-clamp(behind/9,0,1)):0;
      mapRaise+=(raise-mapRaise)*(1-Math.exp(-clamp((mapNow-mapRaiseAt)/1000,0,.3)/.9));mapRaiseAt=mapNow;
      if(mapRaise>.002&&!view?.parking&&!view?.parkOrbit)view={...view,pitch:(finite(view?.pitch)?view.pitch:25)+9*mapRaise,distance:(finite(view?.distance)?view.distance:9)*(1+.55*mapRaise)};
      credit.update(mapShown);
      const spec=belowCeiling(sceneCamera(width,height,{...view,roadOverview:true,skinScale:skin?.scale}),view?.parking?0:data.tunnel?.low,height>width);camera.fov=spec.fov;camera.aspect=spec.aspect;camera.position.set(...spec.position);camera.lookAt(...spec.target);if(spec.bottomInset>0)camera.setViewOffset(width,spec.viewportHeight,0,0,width,height);
      else camera.clearViewOffset();
      camera.updateProjectionMatrix();renderer.setViewport?.(0,0,width,height);
      if(device)scene.background=device.sky(night);else scene.background.set(palette.sky);
      scene.fog.color.set(palette.sky);scene.fog.near=mapShown?surroundings.fog.near:33;scene.fog.far=mapShown?surroundings.fog.far:108;ground.material.color.set(palette.road);
      const cue=view?.parking ? (data.parkingCue===undefined ? parkingObservation(data) : data.parkingCue) : null;
      const lines=data.model&&!view?.parking&&!mapShown?data.mapLines:null;
      if(lines!==lastMapLines){
        lastMapLines=lines;
        const position=mapContext.geometry.getAttribute('position');
        let count=0;
        for(const [a,b] of (lines||[]).slice(0,24*12)){
          position.setXYZ(count++,a[0],a[1],.009);
          position.setXYZ(count++,b[0],b[1],.009);
        }
        mapContext.geometry.setDrawRange(0,count);position.needsUpdate=true;
      }
      markProximity(cue);
      updateVolume(data.environment,view?.parking===true);
      updateRanges(data.environment&&data.environmentRanges);
      updatePoints(data.environment&&data.environmentPoints,data.environmentMotion);
      if(rangeLines){
        rangeLines.position.set(data.environmentMotion?.x||0,data.environmentMotion?.y||0,0);
        rangeLines.rotation.z=data.environmentMotion?.angle||0;
      }
      if(volume){
        volume.position.set(data.environmentMotion?.x||0,data.environmentMotion?.y||0,0);
        volume.rotation.z=data.environmentMotion?.angle||0;
      }
      const covered=tunnel.update(view?.parking?null:data.tunnel,data.displayPath??data.model?.position,{night});
      facts.update(view?.parking||covered?null:data.facts,data.model?.position,{night});
      routeMarks.update(view?.parking||covered||view?.above>0?null:data.route,data.routeMoved);
      // Stripes take the place of the plain path while the car brakes, except on the way into another lane
      const way=data.displayPath??data.model?.position,stripes=data.stripes&&!rainbow&&!view?.parking&&!Number.isFinite(way?.laneChangeFrame)?data.stripes:null;
      const open=view?.above>0||!!view?.yaw; // the road beside and behind the car is in the picture
      const solid=1-STRIPED*Math.round((stripes?.level||0)*8)/8;
      const model=data.model, paintKey=JSON.stringify([data.paint??null,data.laneCodes??null,data.compactLanes??null,data.roadPaint?.map(r=>r.map(v=>Math.round(v*10)))??null]);
      if(!roadCache||roadCache.model!==model||roadCache.path!==data.displayPath||roadCache.paintKey!==paintKey||roadCache.night!==night||roadCache.rainbow!==rainbow||roadCache.steering!==data.steering||roadCache.map!==mapShown||roadCache.solid!==solid||roadCache.open!==open||roadCache.parking!==Boolean(view?.parking)){
        roadCache={model,path:data.displayPath,paintKey,night,rainbow,steering:data.steering,map:mapShown,solid,open,parking:Boolean(view?.parking)};
        for(const m of ribbons)m.visible=false;
        device?.update(model,data.displayPath??model?.position,{night,steering:data.steering===true,beam:!rainbow,solid,codes:data.laneCodes||[],paint:data.roadPaint,compact:data.compactLanes!==false,lanes:!view?.parking});
        if(model){
        if(!device)(model.roadEdges||[]).slice(0,2).forEach((p,i)=>{
          if(!mapShown)ribbon(16+i,p,i===0?-22:.08,i===0?-.08:22,palette.verge,true);
          ribbon(i,p,-.07,.07,palette.edge,true);
        });
        if(mapShown){
          // What the camera sees as road is road, also where the map is a little off.
          const seen=(model.laneLines||[]).slice(0,4).filter((_,i)=>(model.laneLineProbs?.[i]??0)>.5);
          const [left,right]=model.roadEdges?.length>=2?model.roadEdges:[seen[0],seen.at(-1)];
          if(left&&right&&left!==right)geometryAt(16,between(left,right),palette.road);
        }
        if(!device)(model.laneLines||[]).slice(0,4).forEach((p,i)=>{
          if((model.laneLineProbs?.[i]??0)<=.3)return;
          const paint=paintStripes(data.paint?.[i],i,palette.lane);
          paint.offsets.forEach((offset,j)=>{
            const index=j?12+i:i+2;
            const style=stripePattern(data.paint?.[i],j);
            if(style==='dashed'||style==='dots')geometryAt(index,dashedRibbon(p,offset-.065,offset+.065,style==='dots'),paint.color);
            else ribbon(index,p,offset-.055,offset+.055,style==='boundary'?palette.edge:paint.color,open);
          });
        });
        const path=view?.parking?null:(data.displayPath??model.position);
        if(rainbow)ribbon(RAINBOW,path,-WIDTH*GLOW,WIDTH*GLOW,null,false);
        else if(!device){ribbon(6,path,-.83,.83,palette.path,false);geometryAt(19,nearPathSurface(path),palette.near);}
        if(!rainbow&&!device||Number.isFinite(path?.laneChangeFrame))geometryAt(18,pathChevrons(path),palette.chevron);
      }
      }
      for(const [i,node] of parkingNodes.entries()){
        const positions=node.geometry.attributes.position;
        node.visible=Boolean(parkingOutline(data.parking?.[i]?.corners,positions.array));
        if(node.visible)positions.needsUpdate=true;
      }
      spaces.update(view?.parking?[]:data.spaces,{night,ego:skin?.scale?.[0]||1});
      reverseGround.update(view?.parking||data.parkFade>0?null:data.reverse,{night,ego:skin?.scale?.[0]||1});
      const visible=new Set(),objects=sceneTargets(data);
      const lodCounts=[0,0,0],frameTime=target.performance?.now?.()??Date.now();
      // Very close vehicles press ours a little, and no two bodies are drawn into each other
      const roomy=view?.parking||data.parkFade>0,shownAt=o=>view?.parking?o.x:o.parked?parkedX(o.x,skin?.scale?.[0]||1):displayX(o.x,o.kind,{ego:skin?.scale?.[0]||1});
      const near=roomy?[]:objects.filter(o=>o.origin!=='device_signal'&&Math.abs(o.x)<16&&Math.abs(o.y)<5),pressedAt=new Map();
      const places=squeeze.update(near.map(o=>{const long=o.kind==='truck'||o.kind==='bus',narrow=['bicycle','motorcycle','person'].includes(o.kind);
        return {x:shownAt(o),y:o.y,half:long?4:narrow?.95:2.35,width:long?1.25:narrow?.38:.92};}),
        {rear:-2.35*(skin?.scale?.[0]||1),front:2.35*(skin?.scale?.[0]||1),width:.95*(skin?.scale?.[1]||1)},clamp((frameTime-squeezedAt)/1000,0,.2));squeezedAt=frameTime;
      if(roomy)squeeze.reset();
      near.forEach((o,i)=>pressedAt.set(o,places[i]));
      const press=squeeze.now;egoPivot.position.set(press.along,press.side,0);egoPivot.scale.set(1-press.short,1-press.slim,1);
      nearGround.update(roomy?null:data.near,{night,ego:skin?.scale?.[0]||1,side:press.side,along:press.along});
      const marked=[];let shadowCount=0;placeShadow(shadowCount++,press.along,press.side,0,5.2*(skin?.scale?.[0]||1),2.4*(skin?.scale?.[1]||1));
      for(const [i,o] of objects.entries()){
        const key=o.trackingId!==undefined?o.id:`${o.source||'observation'}:${o.id??i}:${o.kind}`;visible.add(key);let node=objectNodes.get(key);
        if(node){fader.restore(node);dimmer.restore(node);}
        if(o.origin==='device_signal'){
          const signal=signalModel(o),kind='signalHead:'+signal.color;
          if(node&&node.userData.poolKind!==kind)changeKind(node,kind);
          if(!node){node=acquire(kind);objectNodes.set(key,node);}
          node.position.set(o.x,o.y,o.height);
          node.rotation.x=o.horizontal?Math.PI/2:0;
          node.scale.setScalar(Math.max(1,Math.min(3.4,o.x*.045)));
          if(node.children[1])node.children[1].position.z=(1-signal.index)*.5;
          continue;
        }
        const modelKind=roadModelKind(o);
        const fallback=['sedan','suv','mpv','pickup'].includes(modelKind)?'car':modelKind==='cone'?'traffic cone':(modelKind||o.kind);
        if(node&&node.userData.poolKind!==fallback)changeKind(node,fallback);
        if(!node){node=acquire(fallback);objectNodes.set(key,node);}
        const shownX=shownAt(o),shownY=pressedAt.get(o)??o.y;
        node.position.set(shownX,shownY,0);node.rotation.z=displayHeading(o);appearance(node,o.state==='predicted');
        if(modelKind)library.ensure();
        const level=roadModelLod(Math.hypot(o.x,o.y),quality==='low',node.userData.roadLod);
        const asset=modelKind&&library.get(modelKind,level);
        if(asset){
          let mesh=node.children[0];
          if(!mesh.isMesh){node.remove(mesh);mesh=new T.Mesh(asset.geometry,asset.material);node.add(mesh);}
          mesh.geometry=asset.geometry;
          const material=nearPathCar(o,model?.position)?library.focus:asset.material;
          if(o.state==='predicted'){mesh.userData.confirmedMaterial=material;mesh.material=predictedMesh;}else mesh.material=material;
          node.userData.roadLod=level;lodCounts[level]++;
          const size=['sedan','suv','mpv','pickup','bus','truck'].includes(modelKind)?metricSize(o):null;
          const gain=node.userData.sizeAt===undefined?1:1-Math.exp(-Math.max(0,frameTime-node.userData.sizeAt)/150);
          node.userData.sizeAt=frameTime;
          for(const [axis,dim] of [['x','length'],['y','width'],['z','height']]){
            const scale=size?size[dim]/asset.size[axis]:1;
            node.scale[axis]+=gain*(scale-node.scale[axis]);
          }
        }else if(fallback==='car'&&o.state!=='predicted'){
          const mesh=node.children[0];mesh.userData.neutralPaint??=mesh.material;
          if(!highlightedCar){highlightedCar=mesh.material.clone();highlightedCar.color.setRGB(1.12,1.12,1.12);}
          mesh.material=nearPathCar(o,model?.position)?highlightedCar:mesh.userData.neutralPaint;
        }
        if(o.state!=='predicted'&&['car','truck','bus','motorcycle','bicycle','person'].includes(o.kind)){
          const long=o.kind==='truck'||o.kind==='bus',narrow=['bicycle','motorcycle','person'].includes(o.kind);
          placeShadow(shadowCount++,shownX,shownY,node.rotation.z,long?8:narrow?1.6:4.9,long?2.9:narrow?.85:2.2,finite(o.opacity)?o.opacity:1);
        }
        if(o.mark>.02||o.line>1.5||data.around?.on&&o.kind!=='traffic light'&&o.kind!=='stop sign'){
          const long=o.kind==='truck'||o.kind==='bus',narrow=['bicycle','motorcycle','person'].includes(o.kind);
          marked.push({x:shownX,y:shownY,turn:node.rotation.z,half:long?4:narrow?1:2.35,width:long?1.25:narrow?.4:.95,line:o.line,way:o.way,mark:o.mark,opacity:finite(o.opacity)?o.opacity:1});
        }
        dimmer.apply(node,o.parked?1:o.still,night);
        fader.apply(node,o.opacity);
      }
      marks.update(view?.parking||data.parkFade===1?{}:{stripes,front:2.45*(skin?.scale?.[0]||1),at:x=>pathLateral(way,x)??NaN,end:Math.min(100,way?.x?.at?.(-1)??0),
        color:deviceColors(night)[data.steering===true?'near':'path'].slice(1).match(/../g).map(v=>parseInt(v,16)/255),actors:marked,night,
        slot:data.slot?{...data.slot,x:2.35*(skin?.scale?.[0]||1)+data.slot.ahead}:null,
        zones:(data.zones||[]).filter(z=>z.side!==data.slot?.side).map(z=>({...z,x:2.35*(skin?.scale?.[0]||1)+ZONE_AT})),
        extra:data.around?.on?surroundingQuads({...data.around,actors:marked,model,front:2.35*(skin?.scale?.[0]||1),night}):[]});
      shadow.count=shadowCount;shadow.instanceMatrix.needsUpdate=shadow.geometry.attributes.shade.needsUpdate=true;
      for(const [key,node] of objectNodes)if(!visible.has(key))release(key,node);
      const surface=data.cluster?data.clusterMesh:localScene&&skin&&doc.defaultView?drivingSurface(doc,skin.id):null;
      const detailed=clusterBody.update(surface,skin,lamps,camera.position,data.parts,egoMotion,frameTime);
      const cuv=detailed||egoModel.update({skin,lamps,quality,range:spec.range,at:frameTime,...egoMotion});
      if(cuv){
        if(ego!==cuv){if(ego)egoPivot.remove(ego);egoPivot.add(cuv);ego=cuv;egoKey='';}
      }else{
        const nextKey=[skin?.id,skin?.paint,lamps.brake,lamps.left,lamps.right,lamps.lowBeam,lamps.highBeam].join('/');
        if(!ego||nextKey!==egoKey){if(ego)egoPivot.remove(ego);ego=models.get('ego',{skin,lamps});egoPivot.add(ego);egoKey=nextKey;}
      }
      const ticks=view?.parking?parkingWheelTicks(egoMotion.steer,skin?.scale):[];
      wheelTicks.visible=!!ticks.length;
      if(wheelTicks.visible){
        const attr=wheelTicks.geometry.attributes.position;
        ticks.forEach(([x,y,endX,endY],i)=>{attr.setXYZ(i*2,x,y,.12);attr.setXYZ(i*2+1,endX,endY,.12);});
        attr.needsUpdate=true;
      }
      egoPivot.rotation.set(-(egoMotion.attitude?.roll||0),-(egoMotion.attitude?.pitch||0),0,'YXZ');
      if(data.parkFade>0){
        studio??=createParkedStudio(scene,world,egoPivot,shadow);
        studio.render(renderer,camera,data.parkFade,night,device?.tones(night));
      }else{
        studio?.restore();
        present();
      }
      const drawCalls=renderer.info.render.calls,triangles=renderer.info.render.triangles;
      const imageKeys=new Set();hudCamera.right=width;hudCamera.top=height;hudCamera.updateProjectionMatrix();
      const indicators=view?.parking?[]:signalSlots(data.signals||[],width,height);
      for(const [i,slot] of indicators.entries()){
        const kind='signalHead:'+slot.color,key=kind+':'+i;
        imageKeys.add(key);
        let node=hudNodes.get(key);
        if(!node){node=models.get(kind);hudNodes.set(key,node);hud.add(node);}
        node.position.set(slot.x,height-slot.y,0);node.scale.setScalar(slot.size);
        node.rotation.set(0,Math.PI/2-.14,slot.horizontal?Math.PI:Math.PI/2,'ZYX');
        if(node.children[1])node.children[1].position.z=(1-slot.index)*.5;
      }
      for(const slot of imageSlots.slice(0,5)){
        if(!['traffic light','stop sign','bird','crosswalk','traffic cone'].includes(slot.kind)||![slot.x,slot.y,slot.size].every(finite))continue;
        imageKeys.add(slot.kind);let node=hudNodes.get(slot.kind);if(!node){node=models.get(slot.kind);hudNodes.set(slot.kind,node);hud.add(node);}
        node.position.set(slot.x,height-slot.y,0);node.scale.setScalar(slot.size);node.rotation.set(-.9,0,-.4);
      }
      for(const [key,node] of hudNodes)if(!imageKeys.has(key)){hud.remove(node);hudNodes.delete(key);}
      hudShown=hudNodes.size>0;presentHud();
      if(mapShown&&surroundings.speed>.3)animateMap();
      lastStats={backend:'webgl2',tunnel:covered,parkingObservation:cue,egoModel:detailed?skin.id:cuv?'generic-cuv':skin?.id||'fallback',modelLibrary:library.status,packedTemplates:packed?.size||0,lodCounts,objects:objects.length,classified:objects.filter(o=>o.kind!=='unknown').length,unknown:objects.filter(o=>o.kind==='unknown').length,imageIcons:hudNodes.size,width,height,drawCalls,triangles,allocated,reused,discarded,pooled,geometries:renderer.info.memory?.geometries??null,textures:renderer.info.memory?.textures??null,map:surroundings?{shown:mapShown,...surroundings.snapshot()}:null};canvas.dataset.renderer='webgl2';return true;
    }catch{failed=true;dispose();canvas.hidden=true;lastStats={...lastStats,backend:'canvas-fallback'};return false;}
  },pause(){active=mapShown=false;stopMap();credit.update(false);canvas.hidden=true;},snapshot:()=>({...lastStats,environmentPoints:active&&!lost&&renderer&&lastPoints?lastPoints.length/3:0,environmentRanges:active&&!lost&&renderer&&lastRanges?lastRanges.length/6:0,environmentCells:active&&!lost&&renderer?volume?.count||0:0}),destroy(){closed=true;stopMap();surroundings?.dispose();credit.remove();egoModel.dispose();library.dispose();canvas.removeEventListener('webglcontextlost',contextLost);canvas.removeEventListener('webglcontextrestored',contextRestored);volume?.dispose();dispose();canvas.remove();}};
}
