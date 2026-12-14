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
