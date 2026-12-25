import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {CYCLE,FLOW,GLOW,rainbowColor,rainbowHue,rainbowSides} from '../src/features/drive/contents/vision/hud/rainbow_path.js';
import {roadRibbon} from '../src/features/drive/contents/vision/hud/scene_3d.js';

test('the colors change along the path and run ahead',()=>{
  assert.ok(Math.abs(rainbowHue(5,1000)-rainbowHue(5+CYCLE,1000))<1e-9);
  assert.ok(Math.abs(rainbowHue(10,1000)-rainbowHue(10+FLOW*.5,1500))<1e-9);
  assert.equal(new Set([0,5,10,15,20,25,30].map(x=>rainbowColor(x,0))).size,7);
  for(const now of [NaN,undefined,1e12])assert.ok(rainbowHue(3,now)>=0&&rainbowHue(3,now)<1);
});

test('the soft edge follows the corners of the ribbon',()=>{
  const points=roadRibbon({x:[0,5,10],y:[0,0,0]},-1,1),sides=rainbowSides(points.length/3);
  for(let i=0;i<sides.length;i++)assert.equal(Math.sign(points[i*3+1]),sides[i]);
});

test('the device flows the same way',()=>{
  const python=readFileSync(new URL('../../../ui/onroad/scene_rainbow.py',import.meta.url),'utf8');
  for(const [name,value] of Object.entries({CYCLE,FLOW,GLOW}))assert.equal(Number(python.match(new RegExp(`^${name} = ([\\d.]+)`,'m'))[1]),value);
});
