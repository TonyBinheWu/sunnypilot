import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {LANE,createLaneMarkings,deviceColors,deviceLanes,devicePaint,deviceStrips,edgeTrust,measured} from '../src/features/drive/contents/vision/hud/device_look.js';

const line=(y,n=20)=>({x:Array.from({length:n},(_,i)=>i*5),y:Array(n).fill(y)});
const model={roadEdges:[line(-5),line(5)],roadEdgeStds:[.2,.2]};

test('the colours are those of the device',()=>{
  const python=readFileSync(new URL('../../../ui/onroad/scene_ground.py',import.meta.url),'utf8');
  const pair=name=>python.match(new RegExp('^'+name+' = \\(0x(\\w{6}), 0x(\\w{6})\\)','m')).slice(1).map(c=>'#'+c.toLowerCase());
  assert.deepEqual([deviceColors(false).road,deviceColors(true).road],pair('ROAD'));
  assert.deepEqual([deviceColors(false).edge,deviceColors(true).edge],pair('CURB'));
  assert.deepEqual([deviceColors(false).verge,deviceColors(true).verge],pair('GROUND'));
  assert.equal(deviceColors(false).lane,'#'+python.match(/^LINE = 0x(\w{6})/m)[1].toLowerCase());
  assert.equal(deviceStrips(model,line(0),{steering:true}).light[0].color,'#'+python.match(/BEAM_ON, BEAM_OFF = 0x(\w{6})/)[1].toLowerCase());
});

test('road, ground and curbs follow the measured edges and fade out',()=>{
  const {ground}=deviceStrips(model,line(0),{trust:[1,1]});
  assert.equal(ground.length,5);
  const [road,left]=ground;
  assert.deepEqual(road.rows[0].slice(0,5),[-12,-5,0,5,0]);
  assert.ok(left.rows.every(r=>r[3]<r[1]&&r[6]===0));
  assert.equal(left.rows.at(-1)[5],0);
  assert.equal(deviceStrips(model,line(0),{trust:[0,1]}).ground.length,2);  // no road surface with one doubtful side
  assert.equal(deviceStrips(null,null).ground.length,0);
});

test('the beam ends with the path and leaves the rainbow alone',()=>{
  const {light}=deviceStrips(model,line(1),{});
  assert.equal(light.length,3);
  assert.ok(light[0].rows[0][5]>.9&&light[0].rows.at(-1)[5]===0);
  assert.equal(deviceStrips(model,line(1),{beam:false}).light.length,0);
});

test('damaged lines and doubtful edges are not drawn',()=>{
  assert.deepEqual(measured({x:[0,5,NaN],y:[0]},100),[]);
  assert.deepEqual(measured({x:[0,5,3,9],y:[1,1,1,1]},100).map(p=>p[0]),[-12,0,5]);
  assert.deepEqual([edgeTrust(.2),edgeTrust(1.2),edgeTrust(-1),edgeTrust(NaN)],[1,0,0,0]);
});

test('the driving view of the cockpit has neither the map beside it nor its streets',()=>{
  const cab=readFileSync(new URL('../src/entries/cab.js',import.meta.url),'utf8');
  assert.match(cab,/createDrivingScene3D\(document,window,\{localScene:true,look:'device'\}\)/);
  assert.match(cab,/function showMap\(\)\{[^\n]*:panel==='scene'&&sceneFrames>=SCENE_READY;\}/);
  assert.match(cab,/spaces:intentFeed\.spaces\(\)/);
  assert.match(readFileSync(new URL('../src/features/drive/contents/vision/hud/scene_3d.js',import.meta.url),'utf8'),/look!=='device'\?createOsmWorld/);
});

const X=[0,10,20,40,80,110],lane=y=>({x:X,y:X.map(()=>y)}),lanes=(more={})=>({laneLines:[lane(-5.1),lane(-1.7),lane(1.7),lane(5.1)],laneLineProbs:[.9,.95,.95,.4],roadEdges:[lane(-6),lane(6)],roadEdgeStds:[.1,.9],timestampEof:1e9,...more});
const mid=s=>(s.rows[0][1]+s.rows[0][3])/2,wide=s=>s.rows[0][3]-s.rows[0][1],front=list=>list.filter(s=>s.rows.at(-1)[0]>0);

