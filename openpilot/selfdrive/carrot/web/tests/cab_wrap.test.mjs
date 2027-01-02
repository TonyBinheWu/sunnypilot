import test from 'node:test';
import assert from 'node:assert/strict';
import {FILMS,MOST,PATTERNS,SETS,bodySize,designText,plainDesign,readDesign,readWrap,savedDesigns,savedText,wrapText,wrapValues} from '../src/features/cockpit/wrap.js';
import {showroomFragment} from '../src/features/cockpit/showroom.js';
import {designOf,modelOf,settingsOf,withPattern} from '../src/features/cab/wrap_center.js';
import {inviteDue,USES} from '../src/features/cab/link_guide.js';
import {updateView} from '../src/features/cab/update_center.js';
import {cabLayout} from '../src/features/cab/layout.js';
import {placeCards} from '../src/features/cab/placing.js';
import {createTouch,guess,warmUp} from '../src/features/cab/touch.js';

const ONE='shards/satin/#20262e/#00a79a/#14171b/-/45';
test('a wrap is read from its text and nothing else',()=>{
  const wrap=readWrap(ONE.toUpperCase());
  assert.deepEqual(wrap,{pattern:'shards',film:'satin',second:'#20262e',accent:'#00a79a',roof:'#14171b',rims:'-',glass:45});assert.equal(wrapText(wrap),ONE);
  for(const bad of ['',null,7,'x/'+ONE,ONE+'/1',ONE.replace('45','101'),ONE.replace('shards','url(x)'),ONE.replace('#20262e','red')])assert.equal(readWrap(bad),null,String(bad));
  assert.equal(readDesign('#dfe5ea/'+ONE).color,'#dfe5ea');assert.equal(readDesign(ONE),null);
});
test('the shader knows every pattern and film, and every set is whole',()=>{
  for(let i=1;i<PATTERNS.length;i++)assert.match(showroomFragment,new RegExp(`if\\(kind==${i}\\)`),PATTERNS[i].id);
  for(let i=1;i<FILMS.length;i++)assert.ok(showroomFragment.includes(`kind==${i})`));
  for(const set of SETS)assert.equal(designText(readDesign(set.design)),set.design,set.name);
  const values=wrapValues(readWrap(ONE));assert.deepEqual([values.wrapOn,values.wrapPattern,values.wrapFilm_,values.wrapGlass],[3,4,2,.45]);assert.equal(wrapValues(null).wrapOn,0);
});
test('the collection keeps each design once and not too many',()=>{
  const rows=SETS.map(s=>readDesign(s.design)),text=savedText([...rows,...rows]);
  assert.equal(savedDesigns(text).length,Math.min(MOST,SETS.length));assert.deepEqual(savedDesigns('x,,#123456/plain'),[]);assert.deepEqual(savedDesigns(undefined),[]);
});
test('the settings of the device and the design are the same thing',()=>{
  const plain=designOf({vision_vehicle_color:'red'});assert.equal(plain.color,'#a72d39');
  assert.deepEqual(settingsOf(plain),{vision_vehicle_color:'red',vision_vehicle_wrap:''});
  const design=readDesign('#dfe5ea/'+ONE),saved=settingsOf(design);assert.deepEqual(saved,{vision_vehicle_color:'#dfe5ea',vision_vehicle_wrap:ONE});assert.deepEqual(designOf(saved),design);
  assert.notEqual(settingsOf({...plainDesign('#e7edf4'),film:'matte'}).vision_vehicle_wrap,'');
  assert.equal(withPattern(plain,'camo',false).color,'#8b9a86');assert.equal(withPattern(plain,'camo',true).color,plain.color);assert.equal(withPattern(plain,'plain',false).color,plain.color);
  assert.equal(modelOf({vision_vehicle_model:'auto'},'ev6'),'ev6');assert.equal(modelOf({vision_vehicle_model:'ev9'},'ev6'),'ev9');assert.equal(modelOf({},'generic'),null);assert.equal(modelOf({vision_vehicle_model:'niro'},'ev6'),null);
});
test('the size of a body leaves out its mirrors',()=>{
  const view=new DataView(new ArrayBuffer(40));[[21800,0,14400],[-21800,8600,5000],[0,10000,9000],[0,0,0]].forEach((p,i)=>p.forEach((v,k)=>view.setInt16(i*10+2*k,v,true)));
  assert.deepEqual(bodySize(view.buffer).map(v=>Math.round(v*100)/100),[2.18,.86,1.44]);
});
test('an update is offered in P, waits for the ignition otherwise and never hides a failure',()=>{
  const git={state:'ok',head:'bbbb000',behind:2},view=more=>updateView({git,running:'bbbb000',parked:true,...more});
  assert.equal(view().pull,true);assert.equal(view({parked:false}).pull,false);assert.ok(view({parked:false}).note);
  assert.equal(view({git:{...git,behind:0}}).pull,false);assert.equal(view({git:{...git,state:'fetch_error'}}).pull,false);assert.equal(view({busy:true}).pull,false);assert.equal(view({git:null}).pull,false);
  const waiting=view({running:'aaaa000',git:{...git,behind:0}});assert.equal(waiting.waiting&&waiting.restart,true);assert.equal(view({running:'aaaa000',parked:false}).restart,false);
  assert.match(view({failed:'x'}).text,/沒有完成/);
});
test('the invitation comes once, parked, without an account',()=>{
  assert.equal(inviteDue({parked:true,state:'none',seen:false}),true);
  for(const no of [{parked:false},{parked:undefined},{state:'paired'},{state:'unknown'},{state:undefined},{seen:true}])assert.equal(inviteDue({parked:true,state:'none',seen:false,...no}),false);
  assert.equal(USES.length,6);
});
test('a press is seen at once and the pictures wait only for a moment',()=>{
  let now=1000;const on={},timers=[],key={dataset:{},disabled:false},event={pointerId:1,target:{closest:()=>key}};
  const touch=createTouch({addEventListener:(t,f)=>{on[t]=f;}},{performance:{now:()=>now},setTimeout:f=>timers.push(f)});
  assert.equal(touch.still,false);on.pointerdown(event);assert.equal(key.dataset.touched,'true');assert.equal(touch.still,true);
  now+=300;assert.equal(touch.still,false);on.pointerup(event);assert.equal(touch.still,true);timers.forEach(f=>f());assert.equal(key.dataset.touched,undefined);
  now+=400;assert.equal(touch.still,false);assert.equal(touch.idle(300),true);
  on.pointerdown({pointerId:2,target:{closest:()=>null}});assert.equal(touch.still,false); // the map is moved
});
test('a guess is taken back, pages are laid out only while nobody touches them',()=>{
  const make=v=>({v,getAttribute(){return this.v;},setAttribute(_,x){this.v=x;}}),a=make('true'),b=make('false'),undo=guess([a,b],x=>x===b);
  assert.deepEqual([a.v,b.v],['false','true']);undo();assert.deepEqual([a.v,b.v],['true','false']);
  let free=false,done=0;const timers=[];warmUp({setTimeout:f=>timers.push(f)},[()=>done++,()=>done++],()=>free);
  timers.shift()();assert.equal(done,0);free=true;for(let i=0;i<8&&timers.length;i++)timers.shift()();assert.equal(done,2);
});
test('cards without a place of their own stand in rows, never on each other',()=>{
  const bounds={x:20,y:16,w:1208,h:448},taken=[{x:730,y:400,w:498,h:66},{x:895,y:342,w:333,h:50},{x:1180,y:16,w:48,h:146}],cards=[130,100,105,90,110,95].map((w,i)=>({id:'c'+i,w,h:i%2?70:80,place:null}));
  for(const corner of ['right','left']){
    const at=placeCards(cards,bounds,taken,corner),lines=new Set(cards.map(c=>Math.round(at[c.id][1]+c.h)));
    assert.equal(Object.keys(at).length,6);assert.ok(lines.size<=3,corner+' '+[...lines]);
    const boxes=[...taken,...cards.map(c=>({x:at[c.id][0],y:at[c.id][1],w:c.w,h:c.h}))];
    boxes.forEach((a,i)=>boxes.slice(Math.max(i+1,taken.length)).forEach(b=>assert.ok(a.x+a.w<=b.x||b.x+b.w<=a.x||a.y+a.h<=b.y||b.y+b.h<=a.y)));
  }
  assert.deepEqual(placeCards([{id:'own',w:100,h:60,place:[0,0]}],bounds,[],'right').own,[20,16]);
});
test('a screen like a strip has our own car beside the keys, not below them',()=>{
  const strip=cabLayout(1248,480),wide=cabLayout(1280,720);assert.deepEqual([strip.ultra,strip.carX],[true,.4]);assert.deepEqual([wide.ultra,wide.carX],[false,.56]);assert.equal(cabLayout(390,800).ultra,false);
});
