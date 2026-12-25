import assert from 'node:assert/strict';
import test from 'node:test';
import {REAR_FRAMING,createRearFraming} from '../src/features/cockpit/rear_framing.js';
import {sceneCamera,sceneProjection} from '../src/features/cockpit/scene_camera.js';
import {displayX} from '../src/features/cockpit/spacing.js';
import {cockpitTraffic} from '../src/features/cockpit/traffic.js';
import {sceneTargets} from '../src/features/drive/contents/vision/hud/scene_3d.js';

const run=(frame,tracks,from,to)=>{let out;for(let t=from;t<=to;t+=100)out=frame(tracks,t);return out;};

test('vehicles directly behind and beside them reach the 3D scene',()=>{
  const tracks=cockpitTraffic(null,null,{},1000,[],null,[[-9,0],[-14,3.3],[-21,-3.4],[-55,3.2],[-61,0]],[]);
  const shown=sceneTargets({tracks});
  assert.deepEqual(shown.map(o=>[o.x,o.y]),[[-9,0],[-14,3.3],[-21,-3.4],[-55,3.2]]);
  assert.ok(shown.every(o=>o.rearRadar&&o.nativeVehicleMarker));
});

test('the view opens smoothly for a follower and keeps steady while it is there',()=>{
  const frame=createRearFraming(),car={x:-9,y:0,rearRadar:true},at=displayX(-9);
  assert.deepEqual(run(frame,[car],0,500),[],'a single measurement does not move the camera');
  let last=0;
  for(let t=600;t<3000;t+=100){
    const depth=-(frame([car],t)[0]?.x||0);
    assert.ok(depth>=last&&depth-last<=.81);last=depth;
  }
  assert.equal(last,-at);
  assert.equal(frame([{...car,x:-5}],3000)[0].x,at,'closing in does not pump the camera');
  assert.equal(frame([],6500)[0].x,at,'a short gap keeps the view');
  assert.deepEqual(run(frame,[],6600,14000),[]);
});

test('a distant follower does not move the camera back',()=>{
  const frame=createRearFraming();
  assert.deepEqual(run(frame,[{x:-REAR_FRAMING-3.5,y:0,rearRadar:true},{x:20,y:0}],0,5000),[]);
});

test('a follower at the framing distance is inside the picture',()=>{
  for(const [w,h] of [[1280,720],[412,820],[671,664]]){
    const rearPoints=run(createRearFraming(),[{x:-12,y:0,rearRadar:true}],0,5000);
    const [x,y]=sceneProjection(w,h,{distance:7.2,pitch:25,roadOverview:true,rearPoints})(-12,0,.7);
    assert.ok(x>0&&x<w&&y>0&&y<h,`${w}x${h}: ${x},${y}`);
    assert.ok(sceneCamera(w,h,{distance:7.2,pitch:25,roadOverview:true,rearPoints}).range<40);
  }
});

test('short gaps between two updates do not keep the view closed',()=>{
  const frame=createRearFraming(),car={x:-11.6,y:0,rearRadar:true};let out;
  for(let t=0;t<4000;t+=50)out=frame(t%250<150?[car]:[],t);
  assert.equal(out[0].x,displayX(-11.6));
  const rare=createRearFraming();
  for(let t=0;t<8000;t+=50)assert.deepEqual(rare(t%1000<100?[car]:[],t),[]);
});
