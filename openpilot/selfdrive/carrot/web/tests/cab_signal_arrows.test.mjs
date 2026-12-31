import test from 'node:test';
import assert from 'node:assert/strict';
import {createSignalArrows,signalText} from '../src/features/cab/signal_arrows.js';
import {translate} from '../src/features/cab/i18n.js';

const idle={on:'',by:'',driver:'',auto:['route'],lamps:[0,0]};
function screen(){
  const node=dataset=>({dataset,children:[{},{}],setAttribute(k,v){this[k]=v;}});
  const left=node({arrow:'left'}),right=node({arrow:'right'}),middle=node({}),timers=new Map(),calls=[];let ids=0;
  const s={left,right,middle,timers,calls,now:0,car:{...idle},refuse:false,id:0,
    bar:{hidden:true,querySelectorAll:()=>[left,right],querySelector:()=>middle}};
  const target={performance:{now:()=>s.now},setInterval:f=>(timers.set(++ids,f),ids),clearInterval:id=>timers.delete(id)};
  s.arrows=createSignalArrows(target,{bar:s.bar,tr:t=>t,metric:()=>true,json:async()=>({supported:!!s.car,signals:s.car}),
    post:async(url,body)=>{calls.push([url.split('/').at(-1),body]);if(s.refuse)throw Error('409');return {id:body.repeat??(s.id=++s.id)};}});
  return s;
}

test('an arrow lights the lamp, is repeated while it lasts and a second press ends it',async()=>{
  const s=screen();await s.arrows.look();assert.equal(s.bar.hidden,false);
  await s.left.onclick();assert.deepEqual(s.calls,[['press',{side:'left'}]]);assert.equal(s.timers.size,1);
  await [...s.timers.values()][0]();assert.deepEqual(s.calls.at(-1),['press',{repeat:1}]);
  s.car={...idle,on:'left',by:'phone'};await s.arrows.look();
  assert.equal(s.left['aria-pressed'],'true');assert.equal(s.left.dataset.lit,'true');assert.equal(s.right.dataset.lit,'false');assert.equal(s.middle.children[0].textContent,'座艙：打左燈');
  await s.left.onclick();assert.deepEqual(s.calls.at(-1),['press',{side:''}]);assert.equal(s.timers.size,0);
});

test('the lever, another side and a lamp that stays dark end a press',async()=>{
  const s=screen();await s.left.onclick();s.car={...idle,on:'left',by:'phone'};await s.arrows.look();
  s.car={...idle,driver:'right'};await s.arrows.look();assert.equal(s.timers.size,0);assert.equal(s.arrows.pressed,'');
  await s.left.onclick();await s.right.onclick();assert.equal(s.timers.size,1);assert.equal(s.arrows.pressed,'right');
  s.car={...idle};s.now=4000;await s.arrows.look();assert.equal(s.timers.size,0);
  assert.deepEqual(s.calls.at(-1),['press',{side:''}]);assert.equal(s.middle.children[0].textContent,'車機沒有打燈');
  s.refuse=true;await s.left.onclick();assert.equal(s.timers.size,0);assert.equal(s.arrows.pressed,'');
});

test('a signal of the route is ended by its arrow, and the middle switches the automatic one',async()=>{
  const s=screen();s.car={...idle,on:'right',by:'nav',auto:['wait','right',0]};await s.arrows.look();
  await s.right.onclick();assert.deepEqual(s.calls.at(-1),['press',{side:''}]);
  await s.middle.onclick();assert.deepEqual(s.calls.at(-1),['automatic',{on:false}]);
  s.car={...idle,auto:['off']};await s.arrows.look();await s.middle.onclick();assert.deepEqual(s.calls.at(-1),['automatic',{on:true}]);
  s.car=null;await s.arrows.look();assert.equal(s.bar.hidden,true);
});

test('the middle tells who signals or why nobody does',()=>{
  assert.equal(signalText({...idle,auto:['wait','right',240]}),'240 m 後打右燈');
  assert.equal(signalText({...idle,auto:['wait','left',1200]},true,t=>translate(t,'en')),'Left signal in 1.2 km');
  assert.equal(signalText({...idle,driver:'both'}),'雙黃燈亮著');assert.equal(signalText(idle),'沒有導航');assert.equal(signalText({auto:['new']}),'');
});
