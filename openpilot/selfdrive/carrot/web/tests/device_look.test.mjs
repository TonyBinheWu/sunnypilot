import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {deviceColors,deviceStrips,edgeTrust,measured} from '../src/features/drive/contents/vision/hud/device_look.js';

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
