import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {displayX} from '../src/features/cockpit/spacing.js';

const EGO=4.7,CAR=4.6;
test('the gap on the screen is the measured one, ahead and behind, also for enlarged cars',()=>{
  for(const [ego,other] of [[1,1],[1.2,1],[1.65,1.45]]){
    const half=EGO*ego/2,theirs=CAR*other/2;
    for(const gap of [0,1,4.6,30]){
      const ahead=displayX(gap,'car',{ego,other}),behind=displayX(-(EGO+gap+CAR/2),'car',{ego,other});
      assert.ok(Math.abs(ahead-theirs-half-gap)<1e-9);
      assert.ok(Math.abs(-behind-theirs-half-gap)<1e-9);
    }
  }
  assert.ok(displayX(4,'truck')>displayX(4,'car'));
});

test('a passing vehicle moves steadily from one end to the other',()=>{
  let last=displayX(-20.1);
  for(let x=-20;x<=20;x+=.1){const shown=displayX(x);assert.ok(shown>last&&shown-last<.25);last=shown;}
});

test('the device uses the same lengths',()=>{
  const python=readFileSync(new URL('../../../ui/onroad/scene_spacing.py',import.meta.url),'utf8'),js=readFileSync(new URL('../src/features/cockpit/spacing.js',import.meta.url),'utf8');
  assert.equal(Number(python.match(/EGO_LENGTH = ([\d.]+)/)[1]),Number(js.match(/EGO=([\d.]+)/)[1]));
  for(const [,kind,value] of python.matchAll(/'(\w+)': ([\d.]+)/g))assert.equal(Number(js.match(new RegExp(kind+':([\\d.]+)'))[1]),Number(value),kind);
});
