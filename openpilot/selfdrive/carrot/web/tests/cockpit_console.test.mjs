import test from 'node:test';
import assert from 'node:assert/strict';
import {consoleGesture} from '../src/features/cockpit/console.js';
import {readAppearance} from '../src/features/cockpit/appearance.js';
import {resolveVehicleSkin} from '../src/features/cockpit/vehicle.js';
import {tractionBatteryPercent} from '../src/features/cockpit/panorama.js';

test('horizontal paging and vertical quick controls reject taps and ambiguous drags',()=>{
  assert.equal(consoleGesture(-100,20,'home'),'apps');
  assert.equal(consoleGesture(90,-20,'apps'),'close');
  assert.equal(consoleGesture(0,80,'top'),'quick');
  assert.equal(consoleGesture(-10,-70,'quick'),'close');
  for (const area of ['home','top','apps','quick','scene','map']){
    assert.equal(consoleGesture(3,4,area),null);
    assert.equal(consoleGesture(-74,78,area),null);
  }
  assert.equal(consoleGesture(-100,0,'map'),null);
  assert.equal(consoleGesture(0,100,'scene'),null);
});
test('wide dark default respects explicit appearance and legacy preferences',()=>{
  assert.equal(readAppearance({getItem:()=>null},'dark'),'dark');
  for (const value of ['light','auto','dark']) assert.equal(readAppearance({getItem:()=>value},'dark'),value);
  assert.equal(readAppearance({getItem:key=>key.endsWith('_night')?'false':null},'dark'),'light');
});
test('home identity and energy for Kia models use only fresh, identified EV gauges',()=>{
  for(const id of ['ev6','ev9','sorento']){
    const skin=resolveVehicleSkin({CarName:'KIA '+id.toUpperCase()});
    assert.equal(skin.id,id);
    const car={canValid:true,fuelGauge:.78};
    assert.equal(tractionBatteryPercent(car,skin,0,50),id==='sorento'?null:78);
    assert.equal(tractionBatteryPercent(car,skin,0,501),null);
  }
});

test('projection layout keeps explicit instrument preferences and handles the AA content rectangle',async()=>{
  const {clusterChoice,PANORAMA_MEDIA}=await import('../src/features/cockpit/panorama.js');
  assert.equal(clusterChoice(null,true),'kia');
  assert.equal(clusterChoice(null,false),'standard');
  assert.equal(clusterChoice('standard',true),'standard');
  assert.equal(clusterChoice('kia',false),'kia');
  const matches=(w,h)=>PANORAMA_MEDIA.split(',').some(rule=>{
    const [width,height,x,y]=rule.match(/\d+/g).map(Number);
    return w>=width && h>=height && w*y>=h*x;
  });
  for (const [width,height] of [[1125,452],[956,384],[1195,480],[778,357],[800,320],[1920,720]]) {
    assert.ok(matches(width,height));
  }
  assert.ok(!matches(390,844) && !matches(1024,768) && !matches(700,280));
});
