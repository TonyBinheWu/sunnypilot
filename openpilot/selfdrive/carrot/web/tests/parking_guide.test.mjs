import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createParkingGuide,guideBox,guidePicture,keptResult,guideStep,guideWheel,readGuide,REASONS} from '../src/features/cockpit/parking_guide.js';
import {createParkingVoice} from '../src/features/cockpit/parking_voice.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const base={phase:'steer',pose:[3.7,-5.3,-1.57],start:[3.7,-5.3,-1.57],way:[[3.7,-5.3,-1.57],[0,0,0]],width:2.5,depth:5.2,base:2.9,row:[[0,2.5,0,5.2,true],[0,-2.5,0,5.2,false]],
  angle:0,target:-455,full:true,steady:false,left:null,swing:1,close:false,zones:[0,0,0,0,0,0],crooked:false};
const g=extra=>readGuide({...base,...extra});

test('only a complete answer is shown',()=>{
  assert.equal(readGuide(null),null);assert.equal(readGuide({phase:'fly'}),null);
  for(const bad of [{pose:[1,2]},{pose:[1,2,NaN]},{way:null},{target:'x'}])assert.equal(g(bad),null);
  assert.deepEqual(readGuide({phase:null,ended:'<b>',offers:[3,'x'],reason:'near'}),{phase:null,ended:null,reason:'near',offers:[3],keep:false});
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

const kept=extra=>readGuide({...base,phase:'kept',kept:true,pose:[3.7,-5.3,-1.57],way:[],row:[],hint:'turn',driven:7.4,target:0,steady:true,...extra});

test('a kept space: out, a look, and back with how far off it is',()=>{
  assert.equal(readGuide({...base,phase:'kept',hint:'fly'}),null);
  assert.equal(guideStep(kept(),'drive').title,'轉進走道');assert.equal(guideStep(kept({hint:'ready'}),'drive').ready,true);
  assert.deepEqual([guideStep(kept({hint:'ahead',left:2}),'drive').title,guideStep(kept({hint:'ahead',left:2}),'drive').left],['再往前一點',2]);
  assert.deepEqual(keptResult([-8,1,12]),{where:'偏右 8 cm · 歪 1°',deep:'少倒 12 cm'});assert.equal(keptResult([8,0,-5],undefined,false).deep,'多倒 2 in');
  assert.match(guidePicture(kept()),/class="mine kept"/);
  assert.equal(guideBox(g()),'-450 -450 840 740');
  const [x,y,w,h]=guideBox(kept({pose:[4,-30,-1.57]})).split(' ').map(Number),seen=Number(guidePicture(kept({pose:[4,-30,-1.57]})).match(/translate\(\S+ (\S+)\)/)[1]);
  assert.ok(w===840&&x===-450&&h>740&&seen>y&&seen<y+h); // the car stays on the picture
});

test('the button of a kept space, and out once more',async()=>{
  const nodes={},node=()=>({hidden:false,dataset:{},textContent:'',innerHTML:'',children:['P','R','N','D'].map(t=>({textContent:t,dataset:{}}))}),sent=[];
  const guide=createParkingGuide({querySelector:s=>nodes[s.slice(12,-1)]??=node()},{now:()=>0,send:async a=>{sent.push(a);}}),none={phase:null,offers:[],keep:true},car={vEgo:0,gearShifter:'park'};
  const press=async name=>{nodes[name].onclick();await new Promise(r=>setTimeout(r));};
  guide.update(none,{...car,gearShifter:'drive'});assert.equal(nodes.offer.hidden,true);guide.update({...none,keep:false},car);assert.equal(nodes.offer.hidden,true);
  guide.update(none,car);assert.deepEqual([nodes.offer.hidden,nodes.keep.hidden,nodes.start.hidden],[false,false,true]);await press('keep');
  guide.update(kept(),car);assert.deepEqual([nodes.back.hidden,nodes.stop.textContent,nodes.wheelText.textContent],[true,'取消','已開 7 m']);
  guide.update(kept({hint:'ready'}),car);assert.deepEqual([nodes.back.hidden,nodes.back.textContent],[false,'倒回這格']);await press('back');
  guide.update(g({phase:'done',kept:true,off:[-8,1,12]}),car);assert.deepEqual([nodes.back.textContent,nodes.wheelText.textContent,nodes.swing.textContent],['再試一次','偏右 8 cm · 歪 1°','少倒 12 cm']);await press('back');
  guide.update(g({phase:'back',left:2,kept:true}),{...car,gearShifter:'reverse'});assert.equal(nodes.back.hidden,true);assert.equal(nodes.swing.textContent,'不知道格子裡有沒有車或人');
  assert.deepEqual(sent,['keep','back','again']);
});

function talker(){
  const said=[],voice=createParkingVoice({speak:t=>said.push(t)});
  const at=(now,extra,options={})=>{const value=extra&&g(extra),step=value&&guideStep(value,'reverse');if(step?.alarm)step.near='正後方';voice.update(now,value,step,{speed:.5,...options});return said.splice(0);};
  return {voice,at};
}
test('it speaks only where the button was pressed, each step once, and counts down',()=>{
  const {voice,at}=talker(),back={phase:'back',left:3.4,steady:true};
  assert.deepEqual(at(0,back),[]);voice.begin(0);assert.deepEqual(at(100,back),[]); // may still flicker
  assert.deepEqual(at(500,back),['慢慢倒車，看後面']);assert.deepEqual(at(900,back),[]);
  assert.deepEqual([at(1000,{...back,left:3}),at(1200,{...back,left:2.9}),at(2000,{...back,left:2}),at(3000,{...back,left:.9})].flat(),['剩 3 公尺','剩 2 公尺','剩 1 公尺']);
  assert.deepEqual(at(3100,{phase:'straighten',angle:-300,target:0}),['停，方向盤回正，回正再繼續倒車']); // a stop waits for nothing
  assert.deepEqual(at(4000,{phase:'straighten',angle:-300,target:0}),[]);assert.deepEqual(at(5300,{phase:'straighten',angle:-300,target:0}),['停，踩煞車']);
  assert.deepEqual(at(9000,{phase:'straighten',angle:-300,target:0},{speed:0}),[]);
});
test('something near is said until the car stands',()=>{
  const {voice,at}=talker(),near={phase:'back',left:1,close:true};voice.begin(0);
  assert.deepEqual([at(10,near),at(1000,near),at(2100,near),at(4200,near,{speed:0})].flat(),['停，踩煞車，正後方','停，踩煞車，正後方']);
  assert.deepEqual(at(5000,near,{quiet:true}),[]); // never over a warning of the device
  at(6000,{phase:'back',left:1,steady:true});assert.deepEqual(at(6400,{phase:'back',left:1,steady:true}),['慢慢倒車，看後面']);
});
test('a wrong wheel, lost data and an end are told',()=>{
  const {voice,at}=talker(),wrong={phase:'back',left:5,angle:-300,target:-455};voice.begin(0);at(0,wrong);at(400,wrong);at(500,wrong);
  assert.deepEqual([at(2000,wrong),at(4500,wrong)].flat(),['方向盤還要再往右']);
  assert.deepEqual([5000,6000,7000,8100,10200,13000,16000].flatMap(t=>at(t,null,{data:false})),['收不到車輛資料，踩煞車','收不到車輛資料，踩煞車','收不到車輛資料，踩煞車']);
  assert.deepEqual(at(17000,null,{ended:'車輛資料中斷，提示已結束'}),['車輛資料中斷，提示已結束']);assert.equal(voice.on,false);
  assert.equal(guideStep(g({phase:'done',kept:true}),'park').sub,'跟剛才停的位置比');const still=talker();still.voice.begin(0);still.at(0,{phase:'done',steady:true,target:0});still.at(400,{phase:'done',steady:true,target:0});assert.deepEqual(still.at(9000,null,{data:false}),[]);
});
