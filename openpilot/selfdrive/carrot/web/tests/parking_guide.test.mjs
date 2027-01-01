import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createParkingGuide,guidePicture,guideStep,guideWheel,readGuide,REASONS} from '../src/features/cockpit/parking_guide.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const base={phase:'steer',pose:[3.7,-5.3,-1.57],start:[3.7,-5.3,-1.57],way:[[3.7,-5.3,-1.57],[0,0,0]],width:2.5,depth:5.2,base:2.9,row:[[0,2.5,0,5.2,true],[0,-2.5,0,5.2,false]],
  angle:0,target:-455,full:true,steady:false,left:null,swing:1,close:false,zones:[0,0,0,0,0,0],crooked:false};
const g=extra=>readGuide({...base,...extra});

test('only a complete answer is shown',()=>{
  assert.equal(readGuide(null),null);assert.equal(readGuide({phase:'fly'}),null);
  for(const bad of [{pose:[1,2]},{pose:[1,2,NaN]},{way:null},{target:'x'}])assert.equal(g(bad),null);
  assert.deepEqual(readGuide({phase:null,ended:'<b>',offers:[3,'x'],reason:'near'}),{phase:null,ended:null,reason:'near',offers:[3]});
});

test('each step says what to do now',()=>{
  assert.equal(guideStep(g(),'drive').title,'停，往右打到底');assert.equal(guideStep(g(),'drive').ask,'reverse');
  assert.equal(guideStep(g({target:455}),'drive').title,'停，往左打到底');
  assert.equal(guideStep(g({target:-200,full:false}),'drive').title,'停，往右打');
  assert.equal(guideStep(g({angle:-450,steady:true}),'drive').title,'換 R 檔');
  assert.equal(guideStep(g({phase:'forward',left:2,target:0,steady:true}),'drive').title,'慢慢往前');
  assert.equal(guideStep(g({phase:'forward',left:-1,target:0,steady:true}),'drive').title,'慢慢往後');
  assert.equal(guideStep(g({phase:'forward',left:.1,target:0,steady:true}),'drive').title,'停');
  assert.deepEqual([guideStep(g({phase:'turn',target:200}),'drive').title,guideStep(g({phase:'turn',target:-200}),'drive').title,guideStep(g({phase:'turn',target:200}),'drive').ask],['停，往左打','停，往右打','drive']);
  assert.equal(guideStep(g({phase:'turn',steady:true}),'drive').title,'慢慢往前');
  assert.equal(guideStep(g({phase:'swing',left:2,steady:true}),'drive').left,2);assert.equal(guideStep(g({phase:'swing',left:.1}),'drive').title,'停');
  assert.equal(guideStep(g({phase:'straighten',angle:-300,target:0}),'reverse').wheel,'還要再往左');
  assert.equal(guideStep(g({phase:'done',target:0,steady:true}),'reverse').ask,'park');
  for(const phase of ['forward','turn','swing','steer','back','straighten','straight','done'])assert.equal(guideStep(g({phase,close:true,left:1}),'reverse').title,'停！');
});

test('the arrow turns to the side the wheel has to go',()=>{
  assert.match(guideWheel(g(),false),/A112 112 0 0 1/);assert.match(guideWheel(g({target:455}),false),/A112 112 0 0 0/);
  assert.doesNotMatch(guideWheel(g({steady:true}),true),/ffb300/);assert.match(guideWheel(g({angle:-90,steady:true}),true),/rotate\(90\.0\)/);
});

test('our lane goes up, and the space lies on its own side of the picture',()=>{
  const own=value=>guidePicture(value).match(/translate\((\S+) (\S+)\) rotate\((\S+)\)"><g fill/).slice(1).map(Number),mine=value=>Number(guidePicture(value).match(/<polygon points="(\S+?),/g).at(-1).match(/"(\S+),/)[1]);
  const right=g(),left=g({pose:[3.7,-5.3,1.57].map((v,i)=>i===1?-5.3:v),start:[3.7,-5.3,1.57]});
  for(const value of [right,left])assert.ok(Math.abs(Math.cos((own(value)[2]+90)*Math.PI/180)-1)<.01); // the nose points up
  assert.ok(mine(right)>own(right)[0]&&mine(left)<own(left)[0]);
  assert.doesNotMatch(guidePicture(g({zones:null})),/stroke-opacity/); // unknown is not drawn as free
});

test('a move ahead shows where to stop, and its way from the front of the car',()=>{
  const moving=g({phase:'swing',left:2,ahead:[[3.7,-5.3,-1.57],[4,-3.4,-1]],stop:[4,-3.4,-1]});
  assert.match(guidePicture(moving),/class="goal"/);assert.doesNotMatch(guidePicture(g()),/class="goal"/);
  assert.equal(guidePicture(moving).match(/class="way"/g).length,2);assert.equal(guidePicture(g({phase:'forward',left:0,ahead:'x'})).includes('class="way'),false);
});

test('every word is there in the other languages',()=>{
  const source=readFileSync(new URL('../src/features/cockpit/parking_guide.js',import.meta.url),'utf8');
  const words=new Set([...Object.values(REASONS),...[...source.matchAll(/'([^'<>]*[\u4e00-\u9fff][^'<>]*)'/g)].map(m=>m[1])].filter(w=>!['左','右'].includes(w)));
  assert.ok(words.size>40);assert.deepEqual([...words].filter(w=>!KNOWN.has(w)),[]);
});

test('it is offered slowly in D only, and asks the device',async()=>{
  const nodes={},node=()=>({hidden:false,dataset:{},textContent:'',innerHTML:'',children:['P','R','N','D'].map(t=>({textContent:t,dataset:{}}))}),sent=[],said=[];
  const guide=createParkingGuide({querySelector:s=>nodes[s.slice(12,-1)]??=node()},{send:async(...a)=>{sent.push(a);if(a[1]===9)throw Error('near');},toast:t=>said.push(t)});
  const offer={phase:null,ended:null,offers:[7,9],reason:null},car={vEgo:1,gearShifter:'drive'};
  assert.equal(guide.update(offer,car),false);assert.equal(nodes.offer.hidden,false);
  guide.update(offer,{...car,vEgo:9});assert.equal(nodes.offer.hidden,true);guide.update(offer,{...car,gearShifter:'park'});assert.equal(nodes.offer.hidden,true);
  guide.update(offer,car);await nodes.start.onclick();nodes.next.onclick();await new Promise(r=>setTimeout(r));nodes.start.onclick();await new Promise(r=>setTimeout(r));
  assert.deepEqual(sent,[['start',7],['start',9]]);assert.deepEqual(said,['離車格太近，往外開一點']);
  assert.equal(guide.update(base,car),true);assert.equal(nodes.pane.hidden,false);assert.equal(nodes.title.textContent,'停，往右打到底');
  assert.equal(nodes.gears.children[1].dataset.ask,'true');assert.equal(nodes.gears.children[3].dataset.on,'true');
  assert.equal(guide.update(base,null),false);assert.equal(nodes.pane.hidden,true); // no data, no steps
  guide.update({...offer,ended:'lost',offers:[]},car);guide.update({...offer,ended:'lost',offers:[]},car);assert.equal(said.length,2);
});
