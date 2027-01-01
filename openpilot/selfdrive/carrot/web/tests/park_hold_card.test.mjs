import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8');
const wait=()=>new Promise(r=>setTimeout(r,5));
async function page(first,{lang='zh-tw',answer={ok:true,last:{running:true,answers:{}}},yes=true}={}){
  const sent=[],saved=[];let tick;
  const node=tag=>({tag,style:{set cssText(v){this.display=/display:(\w+)/.exec(v)[1];}},dataset:{},children:[],textContent:'',isConnected:true,setAttribute(){},append(...n){this.children.push(...n);}});
  const state={value:first};
  const context=vm.createContext({LANG:lang,document:{createElement:node,hidden:false},confirm:()=>yes,setInterval:f=>{tick=f;return 1;},clearInterval(){},
    setParam:async(...a)=>{saved.push(a);},
    fetch:async(url,options)=>{if(options.method==='POST'){sent.push([url,JSON.parse(options.body)]);return {json:async()=>answer};}if(!state.value)throw Error('away');return {json:async()=>state.value};}});
  vm.runInContext(read('js/pages/park_hold.js')+'\nglobalThis.TEXT=PARK_HOLD_TEXT;globalThis.make=parkHoldCard;',context);
  const card=context.make();await wait();
  const [,say,body]=card.children,[,said,start,toggle]=body.children;
  return {card,say,said,start,toggle,sent,saved,state,TEXT:context.TEXT,tick:async()=>{tick();await wait();}};
}

test('it shows itself only for the EV6, and what the parking computer said',async()=>{
  assert.equal((await page({ok:true,unavailable:'car',last:null})).card.style.display,'none');
  const p=await page({ok:true,unavailable:null,last:{running:false,reason:'quiet',way:'all',said:['5003001901f4','6803']}});
  assert.equal(p.card.style.display,'flex');assert.equal(p.say.dataset.tone,'go');assert.equal(p.said.textContent,'回答：5003001901f4 6803（all）');
  const q=await page({ok:true,unavailable:null,last:{running:false,reason:'refused',said:['7f2833']}});
  assert.equal(q.say.dataset.tone,'stop');assert.match(q.say.textContent,/拒絕暫停/);assert.match(q.said.textContent,/7f2833/);
});

test('start and stop go to the device, a refusal is told',async()=>{
  const p=await page({ok:true,unavailable:null,last:null});
  p.start.onclick();await wait();assert.equal(p.start.textContent,'停止');
  p.start.onclick();await wait();
  assert.deepEqual(p.sent,[['/api/parking/hold-test',{action:'start'}],['/api/parking/hold-test',{action:'stop'}]]);
  const q=await page({ok:true,unavailable:null,last:null},{answer:{ok:false,error:'no_answer_device'}});
  q.start.onclick();await wait();assert.match(q.say.textContent,/車機沒有回應/);
});

test('the switch asks before it is turned on, and nothing can be started while it is off',async()=>{
  const off={ok:true,unavailable:'off',last:null},p=await page(off);
  assert.equal(p.start.disabled,true);p.toggle.onclick();await wait();
  assert.deepEqual(p.saved,[['CanfdParkSteer',1]]);assert.match(p.say.textContent,/熄火再發動/);
  const q=await page(off,{yes:false});q.toggle.onclick();await wait();assert.deepEqual(q.saved,[]);
  const r=await page({ok:true,unavailable:null,last:null});r.toggle.onclick();await wait();assert.deepEqual(r.saved,[['CanfdParkSteer',0]]);
});

test('a lost device is told instead of an old result',async()=>{
  const p=await page({ok:true,unavailable:null,last:{running:true,answers:{}}});p.state.value=null;
  for(let i=0;i<4;i++)await p.tick();
  assert.equal(p.start.disabled,true);assert.match(p.say.textContent,/車機沒有回應/);assert.equal(p.said.textContent,'');
});

test('every reason has words in every language',async()=>{
  const {TEXT}=await page({ok:true,unavailable:'car',last:null}),names=Object.keys(TEXT['zh-tw'].why).sort(),keys=Object.keys(TEXT['zh-tw']).sort();
  const source=read('../../car/park_hold.py')+read('../../car/park_probe.py'),server=read('../server/features/park_steer.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\),\n/g),...source.matchAll(/'(stopped|fault|stays|no_answer|parking|quiet|refused|goes_on|too_soon)'/g),...server.matchAll(/return '([a-z_]+)'/g)].map(m=>m[1]));
  reasons.delete('car');assert.ok(reasons.size>16);
  for(const text of Object.values(TEXT)){assert.deepEqual(Object.keys(text).sort(),keys);assert.deepEqual(Object.keys(text.why).sort(),names);assert.deepEqual([...reasons].filter(r=>!text.why[r]),[]);}
  const html=read('index.html');assert.ok(html.indexOf('park_hold.js')<html.indexOf('pages/setting.js"'));
});
