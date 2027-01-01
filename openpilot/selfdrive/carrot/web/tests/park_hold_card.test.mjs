import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';

const read=path=>readFileSync(new URL('../'+path,import.meta.url),'utf8');
const ALL={steering:.1,brake:.05,brake_hold:.05,f5:.03,60:.03,'2b5':.13};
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
  const [,say,body]=card.children,[,answers,tries,start,toggle]=body.children;
  return {card,say,answers,tries,start,toggle,sent,saved,state,TEXT:context.TEXT,tick:async()=>{tick();await wait();}};
}

test('it shows itself only for the EV6, and says who answered',async()=>{
  assert.equal((await page({ok:true,unavailable:'car',last:null})).card.style.display,'none');
  const p=await page({ok:true,unavailable:null,last:{running:false,reason:'done',ahead:8,answers:ALL}});
  assert.equal(p.card.style.display,'flex');assert.equal(p.say.dataset.tone,'go');assert.equal(p.answers.textContent,'有回應 6/6');
  const q=await page({ok:true,unavailable:null,last:{running:false,reason:'done',ahead:0,answers:{...ALL,brake:null}}});
  assert.equal(q.say.dataset.tone,'stop');assert.equal(q.say.textContent,'只有一部分回應');assert.match(q.answers.textContent,/5\/6.*煞車$/);
});

test('a screenshot says who let go at which distance, and whether the parking computer goes quiet',async()=>{
  const tries=[{ahead:1,breaks:{brake:31,f5:1},silent:[],gone:['f5'],clean:false},{ahead:8,breaks:{},silent:[],gone:[],clean:true},{ahead:128,breaks:{},silent:['steering'],gone:[],clean:false}];
  const p=await page({ok:true,unavailable:null,last:{running:false,reason:'done',ahead:8,answers:ALL,tries,quiet:'refused'}});
  assert.match(p.say.textContent,/可以用手機移車了/);assert.equal(p.tries.textContent,'中斷次數　+1：煞車 31, 0xF5 1；+8：沒有中斷；+128：方向機 沒有回應。停車電腦：拒絕安靜');
  const q=await page({ok:true,unavailable:null,last:{running:true,step:3,steps:5,answers:{},tries}});assert.equal(q.say.textContent,'測試中 3/5');
  const r=await page({ok:true,unavailable:null,last:{running:false,reason:'breaks',ahead:0,answers:ALL,tries:[],quiet:'quiet'}});assert.match(r.say.textContent,/還不能用手機移車/);assert.equal(r.say.dataset.tone,'stop');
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
  assert.equal(p.start.disabled,true);assert.match(p.say.textContent,/車機沒有回應/);assert.equal(p.answers.textContent,'');
});

test('every reason has words in every language',async()=>{
  const {TEXT}=await page({ok:true,unavailable:'car',last:null}),names=Object.keys(TEXT['zh-tw'].why).sort(),keys=Object.keys(TEXT['zh-tw']).sort();
  const source=read('../../car/park_hold.py')+read('../../car/park_probe.py'),server=read('../server/features/park_steer.py');
  const reasons=new Set([...source.matchAll(/, '([a-z_]+)'\),\n/g),...source.matchAll(/'(stopped|fault|stays|no_answer|done|parking|breaks)'/g),...server.matchAll(/return '([a-z_]+)'/g)].map(m=>m[1]));
  reasons.delete('car');assert.ok(reasons.size>16);
  for(const text of Object.values(TEXT)){assert.deepEqual(Object.keys(text).sort(),keys);assert.deepEqual(Object.keys(text.why).sort(),names);assert.deepEqual([...reasons].filter(r=>!text.why[r]),[]);}
  const html=read('index.html');assert.ok(html.indexOf('park_hold.js')<html.indexOf('pages/setting.js"'));
});
