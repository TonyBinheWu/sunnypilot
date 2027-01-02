import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {WHY,bodyView,createBody,openWarning,resultText} from '../src/features/cab/body.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const closed={locked:true,tailgate:'closed',mirrors:'open',doors:{fl:false,fr:false,rl:false,rr:false},fresh:true,age:0};
class Node{constructor(tag){this.tag=tag;this.children=[];this.dataset={};this.hidden=false;this.textContent='';}append(...n){this.children.push(...n);}setAttribute(){}}
const settle=()=>new Promise(r=>setTimeout(r,0));
async function page(answer,replies=[]){
  let now=0,timers=new Map(),id=0,speed=0;const sent=[],posted=[],root=new Node('div'),notice=new Node('p'),state={answer};
  const win={performance:{now:()=>now},setTimeout:(f,ms)=>{timers.set(++id,[now+ms,f]);return id;},clearTimeout:i=>timers.delete(i),fetch:async(url,o)=>{sent.push(JSON.parse(o.body));return {json:async()=>replies.shift()||{ok:true,last:{action:'lock',running:true,reason:null}}};}};
  const body=createBody({createElement:t=>new Node(t)},win,{root,notice,json:async()=>{if(!state.answer)throw Error();return structuredClone(state.answer);},post:async(...a)=>{posted.push(a);},speed:()=>speed,draw:()=>true});
  const step=async(ms=1000,options)=>{now+=ms;for(const [i,[at,f]] of [...timers])if(at<=now){timers.delete(i);f();}body.tick(options);await settle();body.tick(options);};
  body.show(true);await step();
  const [car,side,row]=root.children,[grid,old,keys,say,pad,heard]=side.children;
  return {root,notice,body,step,sent,posted,state,old,keys,say,pad,heard,row,turn:row.children[1],tile:i=>grid.children[i].children[1],key:i=>keys.children[i],digit:t=>pad.children[2].children.find(b=>b.textContent===t),drive:v=>{speed=v;}};
}
const ready={ok:true,state:closed,unavailable:null,last:null};

test('what is not known is a dash',()=>{
  assert.deepEqual(Object.values(bodyView(null)).map(v=>v[0]),['—','—','—','—']);
  assert.equal(bodyView({...closed,locked:null,doors:{fl:null}}).locked[0],'—');assert.equal(bodyView({...closed,doors:{fl:null,fr:null}}).doors[0],'—');
  assert.deepEqual(bodyView({...closed,doors:{fl:false,rr:true}}).doors,['開著','warn',['rr']]);
});

test('the warning is only for a car that moves and tells it now',()=>{
  const open={...closed,tailgate:'open'};
  assert.equal(openWarning(open,5),'尾門沒關好');assert.equal(openWarning({...closed,doors:{fr:true}},5),'車門沒關好');
  for(const [s,v] of [[open,0],[open,null],[{...open,fresh:false},5],[closed,5],[null,5]])assert.equal(openWarning(s,v),'');
});

test('a car without these signals shows nothing',async()=>{
  const p=await page({ok:true,state:null,unavailable:'car',last:null});assert.equal(p.root.hidden,true);p.drive(9);await p.step();assert.equal(p.notice.hidden,true);
});

test('locking is one press, unlocking has to be held for a second and needs the PIN',async()=>{
  const p=await page(ready,[undefined,{ok:false,error:'pin'},{ok:false,error:'pin_wrong'},{ok:true,key:'k1',last:{action:'unlock',running:true}},{ok:true,key:'k1',last:{running:true}}]);
  p.key(0).onclick();await settle();assert.deepEqual(p.sent,[{action:'lock'}]);
  await p.step();p.key(1).onpointerdown({});await p.step(500);p.key(1).onpointerup();await p.step(900);assert.equal(p.sent.length,1);
  p.key(1).onpointerdown({});await p.step(1001);assert.deepEqual(p.sent[1],{action:'unlock'});assert.equal(p.pad.hidden,false);
  for(const d of '123456')p.digit(d).onclick();await settle();await p.step(10);assert.deepEqual(p.sent[2],{action:'unlock',pin:'123456'});assert.equal(p.say.textContent,'PIN 不對');assert.equal(p.pad.hidden,false);
  for(const d of '48031')p.digit(d).onclick();p.digit('←').onclick();for(const d of '17')p.digit(d).onclick();await settle();await p.step(10);
  assert.deepEqual(p.sent[3],{action:'unlock',pin:'480317'});assert.equal(p.pad.hidden,true);
  p.key(2).onpointerdown({});await p.step(1001);assert.deepEqual(p.sent[4],{action:'tailgate',key:'k1'});
});

