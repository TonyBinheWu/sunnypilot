import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {createCurveSwitches} from '../src/features/navigator/curve_switches.js';

function element(){
  const attributes={};
  return {children:[],textContent:'',disabled:false,append(...nodes){this.children.push(...nodes);},get lastChild(){return this.children.at(-1);},
    setAttribute(k,v){attributes[k]=v;},getAttribute(k){return attributes[k];}};
}
function setup(values,write=(name,value)=>{values[name]=value;}){
  const host=element(),calls=[];
  const fetcher=async(url,options)=>{
    calls.push([url,options?.method||'GET']);
    if(options?.method==='POST'){const {name,value}=JSON.parse(options.body);write(name,value);}
    return {ok:true,json:async()=>({ok:true,values:{...values}})};
  };
  const switches=createCurveSwitches({createElement:element},host,(ko,en)=>en,fetcher),box=host.children[0];
  return {switches,calls,vision:box.children[0],map:box.children[1],note:box.children[2]};
}

test('both switches show and change what the device has saved',async()=>{
  const values={SunnyVisionCurve:0,SunnyMapCurve:1},s=setup(values);
  assert.equal(s.vision.disabled,true);
  await s.switches.refresh();
  assert.deepEqual([s.vision,s.map].map(b=>b.getAttribute('aria-checked')),['false','true']);
  await s.vision.onclick();
  assert.equal(values.SunnyVisionCurve,1);
  assert.equal(s.vision.getAttribute('aria-checked'),'true');
  assert.match(s.note.textContent,/small model/);
});

test('a change the device did not keep is not shown as done',async()=>{
  const s=setup({SunnyVisionCurve:0,SunnyMapCurve:0},()=>{});
  await s.switches.refresh();await s.map.onclick();
  assert.equal(s.map.getAttribute('aria-checked'),'false');
  assert.match(s.note.textContent,/did not confirm/);
  assert.equal(s.map.disabled,false);
});

test('the web page and the cockpit both have the menu',()=>{
  for(const page of ['navigation.html','navigator.html'])
    assert.match(readFileSync(new URL('../'+page,import.meta.url),'utf8'),/<details id="mapConfig" data-curves/);
});