test('the lines on the road are those of the device',()=>{
  const source=readFileSync(new URL('../../../ui/onroad/reality_scene.py',import.meta.url),'utf8'),marks=readFileSync(new URL('../../../ui/road_markings.py',import.meta.url),'utf8');
  assert.equal(LANE.dash,Number(/LANE_DASH_LENGTH_M = ([\d.]+)/.exec(marks)[1]));assert.equal(LANE.gap,Number(/LANE_DASH_GAP_M = ([\d.]+)/.exec(marks)[1]));
  assert.match(source,/samples, \.12, alpha \/\/ 2, color, -\.30 if i == 1 else \.30/);assert.match(source,/max_distance = 25\. if weak else 110\./);assert.match(source,/min\(alpha, 125\) if close_view else alpha/);
  // yellow dashes on the left, a white double line on the right
  const out=front(deviceLanes(lanes(),{codes:[null,20,14,null]}));
  const yellow=out.filter(s=>s.color==='#ffcd42'),right=out.filter(s=>mid(s)>1&&mid(s)<3);
  assert.equal(yellow.length,12);assert.equal(yellow[0].rows[0][0],0);assert.ok(yellow.every(s=>s.rows.at(-1)[0]-s.rows[0][0]<=5.2+1e-9&&Math.abs(mid(s)+1.7)<1e-9));assert.ok(Math.abs(yellow[1].rows[0][0]-9.4)<1e-9);
  assert.deepEqual(right.map(s=>[Math.round(mid(s)*100)/100,Math.round(s.rows[0][5]*1000)/1000]),[[2,.475],[1.7,.95]]);
  assert.ok(right.every(s=>Math.abs(wide(s)-.12)<1e-9));
  // below one half nothing is drawn, an unsure edge neither
  assert.ok(!out.some(s=>Math.abs(mid(s)-5.1)<.1||Math.abs(mid(s)-6)<.1));assert.equal(out.filter(s=>Math.abs(mid(s)+6)<.01).length,1);
  // unknown paint is dim on a C4, a C3X shows how sure the model is and no types
  const plain=front(deviceLanes(lanes(),{codes:[]})).find(s=>Math.abs(mid(s)-1.7)<.01);assert.ok(Math.abs(plain.rows[0][5]-125/255)<1e-9);
  const c3x=front(deviceLanes(lanes(),{codes:[null,20,14,null],compact:false}));assert.ok(c3x.every(s=>s.color==='#868d94'));assert.ok(c3x.some(s=>s.rows[0][5]===.95));
  assert.equal(deviceLanes(null).length,0);
});

test('a stripe that we cross stays while the model is unsure of it',()=>{
  const follow=createLaneMarkings(),meta={laneChangeState:'laneChangeStarting'},stds=[.1,.1,.1,.1];
  assert.equal(follow(lanes({laneLineStds:stds,meta})).size,0);
  const weak=lanes({laneLineStds:stds,meta,timestampEof:1.05e9,laneLineProbs:[.9,.3,.95,.4]});
  const continued=follow(weak);assert.deepEqual([...continued],[1]);
  const shown=front(deviceLanes(weak,{continued})).find(s=>Math.abs(mid(s)+1.7)<.01);assert.ok(shown.rows.at(-1)[0]<=25);assert.ok(Math.abs(shown.rows[0][5]-100/255)<1e-9);
  assert.equal(createLaneMarkings()(weak).size,0);
});

test('painted lines that the camera saw lie along the edge or lane they belong to, in their own colour',()=>{
  const xs=Array.from({length:33},(_,i)=>i*3),line=y=>({x:xs,y:xs.map(x=>y+x*x/2000)});
  const model={laneLines:[-5.1,-1.7,1.7,5.1].map(line),laneLineProbs:[.9,.9,.9,.9],roadEdges:[line(-7),line(4)],roadEdgeStds:[.2,.2]};
  const [red,...rest]=devicePaint(model,[[5,2,-6,26,-.2]]);assert.equal(rest.length,0);assert.equal(red.color,'#e65052');
  assert.ok(Math.abs(red.rows[0][0]+6)<1e-9&&Math.abs(red.rows.at(-1)[0]-26)<1e-9);
  for(const [x,l,,r] of red.rows){assert.ok(Math.abs(r-l-.16)<1e-9);if(x>=0)assert.ok(Math.abs((l+r)/2-(4+x*x/2000-.2))<.02);}
  assert.equal(devicePaint(model,[[2,0,4,12,0]]).length,1);assert.equal(devicePaint(model,[[2,0,4,12,0]],{codes:[null,10,11,null]}).length,0); // its type is drawn already
  assert.equal(devicePaint({...model,roadEdgeStds:[.2,.8]},[[5,2,4,30,0]]).length,0);assert.equal(devicePaint(null,[[5,2,4,30,0]]).length,0);assert.equal(devicePaint(model,null).length,0);
});