test('no keys without an answer of the car, and the reason is told',async()=>{
  for(const why of ['no_answer','not_asked','off','restart','offroad']){const p=await page({...ready,unavailable:why});assert.equal(p.keys.hidden,true);assert.equal(p.say.textContent,WHY[why]);assert.equal(p.row.hidden,['no_answer','not_asked'].includes(why));}
  const q=await page({...ready,unavailable:'no_answer',answered:[['770',null],['7b1','7e00']]});assert.equal(q.heard.textContent,'發動時的回答 770 —　7B1 7e00');assert.equal(q.heard.hidden,false);
  const p=await page({...ready,unavailable:'off'});await p.turn.onclick();assert.deepEqual(p.posted,[['/api/body/switch',{on:true}]]);
});

test('an old state is told with its time and has no keys',async()=>{
  const p=await page({...ready,state:{...closed,locked:false,fresh:false,age:3600}});assert.equal(p.old.hidden,false);assert.match(p.old.textContent,/最後看到的狀態 \d\d:\d\d/);assert.equal(p.keys.hidden,true);
  const q=await page(ready);q.state.answer=null;await q.step();assert.equal(q.old.hidden,false);
});

test('leaving the page forgets a half entered PIN and a held key, a warning of the car goes first',async()=>{
  const p=await page(ready,[{ok:false,error:'pin'}]);p.key(1).onpointerdown({});await p.step(1001);p.digit('1').onclick();p.body.show(false);p.body.show(true);await p.step();assert.equal(p.pad.hidden,true);
  p.key(2).onpointerdown({});p.body.show(false);await p.step(2000);assert.equal(p.sent.length,1);
  p.state.answer={...ready,state:{...closed,tailgate:'open'}};p.drive(5);await p.step(2000);assert.equal(p.notice.hidden,false);await p.step(10,{quiet:true});assert.equal(p.notice.hidden,true);
});

test('the card of the settings page is the same thing, and only there for a car that has it',async()=>{
  let now=0,tick,answer=ready,asked=0,stopped=0;
  const doc={hidden:false,createElement:t=>Object.assign(new Node(t),{isConnected:true})};
  const win={performance:{now:()=>now},setTimeout:()=>1,clearTimeout(){},setInterval:f=>{tick=f;return 7;},clearInterval:i=>{assert.equal(i,7);stopped++;}};
  globalThis.window=win;globalThis.document=doc;globalThis.fetch=async()=>{asked++;return {ok:true,json:async()=>structuredClone(answer)};};
  const {bodyCard}=await import('../src/entries/body_card.js'),step=async()=>{now+=1000;tick();await settle();tick();};
  const card=bodyCard(doc,win,'en');assert.equal(card.hidden,true);await step();assert.equal(card.hidden,false);
  const text=n=>[n.textContent,...n.children.flatMap(text)];assert.ok(text(card).includes('Locked'));assert.ok(text(card).includes('Unlock'));assert.ok(!text(card).some(t=>/[㐀-鿿]/.test(t)));
  answer={ok:true,state:null,unavailable:'car',last:null};await step();assert.equal(card.hidden,true);
  card.isConnected=false;const before=asked;for(let i=0;i<25;i++)await step();assert.equal(asked,before);assert.ok(stopped>0);
  const html=readFileSync(new URL('../index.html',import.meta.url),'utf8');assert.ok(html.indexOf('generated/body-card.js')<html.indexOf('pages/setting.js"'));assert.ok(html.includes('/css/body-card.css'));
});

test('every reason of the device has words, and every word its translations',()=>{
  const server=readFileSync(new URL('../../server/features/body.py',import.meta.url),'utf8'),car=readFileSync(new URL('../../../car/body_control.py',import.meta.url),'utf8'),move=readFileSync(new URL('../../server/features/remote_move.py',import.meta.url),'utf8');
  const reasons=new Set([...server.matchAll(/(?:return|answer\(|None,) ?'([a-z_]+)'/g),...car.matchAll(/, '([a-z_]+)'\)(?:,|\)|\n)/g),...car.matchAll(/_end\('([a-z_]+)'/g)].map(m=>m[1]));reasons.delete('car');reasons.delete('unknown');
  for(const why of ['network','password','password_unknown'])assert.ok(move.includes(`"${why}"`));
  assert.ok(reasons.size>12);assert.deepEqual([...reasons].filter(r=>!WHY[r]),[]);
  for(const text of [...Object.values(WHY),resultText({running:true}),resultText({reason:'no_answer'}),resultText({reason:'x'})])assert.ok(KNOWN.has(text),text);
});
