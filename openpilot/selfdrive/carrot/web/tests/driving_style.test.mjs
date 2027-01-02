import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {createDrivingStyle} from '../src/features/cab/driving_style.js';
import {KNOWN} from '../src/features/cab/i18n.js';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8'),wait=()=>new Promise(r=>setTimeout(r,5));
const node=tag=>({tag,style:{},dataset:{},children:[],attrs:{},textContent:'',isConnected:true,setAttribute(k,v){this.attrs[k]=v;},append(...n){this.children.push(...n);}});
const VALUE={ok:true,styles:true,style:null,auto:false,route:false,autoReason:null,turns:false,turnsReason:null,hold:false};
function cab(value,{yes=true,fail=false}={}){
  const host=node('div'),sent=[];
  const view=createDrivingStyle({createElement:node},[host],{json:async()=>value,post:async(url,body)=>{sent.push([url,body]);if(fail)throw Error();return {...value,...body};},ask:typeof yes==='function'?yes:()=>yes});
  const row=i=>({keys:host.children[i*3+1].children,say:host.children[i*3+2]});
  return {host,sent,view,style:row(0),auto:row(1),turns:row(2),route:row(3),hold:row(4)};
}

test('the cockpit shows what the device has and sends one choice at a time',async()=>{
  const c=cab(VALUE);assert.equal(c.host.hidden,true);await c.view.read();assert.equal(c.host.hidden,false);
  assert.equal(c.style.keys[4].attrs['aria-pressed'],'true'); // as before
  await c.style.keys[0].onclick();await wait();assert.deepEqual(c.sent,[['/api/driving-style',{style:3}]]);assert.equal(c.style.keys[0].attrs['aria-pressed'],'true');assert.match(c.style.say.textContent,/2\.0 秒/);
  await c.hold.keys[1].onclick();await wait();assert.deepEqual(c.sent[1][1],{hold:true});assert.match(c.hold.say.textContent,/90 秒/);
});

test('changing lanes by itself is asked first, and not for cars without it',async()=>{
  const no=cab(VALUE,{yes:false});await no.view.read();await no.auto.keys[1].onclick();await wait();assert.deepEqual(no.sent,[]);
  const yes=cab(VALUE);await yes.view.read();await yes.auto.keys[1].onclick();await wait();assert.deepEqual(yes.sent[0][1],{auto:true});
  const other=cab({...VALUE,autoReason:'car',styles:false});await other.view.read();assert.ok(other.auto.keys.every(b=>b.disabled)&&other.style.keys.every(b=>b.disabled));assert.match(other.auto.say.textContent,/EV6/);assert.ok(other.route.keys.every(b=>b.disabled)&&other.turns.keys.every(b=>!b.disabled));
  const asked=[],way=cab(VALUE,{yes:t=>asked.push(t)});await way.view.read();await way.route.keys[1].onclick();await way.turns.keys[1].onclick();await wait();assert.deepEqual(way.sent.map(s=>s[1]),[{route:true},{turns:true}]);assert.equal(asked.length,1);assert.match(asked[0],/照導航/);
  const lost=cab(VALUE,{fail:true});await lost.view.read();await lost.hold.keys[1].onclick();await wait();assert.match(lost.hold.say.textContent,/沒有確認/);assert.equal(lost.hold.keys[0].attrs['aria-pressed'],'true');
});

test('every word of the cockpit is translated',()=>{
  const words=[...read('src/features/cab/driving_style.js').replace(/\/\/.*$/gm,'').matchAll(/'([^'<>]*[\u4e00-\u9fff][^'<>]*)'/g)].map(m=>m[1]);
  assert.ok(words.length>20);assert.deepEqual(words.filter(w=>!KNOWN.has(w)),[]);
  assert.equal((read('cab.html').match(/data-driving/g)||[]).length,2);
});

async function page(value,{lang='zh-tw',yes=true}={}){
  const sent=[],context=vm.createContext({LANG:lang,document:{createElement:node,hidden:false},confirm:()=>yes,setInterval:()=>1,clearInterval(){},
    fetch:async(url,o)=>{if(o.method==='POST'){const body=JSON.parse(o.body);sent.push(body);value={...value,...body};}return {ok:true,json:async()=>value};}});
  vm.runInContext(read('js/pages/driving_style.js')+'\nglobalThis.TEXT=DRIVING_STYLE_TEXT;globalThis.make=drivingStyleCard;',context);
  const card=context.make();await wait();return {card,sent,TEXT:context.TEXT,row:i=>({keys:card.children[2+i*3].children,say:card.children[3+i*3]})};
}
test('the settings page does the same in every language',async()=>{
  const p=await page(VALUE);p.row(0).keys[3].onclick();await wait();assert.deepEqual(p.sent,[{style:0}]);assert.match(p.row(0).say.textContent,/1\.25/);
  for(const [i,name] of [[1,'auto'],[2,'turns'],[3,'route'],[4,'hold']]){p.row(i).keys[1].onclick();await wait();assert.deepEqual(p.sent[i],{[name]:true});assert.equal(p.row(i).say.textContent,p.TEXT['zh-tw'][name+'On']);}
  const keys=o=>Object.keys(o).sort();
  for(const text of Object.values(p.TEXT)){assert.deepEqual(keys(text),keys(p.TEXT.en));for(const k of ['styles','autos','holds','say','why'])assert.deepEqual(keys(text[k]),keys(p.TEXT.en[k]));}
  assert.ok(read('index.html').indexOf('driving_style.js')<read('index.html').indexOf('pages/setting.js"'));
});
